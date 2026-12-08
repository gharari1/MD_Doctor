"""What a task statement fixes, read from its own words without a model.

D1's model request (spec.py) reads the conditions of the measurement: ensemble, temperature, pressure, density,
number of atoms, timestep, cutoff. The readers here take further things a statement may state outright, each by a
pattern over its text, so the reading is the same every time and can be tested without a model:

    the pair potential's parameters   "epsilon = 0.5 kcal/mol", "sigma = 3.2 Angstrom", "epsilon/kB = 120 K"
    the potential file                "the embedded-atom potential in the file Al99.eam.alloy"
    the kind of potential             Lennard-Jones, embedded-atom, Morse, Stillinger-Weber, Tersoff
    the substance                     "liquid argon", "face-centred cubic copper"
    the crystal structure             face-centred cubic / fcc, body-centred cubic / bcc, simple cubic, diamond
    a lattice constant held fixed     "at the fixed lattice constant 4.05 Angstrom"
    the lengths of the runs           "a production run of exactly 40000 timesteps", "equilibrate for 10000 steps"
    the timestep                      "a timestep of 2 fs"
    the atomic mass                   "mass 26.98 g/mol"

Each reader returns None (or an empty result) when the statement does not say the thing in a form it knows; the
check that uses it then abstains. Nothing here knows any task: the patterns are the ways such a condition is
written in English, and the tables are physical constants (atomic masses, unit conversions).
"""
from __future__ import annotations

import re

NUMBER = r"[-+]?(?:\d[\d,]*\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"

# Standard atomic masses (g/mol). Physical constants.
ATOMIC_MASS = {
    "H": 1.008, "He": 4.0026, "Li": 6.94, "C": 12.011, "N": 14.007, "O": 15.999, "Ne": 20.180, "Na": 22.990,
    "Mg": 24.305, "Al": 26.982, "Si": 28.085, "Ar": 39.948, "K": 39.098, "Ca": 40.078, "Ti": 47.867, "V": 50.942,
    "Cr": 51.996, "Fe": 55.845, "Co": 58.933, "Ni": 58.693, "Cu": 63.546, "Zn": 65.38, "Ge": 72.630, "Kr": 83.798,
    "Zr": 91.224, "Nb": 92.906, "Mo": 95.95, "Pd": 106.42, "Ag": 107.868, "Xe": 131.293, "Ta": 180.948, "W": 183.84,
    "Pt": 195.084, "Au": 196.967, "Pb": 207.2}
ELEMENT_NAMES = {
    "hydrogen": "H", "helium": "He", "lithium": "Li", "carbon": "C", "nitrogen": "N", "oxygen": "O", "neon": "Ne",
    "sodium": "Na", "magnesium": "Mg", "aluminium": "Al", "aluminum": "Al", "silicon": "Si", "argon": "Ar",
    "potassium": "K", "calcium": "Ca", "titanium": "Ti", "vanadium": "V", "chromium": "Cr", "iron": "Fe",
    "cobalt": "Co", "nickel": "Ni", "copper": "Cu", "zinc": "Zn", "germanium": "Ge", "krypton": "Kr",
    "zirconium": "Zr", "niobium": "Nb", "molybdenum": "Mo", "palladium": "Pd", "silver": "Ag", "xenon": "Xe",
    "tantalum": "Ta", "tungsten": "W", "platinum": "Pt", "gold": "Au", "lead": "Pb"}

# energy units -> eV; length units -> angstrom
ENERGY_IN_EV = {"ev": 1.0, "mev": 1e-3, "kcal/mol": 1.0 / 23.060548, "kj/mol": 1.0 / 96.48533, "k": 8.617343e-5,
                "kelvin": 8.617343e-5, "j": 6.241509e18}
LENGTH_IN_ANGSTROM = {"angstrom": 1.0, "angstroms": 1.0, "å": 1.0, "a": 1.0, "ang": 1.0, "nm": 10.0, "pm": 0.01}
SCRIPT_ENERGY_IN_EV = {"metal": 1.0, "real": 1.0 / 23.060548}
TIME_IN_PS = {"fs": 1e-3, "femtosecond": 1e-3, "femtoseconds": 1e-3, "ps": 1.0, "picosecond": 1.0, "picoseconds": 1.0,
              "ns": 1e3}

_POTENTIAL_FILE = re.compile(r"(?<![\w./-])([\w+-]+(?:\.[\w+-]+)*\.(?:eam\.alloy|eam\.fs|eam|alloy|fs|tersoff|sw|meam|adp|set))(?![\w])")
_STRUCTURES = (("fcc", r"\bfcc\b|\bface[- ]cent(?:red|ered)[- ]cubic\b"), ("bcc", r"\bbcc\b|\bbody[- ]cent(?:red|ered)[- ]cubic\b"),
               ("sc", r"\bsimple[- ]cubic\b"), ("diamond", r"\bdiamond(?:[- ]cubic)?\b"),
               ("hcp", r"\bhcp\b|\bhexagonal[- ]close[- ]packed\b"))
_FAMILIES = (("lj", r"\bLennard[- ]Jones\b|\bLJ\b"), ("eam", r"\bembedded[- ]atom\b|\bEAM\b"), ("morse", r"\bMorse\b"),
             ("sw", r"\bStillinger[- ]Weber\b"), ("tersoff", r"\bTersoff\b"), ("buck", r"\bBuckingham\b"))
# pair styles (leading part of the style name) that belong to each family of potential
FAMILY_STYLES = {"lj": ("lj/",), "eam": ("eam", "meam", "adp"), "morse": ("morse",), "sw": ("sw",), "tersoff": ("tersoff",),
                 "buck": ("buck",)}


def _number(text: str) -> float | None:
    try:
        return float(text.replace(",", ""))
    except ValueError:
        return None


def potential_files(statement: str) -> list[str]:
    """Potential file names the statement gives (by their extensions: .eam, .eam.alloy, .eam.fs, .tersoff, .sw, ...)."""
    return list(dict.fromkeys(m.group(1) for m in _POTENTIAL_FILE.finditer(statement or "")))


def symbols_in_name(file_name: str) -> list[str]:
    """Element symbols in a potential file's name: the parts of the name before its extension (split at "_", "-",
    "." and digits) that are one symbol or several written together ("Cu", "CuNi", "FeNiCr"). A part that is not
    made of symbols throughout (an author's name) gives none."""
    out = []
    for part in re.split(r"[_\-.\d]+", file_name.split("/")[-1].split(".")[0]):
        found, rest = [], part
        while rest:
            two, one = rest[:2], rest[:1]
            if len(two) == 2 and two[0].isupper() and two[1].islower() and two in ATOMIC_MASS:
                found.append(two)
                rest = rest[2:]
            elif one.isupper() and one in ATOMIC_MASS:
                found.append(one)
                rest = rest[1:]
            else:
                found = []
                break
        out += found
    return list(dict.fromkeys(out))


def potential_families(statement: str) -> list[str]:
    return [name for name, pat in _FAMILIES if re.search(pat, statement or "", re.I if name not in ("lj", "eam") else 0)
            or (name in ("lj", "eam") and re.search(pat.split("|")[0], statement or "", re.I))]


def structures(statement: str) -> list[str]:
    """Crystal structures the statement names."""
    return [name for name, pat in _STRUCTURES if re.search(pat, statement or "", re.I)]


def elements(statement: str) -> list[str]:
    """Chemical elements the statement names, by their English names or by the leading symbol of a potential file."""
    out = [sym for name, sym in ELEMENT_NAMES.items() if re.search(rf"\b{name}\b", statement or "", re.I)]
    for f in potential_files(statement):
        out += symbols_in_name(f)
    return list(dict.fromkeys(out))


def _quantity(statement: str, name: str, units: str) -> tuple[float, str] | None:
    """`name = value units` (also "name of value units", "name is value units", "name value units")."""
    m = re.search(rf"{name}\s*(?:=|:|\bof\b|\bis\b|\bequal\s+to\b)?\s*({NUMBER})\s*({units})(?![\w])", statement or "", re.I)
    if m is None:
        return None
    v = _number(m.group(1))
    return (v, m.group(2).lower()) if v is not None else None


_ENERGY_UNITS = r"kcal\s*/\s*mol|kJ\s*/\s*mol|meV|eV|K|kelvin"
_LENGTH_UNITS = r"Angstroms?|Å|A|nm|pm"


def lj_epsilon(statement: str) -> tuple[float, str] | None:
    """(value, units) of a stated Lennard-Jones well depth; "epsilon/kB = 119.8 K" gives units "k"."""
    q = _quantity(statement, r"(?:epsilon|ε)(?:\s*/\s*k_?B)?", _ENERGY_UNITS)
    return (q[0], re.sub(r"\s+", "", q[1])) if q else None


def lj_sigma(statement: str) -> tuple[float, str] | None:
    q = _quantity(statement, r"(?:sigma|σ)", _LENGTH_UNITS)
    return q


_SHIFTED = re.compile(r"truncated[- ]and[- ]shifted|cut[- ]and[- ]shifted|shifted\s+(?:to\s+zero\s+)?at\s+the\s+cutoff|\bshifted\s+potential", re.I)
_NOT_SHIFTED = re.compile(r"\bplain(?:ly)?\s+truncat|\bsimple\s+truncation|\bunshifted\b|\bnot\s+shifted\b|\bno\s+(?:energy\s+)?shift\b"
                          r"|\bwithout\s+(?:a\s+|an\s+)?(?:energy\s+)?shift", re.I)
_TAIL = re.compile(r"\btail\)?\s+corrections?\b|\blong[- ]range\s+corrections?\b", re.I)
_NEGATION_BEFORE = re.compile(r"\b(?:no|without|not|neither|omit\w*|neglect\w*)\b[^.;,()]{0,40}$", re.I)


def says_shifted(statement: str) -> bool | None:
    """Whether the statement says the pair potential is shifted to zero at the cutoff: True for "truncated and
    shifted", False for "plain truncation" or "not shifted", None when it says neither (or both)."""
    yes, no = bool(_SHIFTED.search(statement or "")), bool(_NOT_SHIFTED.search(statement or ""))
    return None if yes == no else yes


def says_tail_correction(statement: str) -> bool | None:
    """Whether the statement asks for the long-range tail correction: True when it names one, False when every
    mention is negated ("no tail correction", "without tail corrections"), None when it names none or is mixed."""
    found = [not _NEGATION_BEFORE.search(statement[: m.start()]) for m in _TAIL.finditer(statement or "")]
    return found[0] if found and len(set(found)) == 1 else None


def says_reduced_units(statement: str) -> bool:
    return bool(re.search(r"\breduced\s+(?:Lennard[- ]Jones\s+)?units\b|\bLJ\s+units\b|\bLennard[- ]Jones\s+units\b|\bT\*|\brho\*|\bP\*", statement or "", re.I))


def stated_mass(statement: str) -> float | None:
    """An atomic mass the statement states in g/mol (or amu, or u)."""
    q = _quantity(statement, r"\b(?:atomic\s+)?mass(?:\s+per\s+atom)?", r"g\s*/\s*mol|amu|u|Da")
    return q[0] if q else None


def fixed_lattice_constant(statement: str) -> tuple[float, str] | None:
    """(value, units) of a lattice constant the statement holds fixed: "fixed lattice constant 4.05 Angstrom", or a
    lattice constant given in a statement that says the volume is constant."""
    q = _quantity(statement, r"lattice\s+(?:constant|parameter)(?:\s+a)?", _LENGTH_UNITS)
    if q is None:
        return None
    fixed = re.search(r"\bfixed\s+lattice\s+(?:constant|parameter)|lattice\s+(?:constant|parameter)\s+(?:is\s+)?(?:held\s+|kept\s+)?fixed"
                      r"|\bconstant[- ]volume\b|\bfixed[- ]volume\b|\bNVT\b|\bNVE\b", statement or "", re.I)
    return q if fixed else None


def timestep(statement: str) -> tuple[float, str] | None:
    """(value, units) of a stated integration timestep; units "fs", "ps" or "tau" (reduced)."""
    q = _quantity(statement, r"\btime[- ]?step(?:\s+size)?", r"fs|ps|femtoseconds?|picoseconds?|tau|τ|reduced(?:\s+time)?\s+units?")
    if q is None:
        return None
    u = q[1]
    return q[0], ("tau" if u in ("tau", "τ") or u.startswith("reduced") else u)


_STEPS = rf"(?P<n>{NUMBER})\s*(?:MD\s+)?(?:time[- ]?steps|steps)\b"
_STAGE = r"(?P<stage>production|equilibrat\w*|thermali[sz]\w*)"
# "a production run of exactly 40000 timesteps", "equilibrate for 10000 steps", "the production run is 20000 steps"
_STAGE_THEN_STEPS = re.compile(_STAGE + r"(?:\s+[\w-]+){0,4}?\s+(?:of|for|lasting|is|takes|over)\s+(?:exactly\s+|about\s+)?" + _STEPS, re.I)
# "40000 timesteps of production", "10000 steps of NVT equilibration"
_STEPS_THEN_STAGE = re.compile(_STEPS + r"\s+of\s+(?:[\w-]+\s+){0,2}?" + _STAGE, re.I)
_INTERVAL_BEFORE = re.compile(r"\b(?:every|each|per|all|once\s+in|interval\s+of|blocks?\s+of|windows?\s+of)\s*$", re.I)


def run_lengths(statement: str) -> dict[str, int]:
    """{"production": steps, "equilibration": steps}: the numbers of steps the statement gives for the two stages.
    Only a count tied to the stage by the sentence itself is taken: "a production run of exactly 40000 timesteps",
    "equilibrate for 10000 steps", "40000 steps of production". A count that is an interval ("every 10 steps of
    the production run", "blocks of 1000 steps") is not a length; a stage given two different lengths is left out."""
    found: dict[str, set[int]] = {"production": set(), "equilibration": set()}
    text = statement or ""
    for pattern in (_STAGE_THEN_STEPS, _STEPS_THEN_STAGE):
        for m in pattern.finditer(text):
            n = _number(m.group("n"))
            if n is None or n != int(n) or n <= 0 or _INTERVAL_BEFORE.search(text[: m.start("n")]):
                continue
            if re.search(r"\b(?:every|each|per)\b", m.group(0), re.I):
                continue
            found["production" if m.group("stage").lower().startswith("production") else "equilibration"].add(int(n))
    return {stage: next(iter(v)) for stage, v in found.items() if len(v) == 1}
