"""Checks of the log: what LAMMPS itself reported about the run.

log_warnings        a WARNING that means the dynamics or the measurement are not what the script intends (a short
                    list of such messages, below). Other warnings are recorded as evidence and do not fail the run.
neighbor_list       "Dangerous builds" above zero in any run: atoms moved more than half the skin between
                    rebuilds, so pairs were missed. With rebuild checking off (neigh_modify check no) LAMMPS cannot
                    tell; then the rebuild interval is tested directly: 3 * sqrt(kB T / m) * dt * interval must
                    stay below half the skin (an atom at three thermal standard deviations must not cross it).
energy_conservation a production run with no thermostat and no barostat must conserve total energy. Two numbers,
                    both per atom and relative to the mean kinetic energy per atom: the drift over the run (linear
                    fit) and the spread around that fit. Limits: 2 % and 5 %. A correct velocity-Verlet run keeps
                    both far below; a timestep near the stability limit does not.
atom_count          the number of atoms must be the same in every run of the log.
motion              the temperature must not be exactly zero and the potential energy must not be exactly constant
                    through a dynamics run: that is a system in which nothing moves. And after a start at rest
                    (temperature exactly zero at the first step) the potential energy per atom must have risen by
                    at least half of (3/2) kB T: equipartition puts (3/2) kB T there in a harmonic solid and more
                    in a liquid. A thermostat that rescales velocities cannot start atoms that have none; the
                    temperature it reports later is a few collective motions, not heat.
"""
from __future__ import annotations

import re

import numpy as np

from .. import lammps_script, properties
from .base import Check, CheckResult, FAIL
from .statement import DEFAULT_SKIN, barostats, masses

# message fragment -> (fault family, what it means)
SERIOUS_WARNINGS = {
    "time integrated more than once": ("ensemble_thermostat", "two integrating fixes act on the same atoms, so they are moved twice per step",
                                       "Leave exactly one time-integrating fix (nve, nvt, npt, nph) on each group of atoms: remove the "
                                       "duplicate, and keep the remaining fix's settings exactly as they are."),
    "No fixes with time integration": ("ensemble_thermostat", "no fix integrates the equations of motion, so the atoms do not move",
                                       "Add the time-integrating fix the task's ensemble needs, on all atoms, before the first run."),
    "Lost atoms": ("integration_stability", "atoms left the simulation",
                   "Find why atoms are lost (timestep, overlapping starting positions, boundaries) and correct that; do not ignore them."),
    "not for group all": ("ensemble_thermostat", "a temperature is computed for a different group of atoms than it is applied to",
                          "Compute the temperature for the same group of atoms that the thermostat or the output uses."),
    "rdf cutoff": ("force_field", "the g(r) cutoff reaches beyond the range in which neighbours are found",
                   "Keep the g(r) cutoff within the pair cutoff plus the neighbour skin, or extend the communication cutoff to match."),
}
DRIFT_LIMIT, SPREAD_LIMIT = 0.02, 0.05
REST_START_FRACTION = 0.5       # after a start at rest the potential energy must have risen by at least this much
                                # of (3/2) kB T per atom
NEIGHBOR_SIGMAS = 3.0


class LogWarningsCheck(Check):
    name, group = "log_warnings", "log"

    def run(self, m, targets):
        warnings = list(dict.fromkeys(m.log.warnings))
        serious = [(w, fam, why, fix) for w in warnings for frag, (fam, why, fix) in SERIOUS_WARNINGS.items() if frag.lower() in w.lower()]
        ev = {"warnings": warnings[:20]}
        if not serious:
            return self.passed("No warning that bears on the result" + (f" ({len(warnings)} other warning(s) recorded)" if warnings else "") + ".", **ev)
        family = serious[0][1]
        return CheckResult(self.name, FAIL, "LAMMPS warned: " + "; ".join(f"\"{x[0]}\" ({x[2]})" for x in serious) + ".", ev,
                           fault_family=family, needs_rerun=True,
                           suggestion=" ".join(dict.fromkeys(x[3] for x in serious)) + " Change nothing else.")


class NeighborListCheck(Check):
    name, group = "neighbor_list", "log"

    def run(self, m, targets):
        dangerous = [int(x) for x in re.findall(r"^Dangerous builds\s*=\s*(\d+)", m.log_text, re.M)]
        unchecked = bool(re.search(r"^Dangerous builds not checked", m.log_text, re.M))
        ev: dict = {"dangerous_builds": dangerous, "not_checked": unchecked}
        fix = "Use `neigh_modify every 1 delay 0 check yes` (rebuild whenever an atom has moved half the skin)."
        if any(d > 0 for d in dangerous):
            return CheckResult(self.name, FAIL, f"The log reports dangerous neighbor-list builds ({max(dangerous)} in one run): "
                               "atoms moved more than half the skin between rebuilds, so interacting pairs were missed.", ev,
                               fault_family="integration_stability", suggestion=fix, needs_rerun=True)
        if not unchecked:
            return self.passed("No dangerous neighbor-list builds.", **ev) if dangerous else self.abstain("The log has no neighbor-list statistics.", **ev)
        seg = m.script.production_segment()
        every, delay = 1, 0
        for c in m.script.find("neigh_modify"):
            a = list(c.args)
            for key in ("every", "delay"):
                if key in a and a.index(key) + 1 < len(a):
                    v = lammps_script.number(a[a.index(key) + 1], m.script.variables)
                    if v is not None:
                        every, delay = (int(v), delay) if key == "every" else (every, int(v))
        skin = next((lammps_script.number(c.args[0], m.script.variables) for c in reversed(m.script.find("neighbor")) if c.args), None)
        skin = skin if skin is not None else DEFAULT_SKIN.get(m.script.units)
        b, ms = m.production_block, masses(m.script)
        temp = float(np.mean(b.column("Temp"))) if b is not None and b.column("Temp") is not None and b.rows else None
        dt = (seg.timestep if seg is not None and seg.timestep is not None else properties.DEFAULT_TIMESTEP.get(m.script.units))
        v = properties.thermal_velocity(m.script, temp, min(ms.values())) if temp and ms else None
        if None in (skin, dt, v):
            return self.abstain("Rebuild checking is off and the thermal displacement cannot be estimated.", **ev)
        interval = max(every, delay, 1)
        moved = NEIGHBOR_SIGMAS * v * dt * interval
        ev.update(interval=interval, skin=skin, displacement_between_rebuilds=moved)
        if moved > skin / 2.0:
            return CheckResult(self.name, FAIL, f"The neighbor list is rebuilt only every {interval} steps with checking off; "
                               f"in that time a fast atom moves {moved:.3g}, more than half the skin ({skin / 2:.3g}), so "
                               "interacting pairs are missed.", ev, fault_family="integration_stability", suggestion=fix, needs_rerun=True)
        return self.passed(f"Rebuilds every {interval} steps keep fast atoms within half the skin.", **ev)

    def recheck_script(self, script, targets, finding):
        a = [x for c in script.find("neigh_modify") for x in c.args]
        if "check" in a and a.index("check") + 1 < len(a) and a[a.index("check") + 1] == "no" and finding.evidence.get("not_checked"):
            return ["the corrected in.lammps still has `neigh_modify ... check no`"]
        return []


class EnergyConservationCheck(Check):
    name, group = "energy_conservation", "log"

    def run(self, m, targets):
        seg, b = m.script.production_segment(), m.production_block
        if seg is None or b is None or b.kind != "run" or m.script.control_flow:
            return self.abstain("No production run to examine.")
        if seg.thermostats or barostats(seg):
            return self.abstain("The production run is thermostatted or barostatted; its total energy is not conserved by design.")
        extra = [c.text for c in seg.fixes.values() if len(c.args) >= 3 and lammps_script.strip_suffix(c.args[2]) not in
                 ("nve", "ave/time", "print", "momentum", "recenter", "ave/chunk", "ave/correlate", "ave/histo", "balance")]
        if extra:
            return self.abstain("Other fixes act during the production run; they may add or remove energy.", fixes=extra)
        etot, temp = b.column("TotEng"), b.column("Temp")
        natoms = b.natoms or m.log.natoms
        if etot is None or temp is None or b.rows < 10 or not natoms or m.script.units not in properties.KB:
            return self.abstain("The log lacks TotEng and Temp for the production run (or has fewer than 10 rows).")
        e = etot if properties._normalised(m.script) else etot / natoms
        ke = 1.5 * properties.KB[m.script.units] * float(np.mean(temp))
        if ke <= 0:
            return self.abstain("The temperature is zero.")
        steps = b.column("Step")
        slope, intercept = np.polyfit(steps, e, 1)
        drift = float(slope * (steps[-1] - steps[0])) / ke
        spread = float(np.std(e - (slope * steps + intercept))) / ke
        ev = {"drift_over_run_in_kinetic_energy": drift, "spread_in_kinetic_energy": spread, "kinetic_energy_per_atom": ke, "rows": b.rows}
        if abs(drift) > DRIFT_LIMIT or spread > SPREAD_LIMIT:
            return CheckResult(self.name, FAIL, f"The constant-energy production run does not conserve energy: the total energy "
                               f"drifts by {drift:+.1%} of the mean kinetic energy over the run and scatters by {spread:.1%} "
                               f"of it around that trend (limits {DRIFT_LIMIT:.0%} and {SPREAD_LIMIT:.0%}).", ev,
                               fault_family="integration_stability", needs_rerun=True,
                               suggestion="Reduce the timestep (halve it at least) and scale the numbers of steps so that the "
                                          "simulated times stay the same; check the neighbor-list settings.")
        return self.passed(f"Total energy conserved: drift {drift:+.2%}, scatter {spread:.2%} of the kinetic energy.", **ev)


class AtomCountCheck(Check):
    name, group = "atom_count", "log"

    def run(self, m, targets):
        counts = [b.natoms for b in m.log.blocks if b.natoms]
        if len(counts) < 1:
            return self.abstain("The log shows no atom counts.")
        if len(set(counts)) > 1:
            return CheckResult(self.name, FAIL, f"The number of atoms changes during the simulation ({counts}).", {"atoms": counts},
                               fault_family="integration_stability", needs_rerun=True,
                               suggestion="Atoms are being lost. Find why (timestep, overlapping starting positions, boundary "
                                          "conditions) and correct it; do not ignore lost atoms.")
        return self.passed(f"{counts[0]} atoms throughout.", atoms=counts)


class MotionCheck(Check):
    name, group = "motion", "log"

    def run(self, m, targets):
        b = m.production_block
        if b is None or b.kind != "run" or b.rows < 3:
            return self.abstain("No dynamics run with at least three rows of output.")
        temp, pe = b.column("Temp"), (b.column("PotEng") if b.column("PotEng") is not None else b.column("E_pair"))
        frozen_t = temp is not None and float(np.max(np.abs(temp))) == 0.0
        frozen_e = pe is not None and float(np.ptp(pe)) == 0.0
        if frozen_t or frozen_e:
            return CheckResult(self.name, FAIL, "Nothing moves in the production run: "
                               + ("the temperature is exactly zero" if frozen_t else "the potential energy is exactly constant") + ".",
                               {"temperature_zero": frozen_t, "potential_energy_constant": frozen_e},
                               fault_family="ensemble_thermostat", needs_rerun=True,
                               suggestion="Make sure the atoms have velocities and that a time-integration fix (nve, nvt or npt) "
                                          "acts on all of them in every dynamics run.")
        # A start at rest. Atoms with no velocity on sites where the forces cancel do not move, and a thermostat
        # that rescales velocities has nothing to rescale; what temperature it later reports is rounding noise
        # amplified into a few collective motions. Thermal motion would have put energy into the potential:
        # (3/2) kB T per atom in a harmonic solid (equipartition), more in a liquid.
        first = next((x for x in m.log.blocks if x.kind == "run" and x.rows), None)
        t0 = first.column("Temp") if first is not None else None
        natoms = b.natoms or m.log.natoms
        if (t0 is not None and float(t0[0]) == 0.0 and pe is not None and temp is not None and natoms
                and m.script.units in properties.KB):
            pe0 = first.column("PotEng") if first.column("PotEng") is not None else first.column("E_pair")
            scale = 1.0 if properties._normalised(m.script) else 1.0 / natoms
            t_mean = float(np.mean(temp))
            if pe0 is not None and t_mean > 0.0:
                rise = (float(np.mean(pe)) - float(pe0[0])) * scale
                expected = 1.5 * properties.KB[m.script.units] * t_mean
                ev = {"temperature_at_first_step": 0.0, "mean_temperature": t_mean, "potential_energy_rise_per_atom": rise,
                      "equipartition_value": expected}
                if rise < REST_START_FRACTION * expected:
                    return CheckResult(
                        self.name, FAIL,
                        f"The atoms were started at rest (temperature exactly zero at the first step) and never took up "
                        f"thermal motion: the log reports {t_mean:.4g} for the temperature, but the potential energy per "
                        f"atom rose by only {rise:.3g} from its starting value, where thermal motion at that temperature "
                        f"puts at least {expected:.3g} there ((3/2) kB T). The sample is still the starting structure.",
                        ev, fault_family="initialization", needs_rerun=True,
                        suggestion="Give the atoms initial velocities before the first run: `velocity all create T seed "
                                   "mom yes rot yes dist gaussian`. On a perfect lattice use twice the target temperature, "
                                   "because half of the kinetic energy goes into potential energy; the thermostat then "
                                   "holds the target. Change nothing else.")
                return self.passed("Started at rest, and the potential energy took up its thermal share.", **ev)
        return self.passed("The system moves.")

    def recheck_script(self, script, targets, finding):
        if "temperature_at_first_step" not in finding.evidence or not script.segments:
            return []
        first_run = script.segments[0].command.line
        has_velocity = any(c.name == "velocity" and "create" in c.args and c.line < first_run for c in script.commands)
        stochastic = any(len(c.args) >= 3 and lammps_script.strip_suffix(c.args[2]) in ("langevin", "temp/csvr", "temp/csld")
                         for c in script.segments[0].fixes.values())
        return [] if has_velocity or stochastic else ["the corrected in.lammps still gives the atoms no velocities before the first run"]
