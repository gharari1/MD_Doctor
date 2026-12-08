"""Checks of the script against what the statement asks for, beyond temperature.

Each compares a condition read from the statement (spec.py) with what the script sets and, where the log allows,
with what the run did. Each abstains when the statement does not give the condition or gives it in units the
check cannot bring to the script's.

system_size   number of atoms in the log against the statement's, within 1 %.
ensemble      NVT or NVE asked and a barostat acts; NVE asked and a thermostat acts.
              Whether the statement names an ensemble for the measurement is read from its own words, clause
              by clause, with no model: a thermostat or barostat named only in a clause that prepares the
              sample (equilibrate, melt, relax, with nothing measured in it), or said to be absent or switched
              off, does not name the ensemble of the measurement.
              A fixed temperature at constant volume and no thermostat in the production run, two cases:
              (a) the statement names the canonical ensemble or a thermostat for the measurement (NVT,
              canonical, thermostat, isothermal, constant temperature): fails. The statement asked for it.
              (b) the statement only gives a temperature and a fixed volume: a constant-energy run is one way
              to be at that temperature, provided its energy is the right one. It is judged by what it did: the
              production run's mean temperature must lie within one canonical standard deviation of the
              target, T * sqrt(2 / (3 N)). That is the spread of the kinetic temperature of N atoms in the
              canonical ensemble at T, and an upper bound, sqrt(kB / C_V) <= sqrt(2 / (3 N)), on the spread of
              the temperatures at which constant-energy runs started from canonical states settle. Outside
              it, the run is not a sample at the stated temperature. No usable temperature in the log:
              abstains.
              A pressure asked (NPT or NPH) and no barostat in the production run, three cases:
              (a) the statement names a constant-pressure ensemble or a barostat for the measurement; or no
              stage of the script ever had a barostat; or the reported quantity is the volume itself (a
              density, a lattice constant), which a fixed-volume run does not sample: fails.
              (b) otherwise the production run keeps the volume a barostatted stage left, which is one way to
              be at the stated pressure. It is judged by what it did: the production run's mean pressure
              against the stated one. Under a barostat the volume fluctuates with standard deviation sd_V,
              sd_V^2 = kB T V kappa_T, and a sample held at a volume dV away from the mean sits at a pressure
              -dV / (V kappa_T) away, so a volume drawn from that distribution gives a pressure offset of
              standard deviation kB T / sd_V. sd_V is measured on the second half of the last barostatted
              stage. The run passes within max(5 standard errors, the pressure check's margin, 4 kB T / sd_V):
              four standard deviations of the draw, as the temperature check allows a constant-energy run.
              (c) the log does not hold the pressure or the volume fluctuation: abstains.
pressure      the barostat's target against the statement's, within max(1 %, one pressure unit of the script);
              and the production run's mean pressure against it, within 5 standard errors plus that margin.
state_density constant-volume runs: N/V (reduced units) or mass density (one-type systems) against the
              statement's, within 1 %.
timestep      (a) against the statement's, within 1 %, when it gives one;
              (b) a sanity bound: x = sqrt(kB T / m) * dt / (V/N)^(1/3), the fraction of the interatomic spacing a
              thermal atom covers in one step. Ordinary MD has x between about 3e-4 and 6e-3 (1 to 2 fs for a
              metal at room temperature, 0.005 tau for a Lennard-Jones liquid). x > 0.02 fails: no integrator
              follows atoms that cross 2 % of their spacing per step. x < 3e-5 fails: ten times below the bottom
              of the ordinary range, the signature of a timestep written for another units style.
force_field   pair cutoff against the statement's, within 1 %; tail correction and energy shift switched as the
              statement says.
element_map   eam/alloy and eam/fs: each atom type's mass, when the script sets it, against the standard atomic
              mass of the element that pair_coeff maps to that type, within 2 %.

Added in vG1. These read what the statement fixes from its own words (statement_text.py), with no model:

force_field   also: the kind of potential the statement names against the pair style; the potential file it names
              against the file in pair_coeff; a stated Lennard-Jones epsilon and sigma against pair_coeff, in the
              script's units, within 1 %; and in reduced units, where epsilon and sigma are the units themselves,
              epsilon = sigma = 1 for a one-component system.
mass          pair styles that take the mass from the script: the mass of a one-component system against the
              standard atomic mass of the substance the statement names (or the mass it states), within 1 %; in
              reduced units, where the mass is the unit, against 1.
structure     the crystal structure the statement names for a solid sample against the `lattice` style.
state_density also: a lattice constant the statement holds fixed, as the volume per atom a^3 / (atoms per cell),
              against the box, within 1 % in volume.
coupling_times every thermostat and barostat: its relaxation time against the timestep and against the time it
              acts for. A Nose-Hoover relaxation time under 5 timesteps cannot be integrated (the LAMMPS manual
              asks for about 100 timesteps for the temperature and 1000 for the pressure); a relaxation time
              longer than the whole time the fix is in force means the coupling never acts (judged for the
              last stage that has a coupling of that kind, the one that sets the state the result is measured
              in). Both are what a relaxation time written in the wrong time unit looks like.
run_length    the number of steps the statement gives for the production run against the script's last run,
              within 1 %; and the number it gives for the equilibration against the dynamics before that run,
              which may be longer than stated (a melting stage added) and not shorter.
"""
from __future__ import annotations

import math
import re

import numpy as np

from .. import lammps_script, properties, statement_text, stats
from .base import Check, CheckResult, FAIL, Material
from .temperature import TemperatureCheck

REL = 0.01
CONSTANT_ENERGY_BAND = 1.0      # canonical standard deviations, T * sqrt(2 / (3 N)), within which a constant-energy
                                # production run stands for a temperature the statement fixes without naming an ensemble
VOLUME_DRAW_SIGMAS = 4.0        # standard deviations of the constant-pressure volume distribution within which a fixed
                                # production volume stands for a pressure the statement gives without naming an ensemble
                                # (the number the temperature check allows a constant-energy run, for the same reason)
MIN_VOLUME_ROWS = 8             # rows of the barostatted stage's second half needed to measure its volume fluctuation
NKTV2P = {"lj": 1.0, "metal": 1.6021765e6, "real": 68568.415}    # energy / volume in the script's pressure units
TIMESTEP_HIGH, TIMESTEP_LOW = 0.02, 3e-5
TIMESTEP_SUSPECT = 0.008        # from here up to TIMESTEP_HIGH a thermostatted run gets a constant-energy test
TAIL_DRIFT_LIMIT = 0.005        # total-energy drift over the diagnostic's constant-energy tail, as a fraction of the
TAIL_SPREAD_LIMIT = 0.05        # mean kinetic energy; and its scatter around that drift
PRESSURE_TO_BAR = {"bar": 1.0, "bars": 1.0, "atm": 1.01325, "pa": 1e-5, "kpa": 1e-2, "mpa": 10.0, "gpa": 1e4, "kbar": 1e3}
SCRIPT_PRESSURE_IN_BAR = {"metal": 1.0, "real": 1.01325}
TIME_TO_PS = {"ps": 1.0, "fs": 1e-3, "ns": 1e3}
SCRIPT_TIME_IN_PS = {"metal": 1.0, "real": 1e-3}
DEFAULT_SKIN = {"lj": 0.3, "metal": 2.0, "real": 2.0}
ATOMIC_MASS = properties.ATOMIC_MASS


# Ways of writing a unit that mean the same; the checks compare the short form.
_UNIT_ALIASES = {"femtosecond": "fs", "femtoseconds": "fs", "picosecond": "ps", "picoseconds": "ps", "nanosecond": "ns",
                 "nanoseconds": "ns", "atmosphere": "atm", "atmospheres": "atm", "pascal": "pa", "pascals": "pa",
                 "gigapascal": "gpa", "gigapascals": "gpa", "megapascal": "mpa", "megapascals": "mpa",
                 "kilopascal": "kpa", "kilopascals": "kpa", "kilobar": "kbar", "ang": "angstrom", "ångström": "angstrom",
                 "ångstrom": "angstrom", "reduced units": "reduced", "lj units": "reduced", "lennard-jones units": "reduced",
                 "dimensionless": "reduced", "τ": "tau", "σ": "sigma", "g/cm³": "g/cm^3", "g cm^-3": "g/cm^3",
                 "g/cm**3": "g/cm^3", "kg/m³": "kg/m^3"}


def _q(targets: dict, key: str) -> tuple[float | None, str]:
    t = (targets or {}).get(key) or {}
    v = t.get("value") if isinstance(t, dict) else None
    ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    units = str((t.get("units") if isinstance(t, dict) else "") or "").strip().lower()
    return (float(v) if ok else None), _UNIT_ALIASES.get(units, units)


def barostats(seg: lammps_script.Segment) -> list[tuple[lammps_script.Command, float | None, float | None]]:
    """(command, Pstart, Pstop) of every fix in force that controls pressure."""
    out = []
    for c in seg.fixes.values():
        style = lammps_script.strip_suffix(c.args[2]) if len(c.args) >= 3 else ""
        if style.split("/")[0] in ("npt", "nph") or style == "press/berendsen":
            a, p = list(c.args), (None, None)
            for key in ("iso", "aniso", "tri", "x", "y", "z"):
                if key in a and a.index(key) + 2 < len(a):
                    i = a.index(key)
                    p = (lammps_script.number(a[i + 1]), lammps_script.number(a[i + 2]))
                    break
            out.append((c, *p))
    return out


def box_volume(m: Material) -> float | None:
    """The volume: the production run's Volume column if the log has one, else the box as created."""
    b = m.production_block
    if b is not None and b.column("Volume") is not None and b.rows:
        return float(np.mean(b.column("Volume")))
    hit = re.findall(r"orthogonal box = \(([^)]*)\) to \(([^)]*)\)", m.log_text)
    if not hit:
        return None
    try:
        lo, hi = [float(x) for x in hit[-1][0].split()], [float(x) for x in hit[-1][1].split()]
    except ValueError:
        return None
    return float(np.prod([h - l for l, h in zip(lo, hi)])) if len(lo) == 3 == len(hi) else None


def masses(script: lammps_script.Script) -> dict[str, float]:
    out = {}
    for c in script.find("mass"):
        if len(c.args) >= 2:
            v = lammps_script.number(c.args[1], script.variables)
            if v is not None and v > 0:
                out[c.args[0]] = v
    return out


def _fail(check: Check, summary: str, evidence: dict, family: str, suggestion: str) -> CheckResult:
    return CheckResult(check.name, FAIL, summary, evidence, fault_family=family, suggestion=suggestion, needs_rerun=True)


class SystemSizeCheck(Check):
    name, group = "system_size", "statement"

    def run(self, m, targets):
        want, have = (targets or {}).get("n_atoms"), m.log.natoms
        if not want or not have:
            return self.abstain("The statement gives no number of atoms, or the log does not show one.")
        if abs(have - want) <= REL * want:
            return self.passed(f"{have} atoms, as the statement asks.", atoms=have, asked=want)
        return _fail(self, f"The statement asks for {want} atoms; the simulation has {have}.", {"atoms": have, "asked": want},
                     "initialization", f"Build the system with {want} atoms (the region and lattice that create_atoms fills), "
                     "at the density or lattice constant the statement gives.")


_FIXED_TEMPERATURE_WORDS = re.compile(
    r"\bNVT\b|\bcanonical\b|thermostat|\bisothermal\b|\bconstant[- ]temperature\b|\bNos[eé][- –]Hoover\b|\bLangevin\b"
    r"|\bBerendsen\b", re.I)
_FIXED_PRESSURE_WORDS = re.compile(r"\bNPT\b|\bNPH\b|isobaric|\bisenthalpic\b|barostat|\bconstant[- ]pressure\b", re.I)
_CONSTANT_ENERGY_WORDS = re.compile(r"\bNVE\b|\bmicrocanonical\b|\bconstant[- ](?:total[- ])?energy\b", re.I)
# A statement is read clause by clause: sentences, and the parts of a sentence that words of sequence separate.
_CLAUSE_BREAK = re.compile(r"[.;:!?](?=\s|$)|\n|\b(?:and\s+)?then\b|\bbefore\b|\bafter(?:wards)?\b|\bfollowed\s+by\b"
                           r"|\bprior\s+to\b|\bsubsequently\b", re.I)
_PREPARATION = re.compile(r"\bequilibrat|\bthermali[sz]|\bmelt|\banneal|\bprepar|\brelax|\bwarm[- ]?up", re.I)
_MEASUREMENT = re.compile(r"\bproduction\b|\bmeasur|\bsampl|\baverag|\bcomput|\bcalculat|\breport|\bcollect|\bthroughout\b", re.I)
_SWITCHED_OFF = re.compile(
    r"\b(?:without|no|remov\w*|switch\w*\s+off|turn\w*\s+off)\s+(?:the\s+|a\s+|an\s+|any\s+)?(?:[\w-]+\s+){0,2}?(?:thermostat|barostat)"
    r"|(?:thermostat|barostat)\w*\s+(?:is\s+|are\s+|was\s+)?(?:then\s+)?(?:removed|switched\s+off|turned\s+off)", re.I)


def names_for_measurement(statement: str, words: re.Pattern) -> bool:
    """True when one of `words` occurs in a clause of the statement that is about the measurement: not a clause
    that only prepares the sample (it speaks of equilibrating, melting, relaxing and of nothing that is measured),
    and not one that says the thing is absent or switched off. Read from the words, with no model, so it is the
    same every time."""
    for clause in _CLAUSE_BREAK.split(_SWITCHED_OFF.sub(" ", statement or "")):
        if not clause or not words.search(clause):
            continue
        if _PREPARATION.search(clause) and not _MEASUREMENT.search(clause):
            continue
        return True
    return False


def names_fixed_temperature_ensemble(statement: str) -> bool:
    """True when the statement's own words ask for the temperature to be held while the result is measured (the
    canonical ensemble by name, or a thermostat), and not merely for a temperature, or for a thermostat while the
    sample is prepared. A statement that asks for a constant-energy measurement in words does not."""
    if _CONSTANT_ENERGY_WORDS.search(statement or ""):
        return False
    return names_for_measurement(statement, _FIXED_TEMPERATURE_WORDS)


def names_fixed_pressure_ensemble(statement: str) -> bool:
    """The same for the pressure: a constant-pressure ensemble by name, or a barostat, for the measurement."""
    return names_for_measurement(statement, _FIXED_PRESSURE_WORDS)


def stated_pressure(m: Material, targets: dict) -> tuple[float, str, float] | None:
    """(the statement's pressure in the script's units, the name of those units, the margin a setting may differ
    by), or None when the statement gives no pressure or its units cannot be brought to the script's."""
    want, units = _q(targets, "pressure")
    if want is None:
        return None
    if m.script.units == "lj":
        if units not in ("reduced", "lj", ""):
            return None
        target, unit_name = want, "reduced units"
    elif m.script.units in SCRIPT_PRESSURE_IN_BAR and units in PRESSURE_TO_BAR:
        target = want * PRESSURE_TO_BAR[units] / SCRIPT_PRESSURE_IN_BAR[m.script.units]
        unit_name = "bar" if m.script.units == "metal" else "atm"
    elif want == 0.0:
        target, unit_name = 0.0, "(zero in any units)"
    else:
        return None
    return target, unit_name, max(REL * abs(target), 1e-3 if m.script.units == "lj" else 1.0)


class EnsembleCheck(Check):
    name, group = "ensemble", "statement"

    def _constant_energy_at_fixed_temperature(self, m, targets, ev):
        """The statement gives a temperature at constant volume, names no ensemble, and the production run has no
        thermostat: judged by the temperature the run sat at."""
        measured = (TemperatureCheck().run(m, targets).evidence or {}).get("measured")
        if not measured:
            return CheckResult(self.name, "abstain", "The statement gives a temperature at constant volume without naming an "
                               "ensemble, and the production run is at constant energy; the log has no usable temperature "
                               "to judge it by.", ev)
        target = measured["mean"] - measured["deviation"]
        band = CONSTANT_ENERGY_BAND * math.sqrt(2.0 / (3.0 * measured["natoms"])) * target
        ev.update(target=target, mean_temperature=measured["mean"], standard_error=measured["sem"], deviation=measured["deviation"],
                  natoms=measured["natoms"], canonical_band=band, deviation_over_band=abs(measured["deviation"]) / band)
        if abs(measured["deviation"]) <= band:
            return self.passed(f"No thermostat acts in the production run, and the statement names no ensemble: the "
                               f"constant-energy run sits at {measured['mean']:.6g}, {measured['deviation']:+.3g} from the "
                               f"target and within the canonical spread for {measured['natoms']} atoms ({band:.3g}).", **ev)
        return _fail(self, f"The statement asks for a temperature of {target:g} at constant volume, and the production run "
                     f"has no thermostat: it runs at constant energy and sits at {measured['mean']:.6g} +/- "
                     f"{measured['sem']:.2g}, {measured['deviation']:+.3g} from the target. A constant-energy run stands for "
                     f"the stated temperature only within the canonical spread for {measured['natoms']} atoms, "
                     f"{band:.3g} (sqrt(2/(3N)) of the target); this one is {abs(measured['deviation']) / band:.1f} times "
                     "that away.", ev, "ensemble_thermostat",
                     "Hold the temperature during the production run itself: replace its constant-energy integrator "
                     "with `fix ID all nvt temp T T Tdamp` at the stated temperature (Tdamp about 100 timesteps, in "
                     "time units). A thermostat during equilibration only is not enough: the constant-energy run "
                     "that follows settles at a temperature that differs from the target by a few percent.")

    def _fixed_volume_at_stated_pressure(self, m, targets, ev, stage):
        """The statement gives a pressure, names no ensemble, and the production run keeps the volume an earlier
        barostatted stage left: judged by the pressure the run sat at."""
        b, want = m.production_block, stated_pressure(m, targets)
        press = b.column("Press") if b is not None else None
        temp = b.column("Temp") if b is not None else None
        blocks = m.log.blocks
        vb = blocks[stage.index] if len(blocks) == len(m.script.segments) and blocks[stage.index].kind == "run" else None
        vol = vb.column("Volume") if vb is not None else None
        vol = vol[len(vol) // 2:] if vol is not None else None
        sd_v = float(np.std(vol, ddof=1)) if vol is not None and len(vol) >= MIN_VOLUME_ROWS else 0.0
        ev["barostatted_stage"] = stage.command.text
        if (want is None or press is None or len(press) < 8 or temp is None or sd_v <= 0.0
                or m.script.units not in NKTV2P or m.script.units not in properties.KB):
            return CheckResult(self.name, "abstain", "The statement gives a pressure without naming an ensemble, and the "
                               "production run keeps the volume a barostatted stage left; the log does not hold what is "
                               "needed to judge it (the stated pressure in the script's units, the production run's "
                               "pressure, or the volume fluctuation of the barostatted stage).", ev)
        target, unit_name, margin = want
        mean, sem, _ = stats.mean_and_sem(press)
        draw = NKTV2P[m.script.units] * properties.KB[m.script.units] * float(np.mean(temp)) / sd_v
        tolerance = max(5.0 * sem, margin, VOLUME_DRAW_SIGMAS * draw)
        ev.update(target=target, units=unit_name, mean_pressure=mean, standard_error=sem, deviation=mean - target,
                  volume_sd_under_barostat=sd_v, pressure_sd_of_a_volume_draw=draw, tolerance=tolerance,
                  deviation_over_draw_sd=abs(mean - target) / draw)
        if abs(mean - target) <= tolerance:
            return self.passed(f"No barostat acts in the production run, and the statement names no ensemble: the "
                               f"fixed-volume run sits at a pressure of {mean:.6g}, {mean - target:+.3g} from the target and "
                               f"within what a volume drawn at that pressure gives ({draw:.3g} per standard deviation of "
                               f"the volume).", **ev)
        return _fail(self, f"The statement asks for a pressure of {target:g} {unit_name}, and the production run has no "
                     f"barostat: it keeps a fixed volume and sits at {mean:.6g} +/- {sem:.2g}, {mean - target:+.3g} from "
                     f"the target. A volume that the stated pressure visits would put the run within {tolerance:.3g} "
                     f"({VOLUME_DRAW_SIGMAS:g} standard deviations of the volume under the barostat, {draw:.3g} each in "
                     f"pressure); this one is {abs(mean - target) / draw:.1f} of them away.", ev, "ensemble_thermostat",
                     "Run the production (and the equilibration before it) with a barostat at the stated pressure: "
                     "`fix ID all npt temp Tstart Tstop Tdamp iso Pstart Pstop Pdamp`, with the temperature and "
                     "pressure of the statement, in place of the constant-volume integrator.")

    def run(self, m, targets):
        want, seg = (targets or {}).get("ensemble"), m.script.production_segment()
        if want not in ("NVE", "NVT", "NPT", "NPH") or seg is None or m.script.control_flow:
            return self.abstain("The statement names no ensemble for a dynamics run.")
        thermo, baro = seg.thermostats, barostats(seg)
        ev = {"asked": want, "thermostats": [t.command.text for t in thermo], "barostats": [b[0].text for b in baro]}
        if want in ("NPT", "NPH") and not baro:
            ev["ensemble_named_in_statement"] = names_fixed_pressure_ensemble(m.statement)
            stage = next((s for s in reversed(m.script.segments[: seg.index]) if s.kind == "run" and barostats(s)), None)
            if not ev["ensemble_named_in_statement"] and stage is not None and m.kind not in ("density", "lattice_constant"):
                return self._fixed_volume_at_stated_pressure(m, targets, ev, stage)
            return _fail(self, f"The statement asks for the {want} ensemble, but nothing controls the pressure in the "
                         "production run: the volume is fixed.", ev, "ensemble_thermostat",
                         "Run the production (and the equilibration before it) with a barostat at the stated pressure: "
                         "`fix ID all npt temp Tstart Tstop Tdamp iso Pstart Pstop Pdamp`, with the temperature and "
                         "pressure of the statement, in place of the constant-volume integrator.")
        if want in ("NVT", "NVE") and baro:
            return _fail(self, f"The statement asks for the {want} ensemble, but `{baro[0][0].text}` changes the volume "
                         "in the production run.", ev, "ensemble_thermostat",
                         "Keep the volume fixed in the production run: replace the barostatted integrator with the "
                         "constant-volume one for the stated ensemble.")
        if want == "NVT" and not thermo:
            ev["ensemble_named_in_statement"] = names_fixed_temperature_ensemble(m.statement)
            if not ev["ensemble_named_in_statement"]:
                return self._constant_energy_at_fixed_temperature(m, targets, ev)
            return _fail(self, "The statement asks for a fixed temperature at constant volume (the canonical, NVT, ensemble), "
                         "but no thermostat acts in the production run: it runs at constant energy, at whatever "
                         "temperature that energy gives.", ev, "ensemble_thermostat",
                         "Hold the temperature during the production run itself: replace its constant-energy integrator "
                         "with `fix ID all nvt temp T T Tdamp` at the stated temperature (Tdamp about 100 timesteps, in "
                         "time units). A thermostat during equilibration only is not enough: the constant-energy run "
                         "that follows settles at a temperature that differs from the target by a few percent.")
        if want == "NVE" and thermo:
            return _fail(self, f"The statement asks for a constant-energy (NVE) production run, but `{thermo[0].command.text}` "
                         "thermostats it.", ev, "ensemble_thermostat",
                         "Thermostat only the equilibration; remove the thermostat before the production run and "
                         "integrate it with fix nve.")
        return self.passed(f"The production run's fixes are consistent with {want}.", **ev)

    def recheck_script(self, script, targets, finding):
        seg, want = script.production_segment(), (targets or {}).get("ensemble")
        if seg is None or script.control_flow:
            return []
        out = []
        if want in ("NPT", "NPH") and not barostats(seg):
            out.append("the corrected in.lammps still has no barostat in the production run")
        if want in ("NVT", "NVE") and barostats(seg):
            out.append("the corrected in.lammps still has a barostat in the production run")
        if want == "NVE" and seg.thermostats:
            out.append("the corrected in.lammps still thermostats the production run")
        if want == "NVT" and not seg.thermostats:
            out.append("the corrected in.lammps still has no thermostat in the production run (the last run command)")
        return out


class PressureCheck(Check):
    name, group = "pressure", "statement"

    def run(self, m, targets):
        want, units = _q(targets, "pressure")
        seg = m.script.production_segment()
        if want is None or seg is None or m.script.control_flow:
            return self.abstain("The statement fixes no pressure.")
        if m.script.units == "lj":
            if units not in ("reduced", "lj", ""):
                return self.abstain("The statement's pressure is not in reduced units and the script is.")
            target, unit_name = want, "reduced units"
        elif m.script.units in SCRIPT_PRESSURE_IN_BAR and units in PRESSURE_TO_BAR:
            target = want * PRESSURE_TO_BAR[units] / SCRIPT_PRESSURE_IN_BAR[m.script.units]
            unit_name = "bar" if m.script.units == "metal" else "atm"
        else:
            if want != 0.0:
                return self.abstain(f"The statement's pressure units `{units}` cannot be brought to the script's.")
            target, unit_name = 0.0, "(zero in any units)"
        baro = barostats(seg)
        if not baro:
            return self.abstain("No barostat in the production run (see the ensemble check).")
        margin = max(REL * abs(target), 1e-3 if m.script.units == "lj" else 1.0)
        ev = {"target": target, "units": unit_name, "barostats": [b[0].text for b in baro]}
        wrong = [(c, a, b) for c, a, b in baro if any(v is not None and abs(v - target) > margin for v in (a, b))]
        if wrong:
            c, a, b = wrong[0]
            return _fail(self, f"The statement asks for a pressure of {target:g} {unit_name}, but `{c.text}` (line {c.line}) "
                         f"sets the barostat to {a:g} -> {b:g}.", ev, "ensemble_thermostat",
                         f"Set the barostat's start and stop pressure to {target:g} in fix {c.args[0]}, and in any earlier "
                         "stage that prepares the state.")
        b = m.production_block
        press = b.column("Press") if b is not None else None
        if press is not None and len(press) >= 8:
            mean, sem, _ = stats.mean_and_sem(press)
            ev["measured"] = {"mean": mean, "sem": sem, "samples": int(len(press))}
            if abs(mean - target) > 5.0 * sem + margin:
                return _fail(self, f"The barostat is set to {target:g} {unit_name}, but the production run's mean pressure "
                             f"is {mean:.6g} +/- {sem:.2g}.", ev, "ensemble_thermostat",
                             "Give the barostat a damping time short enough to reach the target and equilibrate until "
                             "the pressure has settled before the production run.")
        return self.passed(f"The barostat targets {target:g} {unit_name}, as the statement asks.", **ev)

    def recheck_script(self, script, targets, finding):
        seg, target = script.production_segment(), finding.evidence.get("target")
        if seg is None or target is None or script.control_flow:
            return []
        margin = max(REL * abs(target), 1e-3 if script.units == "lj" else 1.0)
        return [f"in the corrected in.lammps, `{c.text}` still sets the barostat to {a:g} -> {b:g}, not {target:g}"
                for c, a, b in barostats(seg) if any(v is not None and abs(v - target) > margin for v in (a, b))]


class StateDensityCheck(Check):
    name, group = "state_density", "statement"

    def run(self, m, targets):
        want, units = _q(targets, "density")
        seg = m.script.production_segment()
        if (want is None or want <= 0) and seg is not None:
            fixed = self._fixed_lattice_constant(m)
            if fixed is not None:
                return fixed
        if want is None or want <= 0 or seg is None:
            return self.abstain("The statement fixes no density.")
        if barostats(seg):
            return self.abstain("The production run is at constant pressure; its density is a result, not a setting.")
        vol, n = box_volume(m), m.log.natoms
        if not vol or not n:
            return self.abstain("The log shows neither the box nor the number of atoms.")
        u = units.replace(" ", "")
        if m.script.units == "lj" and (u in ("reduced", "lj", "") or "sigma" in u):
            have, name = n / vol, "reduced number density"
        elif m.script.units in ("metal", "real") and u in ("g/cm^3", "g/cm3", "g/cc", "kg/m^3", "kg/m3"):
            mass = properties.total_mass(m.script, n)
            if mass is None:
                return self.abstain("The mass density needs the atomic masses, which the script does not set for a single type.")
            if MassCheck().run(m, targets).verdict == FAIL:
                # the density would be computed with a mass that is itself wrong: one finding, about the mass, and
                # none that sends the correction to the box
                return self.abstain("The mass density rests on the script's atomic mass, which the mass check finds wrong; "
                                    "the box is not judged until the mass is right.")
            have = mass * properties.MASS_DENSITY_FACTOR / vol * (1000.0 if u.startswith("kg") else 1.0)
            name = f"mass density in {units}"
        else:
            return self.abstain(f"The statement's density units `{units}` cannot be compared with the script's box.")
        ev = {"asked": want, "measured": have, "atoms": n, "volume": vol, "quantity": name}
        if abs(have - want) <= REL * want:
            return self.passed(f"The {name} is {have:.5g}, as the statement asks.", **ev)
        # what to write, where the script builds a cubic lattice: the number itself
        lattice = next((c for c in reversed(m.script.find("lattice")) if c.args), None)
        basis = properties.ATOMS_PER_CELL.get(lattice.args[0]) if lattice is not None else None
        concrete = ""
        if basis and m.script.units == "lj":
            concrete = (f" In reduced units the lattice command takes the density itself: `lattice {lattice.args[0]} {want:g}`, "
                        "with the region in lattice units as it is.")
        elif basis and m.script.units in ("metal", "real"):
            a = (basis * (vol * have / n) / want) ** (1.0 / 3.0)       # vol * have / n: mass per atom in the density's units
            concrete = (f" For the {lattice.args[0]} lattice that is a lattice constant of {a:.5g} Angstrom: `lattice "
                        f"{lattice.args[0]} {a:.5g}`, with the region in lattice units as it is.")
        return _fail(self, f"The statement asks for a {name} of {want:g}; the simulation box holds {n} atoms in a volume of "
                     f"{vol:.6g}, which is {have:.5g}.", ev, "units_parameters",
                     f"Build the box so that the {name} is {want:g} (the lattice command's density or lattice constant, "
                     f"and the region size), keeping the number of atoms the statement asks for.{concrete}")


    def _fixed_lattice_constant(self, m):
        """A lattice constant the statement holds fixed, against the volume per atom of the box. None when the
        statement fixes none, or the comparison cannot be made."""
        got = statement_text.fixed_lattice_constant(m.statement)
        names = statement_text.structures(m.statement)
        if got is None or len(names) != 1 or names[0] not in properties.ATOMS_PER_CELL or m.script.units == "lj":
            return None
        if any(barostats(s) for s in m.script.segments) or got[1] not in statement_text.LENGTH_IN_ANGSTROM:
            return None
        vol, n = box_volume(m), m.log.natoms
        if not vol or not n:
            return None
        a = got[0] * statement_text.LENGTH_IN_ANGSTROM[got[1]]
        want, have = a ** 3 / properties.ATOMS_PER_CELL[names[0]], vol / n
        ev = {"lattice_constant_asked": a, "structure": names[0], "volume_per_atom_asked": want, "volume_per_atom": have,
              "lattice_constant_of_the_box": (have * properties.ATOMS_PER_CELL[names[0]]) ** (1.0 / 3.0), "atoms": n, "volume": vol}
        if abs(have - want) <= REL * want:
            return self.passed(f"The box holds the {names[0]} crystal at the lattice constant the statement fixes ({a:g}).", **ev)
        return _fail(self, f"The statement fixes the lattice constant at {a:g} Angstrom ({names[0]}: {want:.5g} cubic Angstrom per "
                     f"atom); the box holds {n} atoms in {vol:.6g}, which is {have:.5g} per atom, a lattice constant of "
                     f"{ev['lattice_constant_of_the_box']:.5g}.", ev, "units_parameters",
                     f"Set the lattice constant to {a:g} in the `lattice` command (in the script's length units), with the "
                     "region in lattice units, keeping the number of atoms.")


class TimestepCheck(Check):
    name, group = "timestep", "statement"

    def run(self, m, targets):
        seg = m.script.production_segment()
        if seg is None:
            return self.abstain("The script runs no dynamics.")
        dt = seg.timestep if seg.timestep is not None else properties.DEFAULT_TIMESTEP.get(m.script.units)
        if dt is None or dt <= 0:
            return self.abstain("The timestep cannot be read from the script.")
        ev: dict = {"timestep": dt, "units_style": m.script.units}
        want, units = _q(targets, "timestep")
        units = _UNIT_ALIASES.get(units, units)
        if want is None:                                  # the model's reading gave none: the statement's own words
            said = statement_text.timestep(m.statement)
            if said is not None:
                want, units = said[0], _UNIT_ALIASES.get(said[1], said[1])
        if want is not None:
            target = None
            if m.script.units == "lj" and (units in ("reduced", "lj", "tau", "") or "tau" in units):
                target = want
            elif m.script.units in SCRIPT_TIME_IN_PS and units in TIME_TO_PS:
                target = want * TIME_TO_PS[units] / SCRIPT_TIME_IN_PS[m.script.units]
            if target is not None:
                ev["asked"] = target
                if abs(dt - target) > REL * target:
                    return _fail(self, f"The statement asks for a timestep of {want:g} {units or 'reduced units'} "
                                 f"({target:g} in the script's units); the script uses {dt:g}.", ev, "units_parameters",
                                 f"Set `timestep {target:g}`.")
        # sanity bound from thermal motion
        t_want, t_units = _q(targets, "temperature")
        b = m.production_block
        temp = t_want if (t_want and t_units == m.script.temperature_units.lower()) else None
        if temp is None and b is not None and b.column("Temp") is not None and b.rows:
            temp = float(np.mean(b.column("Temp")))
        ms, vol, n = masses(m.script), box_volume(m), m.log.natoms
        if not temp or temp <= 0 or not ms or not vol or not n:
            return self.passed("The timestep matches the statement's.", **ev) if "asked" in ev else self.abstain(
                "Temperature, masses or box are missing, so the timestep cannot be put on a physical scale.", **ev)
        v = properties.thermal_velocity(m.script, temp, min(ms.values()))
        if v is None:
            return self.abstain(f"No constants for units style {m.script.units}.", **ev)
        spacing = (vol / n) ** (1.0 / 3.0)
        x = v * dt / spacing
        ev.update(thermal_velocity=v, spacing=spacing, fraction_of_spacing_per_step=x)
        sensible = float(f"{0.0045 * spacing / v:.1g}")           # one significant figure: 0.005 tau for a LJ liquid
        if x > TIMESTEP_HIGH:
            return _fail(self, f"The timestep {dt:g} is far too large: at thermal speed an atom covers {x:.1%} of the "
                         f"interatomic spacing in one step (ordinary MD stays below 1 %).", ev, "integration_stability",
                         f"Use a timestep of the order of {sensible:.2g} in the script's time units, and scale the numbers "
                         "of steps so that the simulated times stay what they were meant to be.")
        if x < TIMESTEP_LOW:
            return _fail(self, f"The timestep {dt:g} is far too small for these units: at thermal speed an atom covers "
                         f"{x:.1e} of the interatomic spacing per step, so the run covers almost no physical time. It "
                         "looks like a value written for another units style.", ev, "units_parameters",
                         f"Use a timestep of the order of {sensible:.2g} in the script's time units.")
        if x >= TIMESTEP_SUSPECT and (seg.thermostats or barostats(seg)):
            # A thermostat removes the energy a poor integration adds, so the log looks healthy. Only a run at
            # constant energy with the same timestep shows whether the integration is sound.
            test = m.diagnose({"energy"}).get("energy")
            if test is None:
                return CheckResult(self.name, "abstain", f"The timestep {dt:g} moves a thermal atom {x:.2%} of the interatomic "
                                   "spacing per step, where only a constant-energy test can tell whether it is sound, and "
                                   "no LAMMPS run was available for one.", {**ev, "no_diagnostic": True})
            ev["constant_energy_test"] = test
            if abs(test["drift"]) > TAIL_DRIFT_LIMIT or test["spread"] > TAIL_SPREAD_LIMIT:
                return _fail(self, f"The timestep {dt:g} is too large. With the thermostat and barostat removed and the same "
                             f"timestep, the total energy drifts by {test['drift']:+.2%} of the kinetic energy in "
                             f"{test['rows'] * 10 - 10} steps and scatters by {test['spread']:.2%} of it (limits "
                             f"{TAIL_DRIFT_LIMIT:.1%} and {TAIL_SPREAD_LIMIT:.0%}). The thermostat hides this in the task's own "
                             "run, but the trajectory it averages over is badly integrated.", ev, "integration_stability",
                             f"Set the timestep to about {sensible:g} in the script's time units. Leave the damping times, "
                             "which are in time units, and the numbers of steps as they are.")
            return self.passed(f"The timestep {dt:g} moves a thermal atom {x:.2%} of the interatomic spacing per step; at "
                               f"constant energy it conserves energy (drift {test['drift']:+.3%}, scatter {test['spread']:.3%} "
                               "of the kinetic energy).", **ev)
        return self.passed(f"The timestep {dt:g} moves a thermal atom {x:.2%} of the interatomic spacing per step.", **ev)

    def _scale(self, m, targets) -> float | None:
        """x = sqrt(kB T / m) * dt / spacing, or None when it cannot be formed."""
        seg = m.script.production_segment()
        if seg is None:
            return None
        dt = seg.timestep if seg.timestep is not None else properties.DEFAULT_TIMESTEP.get(m.script.units)
        t_want, t_units = _q(targets, "temperature")
        b = m.production_block
        temp = t_want if (t_want and t_units == m.script.temperature_units.lower()) else None
        if temp is None and b is not None and b.column("Temp") is not None and b.rows:
            temp = float(np.mean(b.column("Temp")))
        ms, vol, n = masses(m.script), box_volume(m), m.log.natoms
        if not dt or not temp or temp <= 0 or not ms or not vol or not n:
            return None
        v = properties.thermal_velocity(m.script, temp, min(ms.values()))
        return None if v is None else v * dt / (vol / n) ** (1.0 / 3.0)

    def wants(self, m, targets):
        seg, x = m.script.production_segment(), self._scale(m, targets)
        if seg is None or x is None or m.script.control_flow:
            return set()
        return {"energy"} if TIMESTEP_SUSPECT <= x <= TIMESTEP_HIGH and (seg.thermostats or barostats(seg)) else set()

    def recheck_script(self, script, targets, finding):
        seg = script.production_segment()
        old = finding.evidence.get("timestep")
        if seg is None or old is None:
            return []
        new = seg.timestep if seg.timestep is not None else properties.DEFAULT_TIMESTEP.get(script.units)
        return ["the corrected in.lammps still uses the same timestep"] if new is not None and math.isclose(new, old, rel_tol=1e-9) else []


class ForceFieldCheck(Check):
    name, group = "force_field", "statement"

    def run(self, m, targets):
        style = next((c for c in reversed(m.script.find("pair_style")) if c.args), None)
        if style is None:
            return self.abstain("The script sets no pair style.")
        name = lammps_script.strip_suffix(style.args[0])
        modify = [a for c in m.script.find("pair_modify") for a in c.args]

        def flag(key):
            return modify[modify.index(key) + 1] in ("yes", "on", "true") if key in modify and modify.index(key) + 1 < len(modify) else False
        ev: dict = {"pair_style": style.text, "tail": flag("tail"), "shift": flag("shift")}
        problems, fixes = [], []
        compared = self._stated_potential(m, name, ev, problems, fixes)
        want, units = _q(targets, "cutoff")
        if want is not None and name.startswith("lj/cut") and len(style.args) >= 2:
            rc = lammps_script.number(style.args[1], m.script.variables)
            coeffs = [c for c in m.script.find("pair_coeff") if len(c.args) >= 4]
            sigma = lammps_script.number(coeffs[0].args[3], m.script.variables) if coeffs else None
            per_pair = [lammps_script.number(c.args[4], m.script.variables) for c in coeffs if len(c.args) >= 5]
            if per_pair and all(v is not None for v in per_pair):
                rc = max(per_pair) if len(set(per_pair)) == 1 else None
            have = None
            if rc is not None and ("sigma" in units or units in ("reduced", "lj", "")) and sigma:
                have = rc / sigma
            elif rc is not None and units in ("a", "angstrom", "angstroms", "å") and m.script.units != "lj":
                have = rc
            if have is not None:
                ev.update(cutoff=have, cutoff_asked=want)
                if abs(have - want) > REL * want:
                    problems.append(f"the pair cutoff is {have:g} {units or 'sigma'}; the statement asks for {want:g}")
                    fixes.append(f"set the cutoff to {want:g} {units or 'sigma'} in pair_style and in any pair_coeff that overrides it")
        from_words = {"tail_correction": statement_text.says_tail_correction(m.statement), "shifted": statement_text.says_shifted(m.statement)}
        for key, word in (("tail_correction", "tail"), ("shifted", "shift")):
            asked = (targets or {}).get(key)
            if not isinstance(asked, bool):
                asked = from_words[key]                  # the model's reading gave none: the statement's own words (vG1)
                if isinstance(asked, bool):
                    compared.append(word)
            if isinstance(asked, bool) and name.startswith("lj/cut"):
                if asked != ev[word]:
                    what = "long-range tail correction" if word == "tail" else "energy shift at the cutoff"
                    problems.append(f"the statement asks for {'a' if asked else 'no'} {what}, and the script has `pair_modify "
                                    f"{word} {'yes' if ev[word] else 'no'}`" + ("" if word in modify else " by default"))
                    fixes.append(f"add `pair_modify {word} {'yes' if asked else 'no'}`")
        if problems:
            return CheckResult(self.name, FAIL, "The interaction is not set as the statement asks: " + "; ".join(problems) + ".",
                               ev, fault_family="force_field", suggestion="In in.lammps, " + "; ".join(fixes) + ".", needs_rerun=True)
        if not compared and "cutoff" not in ev and not any(isinstance((targets or {}).get(k), bool) for k in ("tail_correction", "shifted")):
            return self.abstain("The statement gives no cutoff, tail correction or shift that the check can compare.", **ev)
        return self.passed("The interaction is set as the statement asks"
                           + (" (" + ", ".join(compared) + ")" if compared else " (cutoff, tail correction, shift)") + ".", **ev)

    def _stated_potential(self, m, name, ev, problems, fixes) -> list[str]:
        """What the statement's own words say about the potential, against the script: the kind of potential, the
        potential file, and the Lennard-Jones parameters. Returns what could be compared."""
        compared = []
        families = statement_text.potential_families(m.statement)
        if len(families) == 1:
            compared.append("kind of potential")
            ev["potential_named"] = families[0]
            if not name.startswith(statement_text.FAMILY_STYLES[families[0]]) and name not in ("hybrid", "hybrid/overlay"):
                label = {"lj": "Lennard-Jones", "eam": "embedded-atom (EAM)", "morse": "Morse", "sw": "Stillinger-Weber",
                         "tersoff": "Tersoff", "buck": "Buckingham"}[families[0]]
                problems.append(f"the statement asks for a {label} potential, and the script uses `pair_style {name}`")
                fixes.append(f"use a {label} pair style with the parameters the statement gives")
        files = statement_text.potential_files(m.statement)
        used = [a.split("/")[-1] for c in m.script.find("pair_coeff") for a in c.args[2:] if "." in a and lammps_script.number(a) is None]
        if files and used:
            compared.append("potential file")
            ev.update(potential_files_named=files, potential_files_used=used)
            wrong = [u for u in used if u not in files]
            if wrong:
                problems.append(f"the statement names the potential file {', '.join(files)}, and pair_coeff reads {', '.join(wrong)}")
                fixes.append(f"read the potential from {files[0]} in pair_coeff")
        named = statement_text.elements(m.statement)
        if not files and used and len(named) == 1 and name.startswith(("eam", "meam", "adp")):
            # no file named, but a substance: the potential file must be one for that element (its symbol in the
            # file's name, or among the element names an alloy file is read with)
            in_files = {sym for u in used for sym in statement_text.symbols_in_name(u)}
            in_files |= {a for c in m.script.find("pair_coeff") for a in c.args[3:] if a in statement_text.ATOMIC_MASS}
            if in_files:
                compared.append("element of the potential")
                ev.update(element_named=named[0], elements_of_the_potential=sorted(in_files))
                if named[0] not in in_files:
                    problems.append(f"the statement asks for {named[0]}, and pair_coeff reads a potential for {', '.join(sorted(in_files))} ({', '.join(used)})")
                    fixes.append(f"read a potential for {named[0]} in pair_coeff")
        coeffs = [c for c in m.script.find("pair_coeff") if len(c.args) >= 4]
        if name.startswith("lj/cut") and len(coeffs) == 1 and len(m.script.find("mass")) <= 1:
            eps = lammps_script.number(coeffs[0].args[2], m.script.variables)
            sig = lammps_script.number(coeffs[0].args[3], m.script.variables)
            want_eps = want_sig = None
            said_eps, said_sig = statement_text.lj_epsilon(m.statement), statement_text.lj_sigma(m.statement)
            if m.script.units == "lj":
                # in reduced units epsilon and sigma are the units: for one component they are 1 by definition
                if said_eps is None and said_sig is None and statement_text.says_reduced_units(m.statement):
                    want_eps, want_sig, unit_e, unit_s = 1.0, 1.0, "(reduced units)", "(reduced units)"
            else:
                if said_eps is not None and said_eps[1] in statement_text.ENERGY_IN_EV and m.script.units in statement_text.SCRIPT_ENERGY_IN_EV:
                    want_eps = said_eps[0] * statement_text.ENERGY_IN_EV[said_eps[1]] / statement_text.SCRIPT_ENERGY_IN_EV[m.script.units]
                    unit_e = "eV" if m.script.units == "metal" else "kcal/mol"
                if said_sig is not None and said_sig[1] in statement_text.LENGTH_IN_ANGSTROM and m.script.units in ("metal", "real"):
                    want_sig, unit_s = said_sig[0] * statement_text.LENGTH_IN_ANGSTROM[said_sig[1]], "Angstrom"
            for label, have, want_v, unit, said in (("epsilon", eps, want_eps, locals().get("unit_e"), said_eps),
                                                    ("sigma", sig, want_sig, locals().get("unit_s"), said_sig)):
                if have is None or want_v is None:
                    continue
                compared.append(label)
                ev[label], ev[label + "_asked"] = have, want_v
                if abs(have - want_v) > REL * abs(want_v):
                    given = f"{said[0]:g} {said[1]}, which is " if said is not None else ""
                    problems.append(f"pair_coeff sets {label} to {have:g}; the statement asks for {given}{want_v:.6g} {unit} in the "
                                    f"script's `{m.script.units}` units")
                    fixes.append(f"set {label} to {want_v:.6g} in pair_coeff")
        return compared


class ElementMapCheck(Check):
    name, group = "element_map", "statement"

    def run(self, m, targets):
        style = next((c for c in reversed(m.script.find("pair_style")) if c.args), None)
        if style is None or lammps_script.strip_suffix(style.args[0]) not in ("eam/alloy", "eam/fs"):
            return self.abstain("Not an eam/alloy or eam/fs potential.")
        coeff = next((c for c in m.script.find("pair_coeff") if len(c.args) >= 4 and c.args[0] == "*" and c.args[1] == "*"), None)
        ms = masses(m.script)
        if coeff is None or not ms:
            return self.abstain("The script sets no masses to compare with the element mapping.")
        elements = list(coeff.args[3:])
        wrong, ev = [], {"pair_coeff": coeff.text, "masses": ms}
        for i, el in enumerate(elements, 1):
            mass = ms.get(str(i))
            if mass is None or el not in ATOMIC_MASS:
                continue
            if abs(mass - ATOMIC_MASS[el]) > 0.02 * ATOMIC_MASS[el]:
                match = next((e for e, a in ATOMIC_MASS.items() if abs(mass - a) <= 0.02 * a), None)
                wrong.append(f"type {i} has mass {mass:g}" + (f" (that of {match})" if match else "") + f" but pair_coeff maps it to {el}")
        if wrong:
            return _fail(self, "The element order in pair_coeff does not match the atom types: " + "; ".join(wrong) + ".", ev,
                         "units_parameters", "List the elements in pair_coeff in the order of the atom types, so that each "
                         "type gets the element whose mass it has and the composition the statement asks for.")
        return self.passed("Each atom type's mass matches the element pair_coeff maps to it.", **ev)


class MassCheck(Check):
    name, group = "mass", "statement"

    def run(self, m, targets):
        style = next((c.args[0] for c in reversed(m.script.find("pair_style")) if c.args), "")
        if lammps_script.strip_suffix(style).startswith(("eam", "meam", "adp")):
            return self.abstain("The pair style takes each type's mass from the potential file.")
        ms = masses(m.script)
        if len(ms) != 1 or len(m.script.find("mass")) != 1 or m.script.production_segment() is None:
            return self.abstain("The script does not set exactly one mass.")
        have = next(iter(ms.values()))
        stated, els = statement_text.stated_mass(m.statement), statement_text.elements(m.statement)
        if m.script.units == "lj":
            if stated is not None or not statement_text.says_reduced_units(m.statement):
                return self.abstain("The statement does not put the mass in reduced units.")
            want, why = 1.0, "in reduced units the mass of the one species is the unit of mass"
        elif m.script.units in ("metal", "real"):
            if stated is not None:
                want, why = stated, "the statement gives the atomic mass"
            elif len(els) == 1 and els[0] in statement_text.ATOMIC_MASS:
                want, why = statement_text.ATOMIC_MASS[els[0]], f"the statement names {els[0]}, whose standard atomic mass that is"
            else:
                return self.abstain("The statement names no single substance and states no mass.")
        else:
            return self.abstain(f"No mass unit known for units style {m.script.units}.")
        ev = {"mass": have, "mass_asked": want, "units_style": m.script.units}
        if abs(have - want) <= REL * want:
            return self.passed(f"The mass is {have:g}, as the statement's substance has.", **ev)
        unit = "" if m.script.units == "lj" else " g/mol"
        return _fail(self, f"The script sets the atomic mass to {have:g}; it should be {want:g}{unit} ({why}). A wrong mass "
                     "changes every mass density and the time scale of the motion.", ev, "units_parameters",
                     f"Set `mass 1 {want:g}`. Change nothing else.")

    def recheck_script(self, script, targets, finding):
        want, ms = finding.evidence.get("mass_asked"), masses(script)
        if want is None or len(ms) != 1:
            return []
        have = next(iter(ms.values()))
        return [] if abs(have - want) <= REL * want else [f"the corrected in.lammps still sets the mass to {have:g}, not {want:g}"]


class StructureCheck(Check):
    name, group = "structure", "statement"

    def run(self, m, targets):
        names = statement_text.structures(m.statement)
        lattice = next((c for c in reversed(m.script.find("lattice")) if c.args), None)
        made = {c.name for c in m.script.commands}
        if len(names) != 1 or lattice is None or "create_atoms" not in made or "read_data" in made or "read_restart" in made:
            return self.abstain("The statement names no single crystal structure, or the script does not build one from a lattice.")
        if (targets or {}).get("phase") in ("liquid", "gas") or re.search(r"\b(?:liquid|fluid|melt|molten|amorphous|glass)\b", m.statement, re.I):
            return self.abstain("The sample is not asked to be a crystal: the lattice only places the atoms.")
        have = lattice.args[0]
        ev = {"structure_asked": names[0], "lattice": lattice.text}
        if have not in ("fcc", "bcc", "sc", "hcp", "diamond"):
            return self.abstain("The script builds its lattice in a form the check does not read (custom or two-dimensional).", **ev)
        if have == names[0]:
            return self.passed(f"The script builds the {names[0]} structure the statement names.", **ev)
        return _fail(self, f"The statement asks for a {names[0]} crystal, and the script builds `{lattice.text}`.", ev,
                     "initialization", f"Build the crystal with `lattice {names[0]} ...` at the lattice constant (or density) "
                     "the statement gives, and size the region so that it holds the stated number of atoms "
                     f"({properties.ATOMS_PER_CELL.get(names[0], '?')} atoms per conventional cell).")

    def recheck_script(self, script, targets, finding):
        lattice = next((c for c in reversed(script.find("lattice")) if c.args), None)
        want = finding.evidence.get("structure_asked")
        return ([f"the corrected in.lammps still builds `{lattice.text}`, not a {want} lattice"]
                if lattice is not None and want and lattice.args[0] in ("fcc", "bcc", "sc", "hcp", "diamond") and lattice.args[0] != want else [])


NOSE_HOOVER_MIN_STEPS = 5.0     # a Nose-Hoover relaxation time under this many timesteps cannot be integrated


def coupling_times(script: lammps_script.Script) -> list[dict]:
    """Every thermostat and barostat relaxation time in the script, with the timestep and the simulated time over
    which the fix is in force."""
    out, seen = [], {}
    for seg in script.segments:
        if seg.kind != "run" or seg.steps is None:
            continue
        dt = seg.timestep if seg.timestep is not None else properties.DEFAULT_TIMESTEP.get(script.units)
        for c in seg.fixes.values():
            if dt:
                rec = seen.setdefault(id(c), {"command": c, "time": 0.0, "dt": dt, "last_segment": seg.index})
                rec["time"] += seg.steps * dt
                rec["last_segment"] = seg.index
    for rec in seen.values():
        c = rec["command"]
        a = list(c.args)
        style = lammps_script.strip_suffix(a[2]) if len(a) >= 3 else ""
        head = style.split("/")[0]
        found = []
        if head in ("nvt", "npt") and "temp" in a and a.index("temp") + 3 < len(a):
            found.append(("temperature", a[a.index("temp") + 3], True))
        if head in ("npt", "nph") or style == "press/berendsen":
            for key in ("iso", "aniso", "tri", "x", "y", "z"):
                if key in a and a.index(key) + 3 < len(a):
                    found.append(("pressure", a[a.index(key) + 3], head in ("npt", "nph")))
                    break
        if style in ("langevin", "temp/berendsen", "temp/csvr", "temp/csld") and len(a) >= 6:
            found.append(("temperature", a[5], False))
        for what, token, nose_hoover in found:
            v = lammps_script.number(token, script.variables)
            if v is not None and v > 0:
                out.append({"fix": c.args[0], "command": c.text, "line": c.line, "what": what, "relaxation_time": v,
                            "timestep": rec["dt"], "time_in_force": rec["time"], "nose_hoover": nose_hoover,
                            "last_segment": rec["last_segment"]})
    # the stage that sets the state the result is measured in: for each kind of coupling, the last run that has one;
    # and only when every run's length is a number, since the time a fix acts for is otherwise not known
    all_known = all(seg.steps is not None for seg in script.segments if seg.kind == "run")
    for what in ("temperature", "pressure"):
        last = max((r["last_segment"] for r in out if r["what"] == what), default=None)
        for r in out:
            if r["what"] == what:
                r["sets_the_state"] = all_known and r["last_segment"] == last
    return out


class CouplingTimesCheck(Check):
    name, group = "coupling_times", "statement"

    def _problems(self, script) -> list[dict]:
        bad = []
        for r in coupling_times(script):
            steps = r["relaxation_time"] / r["timestep"]
            if r["nose_hoover"] and steps < NOSE_HOOVER_MIN_STEPS:
                bad.append({**r, "problem": "short", "in_timesteps": steps})
            elif r["sets_the_state"] and r["relaxation_time"] > r["time_in_force"] > 0.0:
                # only where it matters: a coupling of an early stage that a later stage of the same kind
                # supersedes may be as slow as it likes
                bad.append({**r, "problem": "long", "in_timesteps": steps})
        return bad

    def run(self, m, targets):
        if m.script.control_flow or m.script.production_segment() is None:
            return self.abstain("The script's stages cannot be followed, or it runs no dynamics.")
        all_times = coupling_times(m.script)
        if not all_times:
            return self.abstain("No thermostat or barostat with a relaxation time.")
        if TimestepCheck().run(m, targets).verdict == FAIL:
            # the scale these times are judged on is itself wrong: one finding, about the timestep
            return self.abstain("The relaxation times are judged against the timestep, which the timestep check finds wrong; "
                                "they are not judged until it is right.")
        bad = self._problems(m.script)
        ev = {"relaxation_times": [{k: v for k, v in r.items() if k != "command"} for r in all_times]}
        if not bad:
            return self.passed("Every thermostat and barostat relaxation time is long against the timestep and short "
                               "against the time the fix acts for.", **ev)
        parts, fixes = [], []
        unit = {"lj": "tau", "metal": "ps", "real": "fs"}.get(m.script.units, "time units")
        for r in bad:
            usual = (100.0 if r["what"] == "temperature" else 1000.0) * r["timestep"]
            if r["problem"] == "short":
                parts.append(f"`{r['command']}` (line {r['line']}) gives the {r['what']} coupling a relaxation time of "
                             f"{r['relaxation_time']:g} {unit}, which is {r['in_timesteps']:.2g} timesteps: too short to integrate")
            else:
                parts.append(f"`{r['command']}` (line {r['line']}) gives the {r['what']} coupling a relaxation time of "
                             f"{r['relaxation_time']:g} {unit}, longer than the {r['time_in_force']:g} {unit} the fix is in force "
                             f"for, so it never brings the system to its target")
            fixes.append(f"in fix {r['fix']} set the {r['what']} relaxation time to about {usual:g} {unit} "
                         f"({'100' if r['what'] == 'temperature' else '1000'} timesteps)")
        return _fail(self, "A relaxation time is not on the scale of the simulation (relaxation times are in the time "
                     f"units of the `{m.script.units}` style, {unit}, not in steps): " + "; ".join(parts) + ".",
                     {**ev, "out_of_scale": [{k: v for k, v in r.items() if k != "command"} for r in bad]}, "units_parameters",
                     "In in.lammps, " + "; ".join(fixes) + ". Change nothing else.")

    def recheck_script(self, script, targets, finding):
        return [f"in the corrected in.lammps, `{r['command']}` still has a {r['what']} relaxation time of {r['relaxation_time']:g} "
                f"({'too short' if r['problem'] == 'short' else 'longer than the time the fix acts for'})"
                for r in ([] if script.control_flow else self._problems(script))]


def script_run_lengths(script: lammps_script.Script) -> dict | None:
    """{"production": steps of the last run, "equilibration": steps of all dynamics before it}; None when a run
    length is not a number or the script's order cannot be followed."""
    seg = script.production_segment()
    if seg is None or script.control_flow or seg.steps is None:
        return None
    before = [s.steps for s in script.segments[: seg.index] if s.kind == "run"]
    if any(b is None for b in before):
        return None
    return {"production": seg.steps, "equilibration": sum(before)}


def stated_run_problems(statement: str, script: lammps_script.Script) -> list[str]:
    """Stage lengths of a script that are not the ones the statement states."""
    said, have = statement_text.run_lengths(statement), script_run_lengths(script)
    if not said or have is None:
        return []
    out = []
    if "production" in said and abs(have["production"] - said["production"]) > REL * said["production"]:
        out.append(f"the statement fixes the production run at {said['production']} steps; the script's production run "
                   f"(its last `run`) is {have['production']} steps")
    if "equilibration" in said and have["equilibration"] < (1.0 - REL) * said["equilibration"]:
        out.append(f"the statement asks for {said['equilibration']} steps of equilibration; the script runs only "
                   f"{have['equilibration']} steps before the production run")
    return out


class RunLengthCheck(Check):
    name, group = "run_length", "statement"

    def run(self, m, targets):
        said, have = statement_text.run_lengths(m.statement), script_run_lengths(m.script)
        if not said or have is None:
            return self.abstain("The statement gives no number of steps for a stage, or the script's stages cannot be followed.")
        ev = {"asked": said, "script": have}
        problems = stated_run_problems(m.statement, m.script)
        if not problems:
            return self.passed("The stages have the numbers of steps the statement gives.", **ev)
        short_production = "production" in said and have["production"] < said["production"]
        return _fail(self, "The lengths of the runs are not the ones the statement gives: " + "; ".join(problems) + ".", ev,
                     "sampling_uncertainty" if short_production or "equilibration" not in said else "equilibration",
                     "Set the `run` commands to the numbers of steps the statement gives"
                     + (f" (production: `run {said['production']}`" if "production" in said else " (")
                     + (f"{', ' if 'production' in said else ''}equilibration: {said['equilibration']} steps before it" if "equilibration" in said else "")
                     + "). Keep every output interval, so that analyze.py reads the same format.")

    def recheck_script(self, script, targets, finding):
        return []            # stated_run_problems is applied to every corrected script by D1 itself


def statement_fixed_problems(statement: str, targets: dict, proposed: lammps_script.Script) -> list[str]:
    """What a corrected script changes away from what the statement fixes outright: the lengths of the stages and
    the timestep, where the statement states them. A correction must leave these as the statement has them,
    whatever the finding it answers (a longer run is no cure when the statement fixes the run)."""
    out = ["the corrected in.lammps does not keep what the statement fixes: " + p for p in stated_run_problems(statement, proposed)]
    said = statement_text.timestep(statement)
    seg = proposed.production_segment()
    if said is not None and seg is not None:
        dt = seg.timestep if seg.timestep is not None else properties.DEFAULT_TIMESTEP.get(proposed.units)
        target = None
        if proposed.units == "lj" and said[1] == "tau":
            target = said[0]
        elif proposed.units in SCRIPT_TIME_IN_PS and said[1] in statement_text.TIME_IN_PS:
            target = said[0] * statement_text.TIME_IN_PS[said[1]] / SCRIPT_TIME_IN_PS[proposed.units]
        if target is not None and dt is not None and abs(dt - target) > REL * target:
            out.append(f"the corrected in.lammps does not keep what the statement fixes: the statement gives a timestep of "
                       f"{said[0]:g} {said[1]} ({target:g} in the script's units), and the script uses {dt:g}")
    return out


# -- what a correction may touch, and whether an integrator line is well formed -------------------------------------------
# Commands that define the system, the interaction and the integration step. A correction may change one of them
# only when a failing check is about it; a thermostat finding is no reason to resize the box. The same holds for
# the commands that produce the output (output_chain below): a thermostat finding is no reason to redefine the
# variable that is averaged.
PROTECTED = ("units", "atom_style", "boundary", "lattice", "region", "create_box", "create_atoms", "replicate", "mass",
             "pair_style", "pair_coeff", "pair_modify", "timestep", "neighbor", "neigh_modify")
# vG1: the checks that find a number on the wrong scale (a timestep, a mass, an energy, a density, a relaxation time)
# also own `units`: a script written in one units style and declared in another is corrected at that one line.
OWNS = {
    "system_size": ("lattice", "region", "create_box", "create_atoms", "replicate"),
    "state_density": ("lattice", "region", "create_box", "create_atoms", "replicate", "units"),
    "force_field": ("pair_style", "pair_coeff", "pair_modify", "units"),
    "element_map": ("pair_coeff", "mass"),
    "mass": ("mass", "units"),
    "structure": ("lattice", "region", "create_box", "create_atoms", "replicate"),
    "coupling_times": ("units",),
    "timestep": ("timestep", "units"),
    "neighbor_list": ("neighbor", "neigh_modify"),
    "energy_conservation": ("timestep", "neighbor", "neigh_modify"),
    "atom_count": ("timestep", "neighbor", "neigh_modify", "lattice", "region", "create_atoms", "boundary"),
    "log_warnings": ("neighbor", "neigh_modify", "boundary"),
}


# Checks whose findings are about what the run writes or how it is read. Only they are a reason to change the
# commands that produce the output.
OUTPUT_OWNERS = ("extraction", "analysis_runs", "equilibration", "sampling", "data_use")


def output_chain(script: lammps_script.Script) -> list[str]:
    """The commands that produce what analyze.py reads, as written: every `fix ave/time` and `fix print`, the
    variables and computes they name, and thermo_style, thermo_modify and dump."""
    import re
    writers = [c for c in script.find("fix") if len(c.raw_args) >= 3
               and lammps_script.strip_suffix(c.raw_args[2]) in ("ave/time", "print", "ave/chunk", "ave/histo", "ave/correlate")]
    named = {(m.group(1), m.group(2)) for c in writers for a in c.raw_args for m in re.finditer(r"\b([vcf])_(\w+)", a)}
    out = [" ".join(c.raw_args) for c in writers]
    for kind, name in sorted(named):
        cmd = {"v": "variable", "c": "compute"}.get(kind)
        out += [f"{cmd} " + " ".join(c.raw_args) for c in (script.find(cmd) if cmd else []) if c.raw_args and c.raw_args[0] == name]
    out += [f"{c.name} " + " ".join(c.raw_args) for n in ("thermo_style", "thermo_modify", "dump") for c in script.find(n)]
    return sorted(out)


def scope_problems(current: lammps_script.Script, proposed: lammps_script.Script, failing_checks: list[str]) -> list[str]:
    """Protected commands that a proposed script changes although no failing check concerns them."""
    allowed = {name for c in failing_checks for name in OWNS.get(c, ())}
    out = []
    if not any(c in OUTPUT_OWNERS for c in failing_checks):
        before, after = output_chain(current), output_chain(proposed)
        if before != after:
            changed = [x for x in before if x not in after]
            out.append("the correction changes the commands that write the output (" + "; ".join(f"`{x}`" for x in changed[:3])
                       + "), which no finding concerns; leave the output commands, and the variables and computes they use, "
                         "exactly as they were")
    for name in PROTECTED:
        if name in allowed:
            continue
        before = [c.raw_args for c in current.find(name)]
        after = [c.raw_args for c in proposed.find(name)]
        if before != after:
            was = "; ".join(f"`{name} {' '.join(a)}`" for a in before) or "(absent)"
            out.append(f"the correction changes the `{name}` command, which no finding concerns; put it back exactly as it "
                       f"was: {was}")
    return out


def integrator_syntax_problems(script: lammps_script.Script) -> list[str]:
    """Fix and compute lines that LAMMPS would reject, as far as their form shows it: every fix and compute is
    `ID group-ID style ...` with a group that exists; for fix nvt / npt / nph, `temp` needs three numbers, and a
    pressure keyword (iso, aniso, tri, x, y or z) needs three numbers after it."""
    out = []
    groups = {"all"} | {c.args[0] for c in script.find("group") if c.args}
    for c in script.find("fix") + script.find("compute"):
        # the form every fix and compute has: ID, group, style
        if len(c.args) < 3:
            out.append(f"`{c.text}` is not valid LAMMPS: the form is `{c.name} ID group-ID style ...` (for example "
                       f"`{c.name} 2 all {'nve' if c.name == 'fix' else 'msd'}`)")
        elif c.args[1] not in groups and not c.args[1].startswith(("$", "v_")):
            out.append(f"`{c.text}` is not valid LAMMPS: `{c.args[1]}` stands where the group belongs and is not a group; "
                       f"the form is `{c.name} ID group-ID style ...`")
    for c in script.find("fix"):
        a = list(c.args)
        if len(a) < 3:
            continue
        head = lammps_script.strip_suffix(a[2]).split("/")[0]
        if head not in ("nvt", "npt", "nph"):
            continue

        def three_after(key):
            if key not in a:
                return False
            i = a.index(key)
            return len(a) > i + 3 and all(lammps_script.number(x, script.variables) is not None or x.startswith(("v_", "$"))
                                          for x in a[i + 1:i + 4])
        if head in ("nvt", "npt") and not three_after("temp"):
            out.append(f"`{c.text}` is not valid LAMMPS: fix {head} needs `temp Tstart Tstop Tdamp`")
        if head in ("npt", "nph") and not any(three_after(k) for k in ("iso", "aniso", "tri", "x", "y", "z")):
            out.append(f"`{c.text}` is not valid LAMMPS: fix {head} needs a pressure keyword with three numbers, for "
                       f"example `iso Pstart Pstop Pdamp` (there is no `press` keyword)")
        if head == "nvt" and any(k in a for k in ("iso", "aniso", "tri")):
            out.append(f"`{c.text}` is not valid LAMMPS: fix nvt takes no pressure keyword")
    return out
