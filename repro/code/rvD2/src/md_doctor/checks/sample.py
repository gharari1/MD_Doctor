"""Checks of what the sample really is and how it really moves, where the thermodynamic columns of the log cannot
tell.

phase
    The statement asks for a liquid, and the script builds a crystal. A perfect periodic crystal has no surface
    to melt from and can stay solid well above its melting point, with temperature, pressure and energy all
    steady and on target. What tells a liquid from a solid is that its atoms travel: over the production run the
    mean squared displacement of a liquid's atoms grows past the squared interatomic spacing d^2, d = (V/N)^(1/3),
    while a solid's stays at the size of its thermal vibration, a few percent of d^2 (the Lindemann picture: a
    crystal melts when the vibration amplitude reaches about a tenth of the spacing).
    Fails below 0.25 d^2; passes above d^2; says nothing in between (a short run of a slow liquid).
    The displacement is taken from the run's own output when it has one, otherwise from the diagnostic run.
    vG1: a displacement is evidence of a solid only when the run was long enough for a liquid to have moved. At
    thermal speed v = sqrt(kB T / m) an atom covers the spacing d in the time d / v; a liquid's diffusion
    coefficient is a few hundredths to a tenth of d * v, so its mean squared displacement passes d^2 within a few
    of these times. A production run shorter than 10 d / v says nothing about the phase, and the check abstains
    (a run cut short is a sampling fault, and "melt the crystal" is the wrong correction for it).
    The finding measures that the sample does not flow; it names no setting. When another finding names a cause
    (a thermostat that never acts, a wrong potential), the crystal may simply be its effect, so the finding is
    presented as such and does not by itself require a melting stage in the correction.
thermostat_dynamics
    A diffusion coefficient is measured while a Langevin thermostat acts. A Langevin thermostat adds a friction
    force -m v / t_damp to every atom, on top of the friction the fluid's own collisions provide. By the Einstein
    relation D = kB T / (m * total friction rate), so the total rate is kB T / (m D) and the thermostat's share
    of it is (m D / kB T) / t_damp, with D the measured value. Fails when the share exceeds 5 %. The share understates
    the damage, because the fluid's own velocity memory is not a single exponential: measured on Lennard-Jones
    liquids of 500 atoms, the coefficient falls by 2.5 times the share at density 0.7 and by four to five times the
    share at density 0.84 (the table is in the README). Above a share of 5 % the coefficient is low by about 12 %
    or more at both state points; a Langevin thermostat always lowers it, so this is a bias and not a draw.
    Thermostats that rescale all velocities together (Nose-Hoover, Berendsen, velocity rescaling) add no per-atom
    friction and are not judged here. When the statement itself asks for a Langevin thermostat while the motion
    is measured (read clause by clause, statement.names_for_measurement), the thermostat is a condition of the
    task and the check passes.
"""
from __future__ import annotations

import math
import re

import numpy as np

from .. import lammps_script, properties
from .base import Check, CheckResult, FAIL
from .statement import box_volume, masses, names_for_measurement

SOLID_BELOW, LIQUID_ABOVE = 0.25, 1.0       # mean squared displacement in units of the squared spacing
MIN_CROSSING_TIMES = 10.0                   # production time, in units of d / v_thermal, below which a small
                                            # displacement is no evidence of a solid
FRICTION_SHARE = 0.05
_LANGEVIN = re.compile(r"\bLangevin\b", re.I)


def crystal_start(script: lammps_script.Script) -> bool:
    names = {c.name for c in script.commands}
    lattice = next((c for c in script.find("lattice") if c.args), None)
    return ("create_atoms" in names and lattice is not None and lattice.args[0] in properties.ATOMS_PER_CELL
            and "read_data" not in names and "read_restart" not in names)


class PhaseCheck(Check):
    name, group = "phase", "equilibration"

    def _own(self, m) -> dict | None:
        """Mean squared displacement from the run's own output, when the script records one over the production run."""
        found = properties.msd_series(m.script, m.log, m.tables, m.fixes)
        if found is None or len(found[1]) < 4:
            return None
        msd = np.asarray(found[1], dtype=float)
        return {"msd_end": float(msd[-1]), "msd_half": float(msd[len(msd) // 2]), "source": found[2]}

    def _applies(self, m, targets) -> bool:
        return ((targets or {}).get("phase") == "liquid" and m.script.production_segment() is not None
                and not m.script.control_flow)

    def wants(self, m, targets):
        if not self._applies(m, targets) or self._own(m) is not None or not crystal_start(m.script):
            return set()
        return set() if "mobility" in m.carried else {"mobility"}

    def run(self, m, targets):
        if not self._applies(m, targets):
            return self.abstain("The statement does not say the sample is a liquid.")
        vol, n = box_volume(m), m.log.natoms
        if not vol or not n:
            return self.abstain("The log shows neither the box nor the number of atoms.")
        got = self._own(m)
        if got is None and crystal_start(m.script) and "mobility" in m.carried:
            got = {**m.carried["mobility"], "source": "the diagnostic run made before the correction (the sample was a liquid "
                                                      "then, and the correction was for another finding)"}
        if got is None and crystal_start(m.script):
            d = m.diagnose({"mobility"}).get("mobility")
            if d is None:
                return CheckResult(self.name, "abstain", "The statement asks for a liquid and the script starts from a crystal, "
                                   "but the run records no displacement of the atoms and no LAMMPS run was available to "
                                   "measure it.", {"no_diagnostic": True})
            got = {**d, "source": "a diagnostic run of the same script with `compute msd` added"}
        if got is None:
            return self.abstain("The sample is not started as a crystal and the run records no displacement of the atoms.")
        d2 = (vol / n) ** (2.0 / 3.0)
        ratio = got["msd_end"] / d2
        ev = {"mean_squared_displacement": got["msd_end"], "at_half_run": got["msd_half"], "spacing_squared": d2,
              "in_units_of_spacing_squared": ratio, "source": got["source"]}
        crossings = self._crossing_times(m, targets, math.sqrt(d2))
        if crossings is not None:
            ev["production_time_in_crossing_times"] = crossings
        if ratio < SOLID_BELOW and crossings is not None and crossings < MIN_CROSSING_TIMES:
            return CheckResult(self.name, "abstain", f"The atoms moved {ratio:.1%} of a squared spacing, but the production run "
                               f"lasts only {crossings:.1f} times the time a thermal atom needs to cover one spacing: too short "
                               f"for a liquid to have travelled, so the displacement does not tell a liquid from a solid.", ev)
        if ratio < SOLID_BELOW:
            return CheckResult(
                self.name, FAIL,
                f"The statement asks for a liquid, but the atoms do not travel: over the production run their mean squared "
                f"displacement is {got['msd_end']:.3g} ({got['msd_half']:.3g} at half the run), which is {ratio:.1%} of the "
                f"squared interatomic spacing ({d2:.3g}). A liquid's atoms move many spacings; these vibrate in place. The "
                f"sample is still the crystal it was built as, superheated: a perfect periodic crystal has no surface to "
                f"melt from.", ev, fault_family="equilibration", needs_rerun=True, symptom=True,
                suggestion="Melt the crystal before equilibrating at the stated conditions: first run at fixed volume with "
                           "a thermostat at about twice the target temperature (`fix ID all nvt temp 2T 2T Tdamp`), then "
                           "bring the temperature down to the target with a thermostat ramp (`temp 2T T Tdamp`), each for "
                           "a few thousand steps, removing each fix with `unfix` before the next; then continue with the "
                           "script's own equilibration and production, unchanged.")
        if ratio >= LIQUID_ABOVE:
            return self.passed(f"The atoms travel as in a liquid: mean squared displacement {got['msd_end']:.3g}, "
                               f"{ratio:.1f} times the squared interatomic spacing.", **ev)
        return CheckResult(self.name, "abstain", f"The atoms moved {ratio:.2f} of a squared spacing over the production run: "
                           "too little to call the sample a liquid, too much to call it a solid.", ev)

    def _crossing_times(self, m, targets, spacing: float) -> float | None:
        """The production run's simulated time in units of spacing / thermal speed; None when it cannot be formed."""
        seg, b, ms = m.script.production_segment(), m.production_block, masses(m.script)
        if seg is None or seg.steps is None or not ms or spacing <= 0.0:
            return None
        dt = seg.timestep if seg.timestep is not None else properties.DEFAULT_TIMESTEP.get(m.script.units)
        temp = float(np.mean(b.column("Temp"))) if b is not None and b.column("Temp") is not None and b.rows else None
        v = properties.thermal_velocity(m.script, temp, min(ms.values())) if temp and temp > 0 else None
        if not dt or v is None or v <= 0.0:
            return None
        return seg.steps * dt * v / spacing

    def recheck_script(self, script, targets, finding):
        t = ((targets or {}).get("temperature") or {}).get("value")
        seg = script.production_segment()
        if not t or seg is None or script.control_flow:
            return []
        hot = [v for s in script.segments[: seg.index] for th in s.thermostats for v in (th.t_start, th.t_stop) if v is not None]
        if not hot or max(hot) < 1.3 * t:
            return [f"the corrected in.lammps has no stage before the production run that is clearly hotter than the target "
                    f"({t:g}); without one the crystal will not melt"]
        return []


class ThermostatDynamicsCheck(Check):
    name, group = "thermostat_dynamics", "statement"

    def _langevin(self, script):
        seg = script.production_segment()
        out = []
        for c in (seg.fixes.values() if seg else []):
            if len(c.args) >= 6 and lammps_script.strip_suffix(c.args[2]) == "langevin":
                damp = lammps_script.number(c.args[5], script.variables)
                if damp and damp > 0:
                    out.append((c, damp))
        return out

    def run(self, m, targets):
        if m.kind != "diffusion":
            return self.abstain("The quantity is not a transport coefficient.")
        fixes = self._langevin(m.script)
        if not fixes or m.script.control_flow:
            return self.passed("No thermostat adds friction to the atoms while their motion is measured.")
        if names_for_measurement(m.statement, _LANGEVIN):
            return self.passed("A Langevin thermostat acts while the motion is measured, and the statement asks for one: "
                               "its friction is a stated condition of the task.", asked_for_in_statement=True)
        est = properties.diffusion(m.script, m.log, m.tables, m.fixes)
        b, ms = m.production_block, masses(m.script)
        temp = float(np.mean(b.column("Temp"))) if b is not None and b.column("Temp") is not None and b.rows else None
        if est is None or est.value <= 0 or not temp or not ms or m.script.units not in properties.KB:
            return self.abstain("A Langevin thermostat acts during the measurement, but the diffusion coefficient, the "
                                "temperature or the mass cannot be read to judge its effect.")
        fix, damp = min(fixes, key=lambda x: x[1])
        own_time = est.value / (properties.KB[m.script.units] * temp / (min(ms.values()) * properties.MVV2E[m.script.units]))
        share = own_time / damp
        ev = {"fix": fix.text, "damping_time": damp, "diffusion_measured": est.value, "temperature": temp,
              "m_D_over_kT": own_time, "thermostat_share_of_friction": share}
        if share > FRICTION_SHARE:
            return CheckResult(
                self.name, FAIL,
                f"`{fix.text}` (line {fix.line}) acts during the run in which diffusion is measured. Its friction time, "
                f"{damp:g}, is short against m D / kB T = {own_time:.3g} for the measured coefficient: the thermostat "
                f"supplies about {min(share, 1.0):.0%} of the total friction on each atom, so the reported coefficient is set "
                f"by the thermostat and not by the fluid.", ev, fault_family="ensemble_thermostat", needs_rerun=True,
                suggestion="Measure the motion without a friction thermostat. Hold the temperature with a Nose-Hoover "
                           "thermostat instead (`fix ID all nvt temp T T Tdamp`, Tdamp about 100 timesteps in time units, "
                           "in place of the `fix nve` and `fix langevin` pair), at the same temperature, for the whole "
                           "script. Change nothing else.")
        return self.passed(f"The Langevin thermostat's friction time ({damp:g}) is long against m D / kB T ({own_time:.3g}): "
                           f"it supplies {share:.1%} of the friction.", **ev)

    def recheck_script(self, script, targets, finding):
        old, share = finding.evidence.get("damping_time"), finding.evidence.get("thermostat_share_of_friction")
        if not old or not share:
            return []
        need = old * share / (FRICTION_SHARE / 2.0)
        return [f"in the corrected in.lammps, `{c.text}` still acts during the measurement with a friction time of {d:g}; "
                f"it would have to be at least {need:.3g} to stop limiting the motion"
                for c, d in self._langevin(script) if d < need]
