"""The reported quantity, computed a second time from the raw outputs by its definition.

Each estimator takes the script, the log and the run's files and returns the quantity in the script's own units,
with a standard error where one can be estimated. The extraction check compares this with what analyze.py printed.
The estimators use definitions and unit conversions only: no expected values for any system.

    density                     mean of the thermodynamic `Density`, or mass * N / V
    potential energy per atom   mean of `PotEng` (or E_pair + E_mol), divided by N unless LAMMPS already normalised it
    lattice constant            (atoms per conventional cell * V / N)^(1/3) for a cubic lattice
    self-diffusion coefficient  slope of the mean squared displacement in its linear regime, divided by 6
    g(r) first peak             first maximum of g(r) above 1: its position and its height
    coordination number         running coordination at the first minimum after that peak
    pressure, temperature,      mean of the thermodynamic column (`Press`, `Temp`, `TotEng`, `KinEng`), the two
    total and kinetic energy    energies per atom
    per atom

vG1 adds a second route to a mean. When the file analyze.py reads is written by `fix ave/time` from an equal-style
variable, the variable's expression says what the column is. `column_meaning` evaluates that expression for a few
arbitrary values of the thermodynamic keywords and compares it with the quantity's own definition; when the two
agree up to a constant factor, the column is that quantity (times the factor) and its mean over the production
rows is an independent estimate with far more samples behind it than the few thermodynamic rows of the log.

A metric that is a statistic of a quantity and not its mean (a standard error, a fluctuation, a minimum, a ratio)
is not one of the quantities above: `kind_of` returns "sem:<quantity>" for a reported standard error and None for
the others, so that no check compares such a number with a mean.
"""
from __future__ import annotations

import dataclasses
import math
import re

import numpy as np

from . import lammps_log, lammps_script, stats
from .outputs import AveragingFix, Table

KINDS = ("density", "potential_energy_per_atom", "lattice_constant", "diffusion", "rdf_peak_position",
         "rdf_peak_height", "coordination_number", "pressure", "temperature", "total_energy_per_atom",
         "kinetic_energy_per_atom")
MEAN_KINDS = ("density", "potential_energy_per_atom", "lattice_constant", "pressure", "temperature",
              "total_energy_per_atom", "kinetic_energy_per_atom")       # plain time averages of one observable
REL_FLOOR = 1e-4             # two estimates of one mean from one run differ by sampling error only; this covers the
                             # rounding of the numbers LAMMPS prints (six to eight significant digits)
REL_FLOOR_TABULATED_MASS = 2e-3   # ... and this an estimate that uses a tabulated atomic mass instead of the
                                  # potential file's own

# Boltzmann constant in each units style's energy unit per temperature unit, and the factor that turns
# mass * velocity^2 into energy (LAMMPS's mvv2e); "lj" is reduced.
KB = {"lj": 1.0, "metal": 8.617343e-5, "real": 0.0019872067}
MVV2E = {"lj": 1.0, "metal": 1.0364269e-4, "real": 48.88821291 ** 2}
DEFAULT_TIMESTEP = {"lj": 0.005, "metal": 0.001, "real": 1.0}
ATOMS_PER_CELL = {"fcc": 4, "bcc": 2, "sc": 1, "diamond": 8}
MASS_DENSITY_FACTOR = 1.0 / 0.602214076     # (g/mol)/A^3 -> g/cm^3, the units of `Density` in metal and real units


# Words in a metric name that say the number is the standard error (the uncertainty) of a mean ...
_UNCERTAINTY_WORDS = ("sem", "stderr", "stderror", "uncertainty", "errorbar")
# ... and words that say it is some other statistic or derived number, which none of the estimators computes.
_OTHER_STATISTIC_WORDS = ("std", "stdev", "stddev", "sd", "deviation", "variance", "var", "fluctuation", "fluctuations",
                          "rms", "minimum", "min", "second", "third", "ratio", "difference", "change", "rate", "width",
                          "drift", "capacity", "compressibility", "modulus", "expansion", "integral",
                          "correlation", "autocorrelation", "inefficiency", "samples", "exponent", "slope",
                          "error", "err", "deviation", "bias", "offset",     # an "error" that is not called a standard
                                                                             # error may be a deviation from a target
                          "confidence", "interval", "ci", "relative", "percent", "excess", "virial", "ideal", "residual")


def _tokens(metric_name: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9()]+", (metric_name or "").lower()) if t]


def uncertainty_metric(metric_name: str) -> bool:
    """True when the metric's name says it is the standard error (the uncertainty) of a mean."""
    t = _tokens(metric_name)
    joined = "_".join(t)
    return (any(w in t for w in _UNCERTAINTY_WORDS) or "standard_error" in joined or "std_err" in joined
            or "error_bar" in joined or "error_of_the_mean" in joined or "error_of_mean" in joined
            or "statistical_error" in joined)


def _base_kind(n: str) -> str | None:
    if "diffus" in n:
        return "diffusion"
    if "coordination" in n:
        return "coordination_number"
    if "rdf" in n or "radial" in n or "g(r)" in n or "g_r" in n or "peak" in n:
        height = any(k in n for k in ("height", "value", "max")) and "pos" not in n and "loc" not in n
        return "rdf_peak_height" if height else "rdf_peak_position"
    if "lattice" in n:
        return "lattice_constant"
    if "density" in n:
        return "density"
    if "pressure" in n:
        return "pressure"
    if "energy" in n or n in ("pe", "epot", "pe_per_atom"):
        # "cohesive energy" is left out on purpose: its sign convention differs between authors
        if "cohesive" in n:
            return None
        if "pot" in n or "pe" in n.split("_"):
            return "potential_energy_per_atom"
        if "atom" in n and ("total" in n or "etotal" in n.split("_")):
            return "total_energy_per_atom"
        if "atom" in n and "kinetic" in n:
            return "kinetic_energy_per_atom"
        return None
    if "temperature" in n:
        return "temperature"
    return None


def kind_of(metric_name: str, statement: str = "") -> str | None:
    """Which of the known quantities a metric name means, by its words. None when it is not recognised.

    "sem:<quantity>" (or "sem:" when the quantity is not recognised) for a reported standard error of a mean;
    None for any other statistic of a quantity (a fluctuation, a minimum, a ratio, a rate), which is not the
    quantity's mean and must not be compared with it."""
    n = (metric_name or "").lower().replace("-", "_").replace(" ", "_")
    tokens = _tokens(metric_name)
    if uncertainty_metric(metric_name):
        stripped = "_".join(t for t in tokens if t not in _UNCERTAINTY_WORDS + ("standard", "statistical", "error", "err", "std",
                                                                               "of", "the", "mean", "bar"))
        return "sem:" + (_base_kind(stripped) or "")
    base = _base_kind(n)
    if base is None:
        return None
    if base == "potential_energy_per_atom" and "atom" not in n and "per atom" not in (statement or "").lower():
        return None                  # a total potential energy: the estimate is per atom, and would fail a correct total
    # the g(r) kinds read "min", "second", "max" themselves; for them only the words that cannot be a peak
    other = [w for w in tokens if w in _OTHER_STATISTIC_WORDS]
    if base.startswith("rdf_") or base == "coordination_number":
        other = [w for w in other if w in ("minimum", "min", "second", "third", "width", "ratio", "integral", "std", "variance")]
    return None if other else base


@dataclasses.dataclass(frozen=True)
class Estimate:
    kind: str
    value: float
    sem: float | None            # standard error where the estimator has one
    units: str                   # the script's units for this quantity, as text
    source: str                  # where it came from, for the finding
    detail: dict = dataclasses.field(default_factory=dict)


def _production_block(script: lammps_script.Script, log: lammps_log.Log) -> lammps_log.ThermoBlock | None:
    seg = script.production_segment()
    if seg is not None and len(log.blocks) == len(script.segments) and log.blocks[seg.index].kind == "run":
        return log.blocks[seg.index]
    return log.run_blocks[-1] if log.run_blocks else (log.blocks[-1] if log.blocks else None)


def _normalised(script: lammps_script.Script) -> bool:
    """Whether extensive thermodynamic output is divided by the number of atoms (thermo_modify norm; default yes
    only in lj units)."""
    norm = script.units == "lj"
    for c in script.find("thermo_modify"):
        a = list(c.args)
        if "norm" in a and a.index("norm") + 1 < len(a):
            norm = a[a.index("norm") + 1] in ("yes", "on", "true")
    return norm


def _mean(x) -> tuple[float, float | None]:
    x = np.asarray(x, dtype=float)
    if x.size >= 4:
        m, sem, _ = stats.mean_and_sem(x)
        return m, sem
    return float(x[-1] if x.size else math.nan), None


MIN_ROWS_FOR_A_MEAN = 8      # a dynamics run with fewer rows of output gives no usable mean


def _final_or_mean(block: lammps_log.ThermoBlock, column: np.ndarray) -> tuple[float, float | None] | None:
    """A minimisation is read at its last step; a dynamics run is averaged, when it has enough rows."""
    if block.kind == "minimize":
        return float(column[-1]), 0.0
    return _mean(column) if len(column) >= MIN_ROWS_FOR_A_MEAN else None


# Standard atomic masses (g/mol) of the elements LAMMPS ships EAM potentials for. Physical constants.
ATOMIC_MASS = {"H": 1.008, "Mg": 24.305, "Al": 26.982, "Ti": 47.867, "V": 50.942, "Cr": 51.996, "Fe": 55.845,
               "Co": 58.933, "Ni": 58.693, "Cu": 63.546, "Zr": 91.224, "Nb": 92.906, "Mo": 95.95, "Pd": 106.42,
               "Ag": 107.868, "Ta": 180.948, "W": 183.84, "Pt": 195.084, "Au": 196.967, "Pb": 207.2}


def total_mass(script: lammps_script.Script, natoms: int) -> float | None:
    """N * m for a system of one element. None otherwise (mixtures; an element the reader cannot name).

    For pair styles that take each type's mass from the potential file (the eam family), `mass` commands before
    pair_coeff are overridden, so the script's numbers are not used: the element is read from pair_coeff (the
    element names of eam/alloy and eam/fs; the leading symbol of a file name such as Cu_u3.eam for plain eam) and
    its standard atomic mass is taken. For other pair styles the script's single `mass` is used."""
    style = next((c.args[0] for c in reversed(script.find("pair_style")) if c.args), "")
    if style.startswith(("eam", "meam", "adp")):
        elements = set()
        for c in script.find("pair_coeff"):
            a = list(c.args)
            if lammps_script.strip_suffix(style) == "eam" and len(a) >= 3:
                m = re.match(r"([A-Z][a-z]?)[_.]", a[2].split("/")[-1])
                elements.add(m.group(1) if m else None)
            elif len(a) >= 4 and a[0] == "*" and a[1] == "*":
                elements.update(x for x in a[3:] if x != "NULL")
        if len(elements) == 1 and next(iter(elements)) in ATOMIC_MASS:
            return natoms * ATOMIC_MASS[next(iter(elements))]
        return None
    masses = {}
    for c in script.find("mass"):
        if len(c.args) >= 2:
            m = lammps_script.number(c.args[1], script.variables)
            if m is not None:
                masses[c.args[0]] = m
    if len(masses) == 1:
        return natoms * next(iter(masses.values()))
    return None


def density(script, log) -> Estimate | None:
    block = _production_block(script, log)
    if block is None or block.rows == 0:
        return None
    units = "mass/sigma^3" if script.units == "lj" else "g/cm^3"
    col = block.column("Density")
    if col is not None:
        got = _final_or_mean(block, col)
        return Estimate("density", got[0], got[1], units, "the Density column of the log") if got else None
    vol, natoms = block.column("Volume"), block.natoms or log.natoms
    mass = total_mass(script, natoms) if natoms else None
    if vol is not None and mass is not None:
        factor = 1.0 if script.units == "lj" else MASS_DENSITY_FACTOR
        got = _final_or_mean(block, mass * factor / vol)
        return Estimate("density", got[0], got[1], units, "total mass over the Volume column of the log",
                        {"rel_floor": REL_FLOOR_TABULATED_MASS}) if got else None
    return None


def thermo_mean(kind: str, script, log) -> Estimate | None:
    """Mean of one thermodynamic column over the production run: pressure, temperature, total or kinetic energy
    per atom."""
    block = _production_block(script, log)
    if block is None or block.rows == 0:
        return None
    name = {"pressure": "Press", "temperature": "Temp", "total_energy_per_atom": "TotEng", "kinetic_energy_per_atom": "KinEng"}[kind]
    col, source = block.column(name), f"the {name} column of the log"
    if col is None:
        return None
    if kind.endswith("per_atom") and not _normalised(script):
        natoms = block.natoms or log.natoms
        if not natoms:
            return None
        col, source = col / natoms, source + " divided by the number of atoms"
    got = _final_or_mean(block, col)
    return Estimate(kind, got[0], got[1], "", source) if got else None


def potential_energy_per_atom(script, log) -> Estimate | None:
    block = _production_block(script, log)
    if block is None or block.rows == 0:
        return None
    pe, source = block.column("PotEng"), "the PotEng column of the log"
    if pe is None and block.column("E_pair") is not None:
        pe, source = block.column("E_pair"), "the E_pair column of the log"
        if block.column("E_mol") is not None:
            pe = pe + block.column("E_mol")
    natoms = block.natoms or log.natoms
    if pe is None or not natoms:
        return None
    if not _normalised(script):
        pe, source = pe / natoms, source + " divided by the number of atoms"
    got = _final_or_mean(block, pe)
    energy = {"lj": "epsilon", "metal": "eV", "real": "kcal/mol"}.get(script.units, "energy units")
    return Estimate("potential_energy_per_atom", got[0], got[1], energy, source) if got else None


def cubic_box(script: lammps_script.Script) -> bool:
    """Whether the box is a cube that stays one: a block region with equal extents in lattice units on a cubic
    lattice, and no barostat that scales the three edges separately."""
    region = next((c for c in script.find("region") if len(c.args) >= 8 and c.args[1] == "block"), None)
    if region is None or ("units" in region.args[8:] and "box" in region.args[8:]):
        return False
    if any(k in c.args for c in script.find("lattice") for k in ("orient", "spacing", "a1", "a2", "a3")):
        return False                                     # lattice units that need not be equal along the three axes
    b = [lammps_script.number(x, script.variables) for x in region.args[2:8]]
    if any(v is None for v in b) or not (math.isclose(b[1] - b[0], b[3] - b[2]) and math.isclose(b[1] - b[0], b[5] - b[4])):
        return False
    if any(c.name in ("change_box", "replicate") or (c.name == "fix" and len(c.args) >= 3 and "deform" in c.args[2])
           for c in script.commands):
        return False
    for c in script.find("fix"):
        if len(c.args) >= 3 and (lammps_script.strip_suffix(c.args[2]).split("/")[0] in ("npt", "nph") or "press/berendsen" in c.args[2]):
            if any(k in c.args for k in ("aniso", "tri", "x", "y", "z")):
                return False
    return True


def lattice_constant(script, log) -> Estimate | None:
    block = _production_block(script, log)
    lattice = next((c for c in reversed(script.find("lattice")) if c.args), None)
    if block is None or block.rows == 0 or lattice is None or lattice.args[0] not in ATOMS_PER_CELL:
        return None
    basis, natoms = ATOMS_PER_CELL[lattice.args[0]], block.natoms or log.natoms
    vol = block.column("Volume")
    if vol is None and all(block.column(c) is not None for c in ("Lx", "Ly", "Lz")):
        vol = block.column("Lx") * block.column("Ly") * block.column("Lz")
    if vol is None and cubic_box(script):
        edge = next((block.column(c) for c in ("Lx", "Ly", "Lz") if block.column(c) is not None), None)
        vol = edge ** 3 if edge is not None else None
    if vol is None or not natoms:
        return None
    got = _final_or_mean(block, np.cbrt(basis * vol / natoms))
    if got is None:
        return None
    return Estimate("lattice_constant", got[0], got[1], "sigma" if script.units == "lj" else "angstrom",
                    f"(atoms per {lattice.args[0]} cell x Volume / N)^(1/3) from the log", {"lattice": lattice.args[0]})


# -- mean squared displacement ----------------------------------------------------------------------------------------
def msd_series(script, log, tables: dict[str, Table], fixes: list[AveragingFix]) -> tuple[np.ndarray, np.ndarray, str] | None:
    """(steps, total MSD, where it came from): a column of an ave/time file that holds c_ID[4] of a compute msd,
    or such a column in the thermodynamic output."""
    ids = {c.args[0] for c in script.find("compute") if len(c.args) >= 3 and lammps_script.strip_suffix(c.args[2]) == "msd"}
    for fx in fixes:
        t = tables.get(fx.file or "")
        if t is None or t.kind != "rows" or fx.mode != "scalar":
            continue
        for j, v in enumerate(fx.values):
            m = re.fullmatch(r"c_(\w+)\[4\]", v)
            if m and m.group(1) in ids and j + 1 < t.ncols:
                return t.data[:, 0], t.data[:, j + 1], f"column {j + 2} ({v}) of {fx.file}"
    block = _production_block(script, log)
    if block is not None:
        for name in block.columns:
            m = re.fullmatch(r"c_(\w+)\[4\]", name)
            if m and m.group(1) in ids:
                return block.column("Step"), block.column(name), f"the {name} column of the log"
    return None


def loglog_slope(t: np.ndarray, y: np.ndarray) -> float | None:
    ok = (t > 0) & (y > 0)
    if ok.sum() < 4:
        return None
    return float(np.polyfit(np.log(t[ok]), np.log(y[ok]), 1)[0])


def diffusion(script, log, tables, fixes) -> Estimate | None:
    found = msd_series(script, log, tables, fixes)
    seg = script.production_segment()
    if found is None or seg is None:
        return None
    steps, msd, source = found
    if len(steps) < 12:
        return None
    dt = seg.timestep if seg.timestep is not None else DEFAULT_TIMESTEP.get(script.units)
    if dt is None:
        return None
    t = (steps - steps[0]) * dt
    half = len(t) // 2
    slope, _ = np.polyfit(t[half:], msd[half:], 1)
    exponent = loglog_slope(t[half:], msd[half:])
    # the spread of the slope between the third and the fourth quarter of the run: how far a fit window moves it
    q = 3 * len(t) // 4
    s3 = np.polyfit(t[half:q], msd[half:q], 1)[0] if q - half >= 4 else slope
    s4 = np.polyfit(t[q:], msd[q:], 1)[0] if len(t) - q >= 4 else slope
    length = {"lj": "sigma", "metal": "angstrom", "real": "angstrom"}.get(script.units, "length")
    time = {"lj": "tau", "metal": "ps", "real": "fs"}.get(script.units, "time")
    return Estimate("diffusion", float(slope) / 6.0, abs(float(s3) - float(s4)) / 12.0, f"{length}^2/{time}",
                    f"slope of {source} over the second half of the run, divided by 6",
                    {"loglog_exponent": exponent, "timestep": dt, "fit_from_time": float(t[half]), "fit_to_time": float(t[-1])})


# -- radial distribution function ---------------------------------------------------------------------------------------
def rdf_curve(script, tables: dict[str, Table], fixes: list[AveragingFix]) -> tuple[np.ndarray, np.ndarray, np.ndarray | None, str] | None:
    """(r, g, running coordination or None, source) from an ave/time vector file of a compute rdf, averaged over
    its blocks."""
    ids = {c.args[0] for c in script.find("compute") if len(c.args) >= 3 and lammps_script.strip_suffix(c.args[2]) == "rdf"}
    for fx in fixes:
        t = tables.get(fx.file or "")
        if t is None or t.kind != "blocks" or not any(re.match(rf"c_({'|'.join(map(re.escape, ids))})\b", v) for v in fx.values if ids):
            continue
        b = t.mean_block()
        if b is None or b.shape[1] < 3 or b.shape[0] < 8:
            continue
        return b[:, 1], b[:, 2], (b[:, 3] if b.shape[1] >= 4 else None), f"{fx.file} (r, g(r), coordination; {len(t.block_sizes)} block(s))"
    return None


def rdf_features(r: np.ndarray, g: np.ndarray, coord: np.ndarray | None) -> dict | None:
    """First peak (first maximum of the stretch where g first exceeds 1) and first minimum after it."""
    above = np.nonzero(g >= 1.0)[0]
    if above.size == 0:
        return None
    i0 = int(above[0])
    below = np.nonzero(g[i0:] < 1.0)[0]
    i1 = i0 + int(below[0]) if below.size else len(g)
    ip = i0 + int(np.argmax(g[i0:i1]))
    ig = int(np.argmax(g))                             # the highest point of the whole curve, for a noisy g(r)
    out = {"peak_r": float(r[ip]), "peak_g": float(g[ip]), "bin": float(r[1] - r[0]) if len(r) > 1 else 0.0,
           "highest_r": float(r[ig]), "highest_g": float(g[ig])}
    if i1 < len(g):
        rise = np.nonzero(g[i1:] >= 1.0)[0]
        i2 = i1 + int(rise[0]) if rise.size else len(g)
        if i2 > i1:
            im = i1 + int(np.argmin(g[i1:i2]))
            out["min_r"] = float(r[im])
            if coord is not None:
                out["coordination"] = float(coord[im])
                out["coordination_spread"] = float(abs(coord[min(im + 1, len(coord) - 1)] - coord[max(im - 1, 0)]) / 2.0)
    return out


def rdf_estimate(kind: str, script, tables, fixes) -> Estimate | None:
    curve = rdf_curve(script, tables, fixes)
    if curve is None:
        return None
    r, g, coord, source = curve
    f = rdf_features(r, g, coord)
    if f is None:
        return None
    # the same features of each block on its own: an analysis may read one block, or all rows, instead of the mean
    f["alternatives"] = []
    for fx in fixes:
        t = tables.get(fx.file or "")
        if t is not None and t.kind == "blocks" and len(t.block_sizes) > 1:
            for b in t.blocks()[:10]:
                fb = rdf_features(b[:, 1], b[:, 2], b[:, 3] if b.shape[1] >= 4 else None) if b.shape[1] >= 3 else None
                if fb:
                    f["alternatives"].append({k: v for k, v in fb.items() if k != "alternatives"})
    length = "sigma" if script.units == "lj" else "angstrom"
    if kind == "rdf_peak_position":
        return Estimate(kind, f["peak_r"], f["bin"], length, f"first maximum of g(r) in {source}", f)
    if kind == "rdf_peak_height":
        return Estimate(kind, f["peak_g"], None, "", f"first maximum of g(r) in {source}", f)
    if kind == "coordination_number" and "coordination" in f:
        return Estimate(kind, f["coordination"], f["coordination_spread"], "",
                        f"running coordination at the first minimum of g(r) in {source}", f)
    return None


def estimate(kind: str, script, log, tables: dict[str, Table], fixes: list[AveragingFix]) -> Estimate | None:
    if kind == "density":
        return density(script, log)
    if kind == "potential_energy_per_atom":
        return potential_energy_per_atom(script, log)
    if kind == "lattice_constant":
        return lattice_constant(script, log)
    if kind == "diffusion":
        return diffusion(script, log, tables, fixes)
    if kind in ("rdf_peak_position", "rdf_peak_height", "coordination_number"):
        return rdf_estimate(kind, script, tables, fixes)
    if kind in ("pressure", "temperature", "total_energy_per_atom", "kinetic_energy_per_atom"):
        return thermo_mean(kind, script, log)
    return None


# -- what a column of an averaging file is, from the expression of the variable written to it ------------------------
_EXPR_FUNCS = {"sqrt": math.sqrt, "exp": math.exp, "ln": math.log, "log": math.log10, "abs": abs}


def _eval_expression(expr: str, names: dict[str, float], variables: dict[str, str], depth: int = 0) -> float | None:
    """An equal-style expression with thermodynamic keywords bound to numbers. None when it uses anything that is
    not bound (a compute, a fix, an atom property, a keyword the caller did not give)."""
    import ast
    import operator

    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
           ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}
    if depth > 20:
        return None
    try:
        tree = ast.parse(expr.strip().replace("^", "**"), mode="eval")
    except SyntaxError:
        return None

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            return ops[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in ops:
            return ops[type(node.op)](ev(node.operand))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _EXPR_FUNCS and not node.keywords:
            return float(_EXPR_FUNCS[node.func.id](*[ev(a) for a in node.args]))
        if isinstance(node, ast.Name):
            if node.id in names:
                return names[node.id]
            if node.id.startswith("v_") and node.id[2:] in variables:
                inner = _eval_expression(variables[node.id[2:]], names, variables, depth + 1)
                if inner is not None:
                    return inner
        raise ValueError("not bound")

    try:
        value = ev(tree)
    except (ValueError, TypeError, ZeroDivisionError, OverflowError):
        return None
    return float(value) if isinstance(value, (int, float)) and math.isfinite(value) else None


def column_meaning(kind: str, value: str, script, natoms: int | None) -> float | None:
    """The constant c such that the ave/time value `value` (v_name, or a thermodynamic keyword through a variable)
    is c times the quantity `kind`, whatever the state of the system; None when it is not a constant multiple of
    it, or cannot be told. Found by evaluating the variable's expression and the quantity's definition for three
    arbitrary states and comparing."""
    m = re.fullmatch(r"v_(\w+)", value or "")
    if m is None or m.group(1) not in script.variables or kind not in MEAN_KINDS or not natoms:
        return None
    expr = script.variables[m.group(1)]
    norm = _normalised(script)
    lattice = next((c for c in reversed(script.find("lattice")) if c.args), None)
    basis = ATOMS_PER_CELL.get(lattice.args[0]) if lattice is not None else None
    cubic = cubic_box(script)
    mass = total_mass(script, natoms)
    ratios = []
    for pe, ke, edge, press, temp in ((-3.1, 0.041, 17.3, 1.7, 301.0), (-5.9, 0.093, 21.9, -0.6, 87.0), (-1.3, 0.127, 12.1, 3.9, 1.31)):
        vol = edge ** 3
        names = {"atoms": float(natoms), "pe": pe if norm else pe * natoms, "ke": ke if norm else ke * natoms,
                 "etotal": (pe + ke) if norm else (pe + ke) * natoms, "epair": pe if norm else pe * natoms,
                 "press": press, "temp": temp, "vol": vol}
        if cubic:
            names.update(lx=edge, ly=edge, lz=edge)
        if mass is not None:
            names["density"] = mass * (1.0 if script.units == "lj" else MASS_DENSITY_FACTOR) / vol
        target = {"potential_energy_per_atom": pe, "kinetic_energy_per_atom": ke, "total_energy_per_atom": pe + ke,
                  "pressure": press, "temperature": temp, "density": names.get("density"),
                  "lattice_constant": (basis * vol / natoms) ** (1.0 / 3.0) if basis and cubic else None}[kind]
        got = _eval_expression(expr, names, script.variables)
        if got is None or target is None or target == 0.0:
            return None
        ratios.append(got / target)
    if ratios[0] == 0.0 or not all(math.isclose(r, ratios[0], rel_tol=1e-9) for r in ratios[1:]):
        return None
    return ratios[0]


def file_mean(kind: str, script, log, tables: dict[str, Table], fixes: list[AveragingFix], names: list[str]) -> Estimate | None:
    """The mean of a column of a file analyze.py reads, when that column is the quantity (times a constant) by the
    expression of the variable written to it, and the file holds production data only: the averaging fix is
    defined after every earlier run, writes plain block averages, and one row per output time."""
    seg = script.production_segment()
    block = _production_block(script, log)
    natoms = (block.natoms if block is not None else None) or log.natoms
    if seg is None or script.control_flow or kind not in MEAN_KINDS:
        return None
    for fx in fixes:
        t = tables.get(fx.file or "")
        if (fx.file not in names or t is None or t.kind != "rows" or fx.mode != "scalar" or fx.ave != "one"
                or fx.first_segment != seg.index or t.nrows < MIN_ROWS_FOR_A_MEAN):
            continue
        for j, v in enumerate(fx.values):
            c = column_meaning(kind, v, script, natoms)
            if c is None or j + 1 >= t.ncols:
                continue
            mean, sem = _mean(t.data[:, j + 1] / c)
            name = v[2:]
            return Estimate(kind, mean, sem, "", f"column {j + 2} of {fx.file} (`variable {name} equal {script.variables[name]}`"
                            + ("" if math.isclose(c, 1.0, rel_tol=1e-9) else f", which is {c:.6g} times the quantity") + ")",
                            {"file": fx.file, "column": j + 1, "factor": c, "rows": int(t.nrows)})
    return None


# -- units of the reported value ----------------------------------------------------------------------------------------
def _clean(units: str) -> str:
    u = (units or "").lower().replace(" ", "").replace("å", "a").replace("angstroms", "a").replace("angstrom", "a")
    u = u.replace("**", "^").replace("²", "^2").replace("³", "^3").replace("σ", "sigma").replace("τ", "tau").replace("ε", "epsilon")
    return u.replace("per", "/").replace("_", "")


def conversion(kind: str, script_units: str, metric_units: str) -> float | None:
    """The factor that turns the estimator's value (script units) into the metric's units. None when the metric's
    units are not recognised: the comparison is then not made."""
    u = _clean(metric_units)
    lj = script_units == "lj"
    if kind in ("rdf_peak_height", "coordination_number"):
        return 1.0
    if kind in ("lattice_constant", "rdf_peak_position"):
        if lj:
            return 1.0 if u in ("sigma", "reduced", "lj", "") else None
        return {"a": 1.0, "nm": 0.1, "pm": 100.0, "m": 1e-10, "": 1.0}.get(u)
    if kind == "density":
        if lj:
            return 1.0 if any(k in u for k in ("sigma", "reduced", "lj")) or u == "" else None
        return {"g/cm^3": 1.0, "g/cm3": 1.0, "g/cc": 1.0, "gcm^-3": 1.0, "g/ml": 1.0, "kg/m^3": 1000.0, "kg/m3": 1000.0,
                "kgm^-3": 1000.0}.get(u)
    if kind == "potential_energy_per_atom":
        u = u.replace("/atom", "")
        if lj:
            return 1.0 if u in ("epsilon", "reduced", "lj", "") else None
        ev = {"ev": 1.0, "mev": 1000.0, "kj/mol": 96.48533, "kcal/mol": 23.060548, "j": 1.602176634e-19}
        if script_units == "metal":
            return ev.get(u)
        if script_units == "real":
            return {k: v / 23.060548 for k, v in ev.items()}.get(u)
        return None
    if kind in ("total_energy_per_atom", "kinetic_energy_per_atom"):
        return conversion("potential_energy_per_atom", script_units, metric_units)
    if kind == "temperature":
        if lj:
            return 1.0 if u in ("reduced", "lj", "", "epsilon/kb", "t*") else None
        return 1.0 if u in ("k", "kelvin") else None
    if kind == "pressure":
        if lj:
            return 1.0 if u in ("reduced", "lj", "", "p*") or "epsilon" in u else None
        bar = {"bar": 1.0, "bars": 1.0, "atm": 1.0 / 1.01325, "pa": 1e5, "kpa": 100.0, "mpa": 0.1, "gpa": 1e-4, "kbar": 1e-3}
        if script_units == "metal":
            return bar.get(u)
        if script_units == "real":                       # the estimator's value is in atm
            return {k: v * 1.01325 for k, v in bar.items()}.get(u)
        return None
    if kind == "diffusion":
        if lj:
            return 1.0 if "sigma" in u or u in ("reduced", "lj", "") else None
        a2ps = {"a^2/ps": 1.0, "a2/ps": 1.0, "a^2/fs": 1e-3, "cm^2/s": 1e-4, "cm2/s": 1e-4, "m^2/s": 1e-8, "m2/s": 1e-8,
                "nm^2/ps": 1e-2, "nm^2/ns": 10.0}
        if script_units == "metal":
            return a2ps.get(u)
        if script_units == "real":                       # the estimator's value is in A^2/fs
            return {k: v * 1e3 for k, v in a2ps.items()}.get(u)
    return None


def thermal_velocity(script: lammps_script.Script, temperature: float, mass: float) -> float | None:
    """sqrt(kB T / m) in the script's velocity units, for the styles whose constants are listed above."""
    if script.units not in KB or mass <= 0 or temperature <= 0:
        return None
    return math.sqrt(KB[script.units] * temperature / (mass * MVV2E[script.units]))
