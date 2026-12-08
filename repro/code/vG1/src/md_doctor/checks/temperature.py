"""Check: the simulation ran at the temperature the task asks for.

Two comparisons against the temperature read from the statement.

1. Measured. The mean of the `Temp` column of the production run's thermodynamic output, with its standard error.
   - Thermostatted production. A thermostat holds the mean kinetic temperature at its target, so the mean must
     agree with the statement's temperature within sampling error. Tolerance: max(5 standard errors, 2 % of the
     target). The standard error is the larger of the one estimated from the samples (with their correlation) and
     the canonical one, T * sqrt(2 / (3 N)) / sqrt(n), so a short table with accidentally quiet samples cannot
     make the tolerance tight. The 2 % floor is there because the kinetic temperature a thermostat reports is
     biased at finite timestep (order dt^2) and by the thermostat's own algorithm; that bias is a fraction of a
     percent to about one percent in ordinary use and is not a fault.
   - Production without a thermostat (constant energy). The mean temperature is set by the total energy the run
     started with. If that state was drawn from a canonical ensemble at T, the temperature the run settles at
     differs from T by a random amount of relative size sqrt(kB / C_V) <= sqrt(2 / (3 N)) (C_V >= 3 N kB / 2).
     Tolerance: max(5 standard errors, 2 %, 4 * sqrt(2 / (3 N))) of the target.
2. Set. Every thermostat in force during the production run must have the statement's temperature as its target
   (start and stop equal to it within 1 %). This comparison has no sampling noise.

The check fails when either comparison fails. It abstains when the statement gives no single temperature, when the
statement and the script use different temperature scales (kelvin against reduced units; the conversion needs the
potential's energy scale), when the log has no usable temperature column, or when the script's control flow is
beyond the reader.

Nothing here depends on the system or the property: the tolerances come from equipartition and the canonical
fluctuation of the kinetic energy.
"""
from __future__ import annotations

import math

from .. import stats
from ..lammps_script import Script
from .base import ABSTAIN, FAIL, PASS, Check, CheckResult, Material

SIGMAS = 5.0                # standard errors allowed between the measured mean and the target
REL_FLOOR = 0.02            # smallest tolerance, as a fraction of the target (thermostat and timestep bias)
NVE_SIGMAS = 4.0            # canonical standard deviations allowed for a constant-energy production run
SET_REL_TOL = 0.01          # a thermostat's target must equal the statement's temperature within this fraction
MIN_SAMPLES = 4             # fewer thermo rows than this in the production run: no measured comparison


def _target(targets: dict) -> tuple[float | None, str | None]:
    t = (targets or {}).get("temperature") or {}
    value, units = t.get("value"), t.get("units")
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value <= 0:
        return None, None
    return float(value), units if units in ("K", "reduced") else None


def _thermostat_lines(thermostats) -> list[str]:
    return [t.command.text for t in thermostats]


def set_mismatches(script: Script, target: float) -> list[dict]:
    """Thermostats in force during the production run whose target is not the statement's temperature."""
    seg = script.production_segment()
    out = []
    for t in (seg.thermostats if seg else []):
        values = [v for v in (t.t_start, t.t_stop) if v is not None]
        if values and any(abs(v - target) > SET_REL_TOL * target for v in values):
            out.append({"fix": t.fix_id, "style": t.style, "t_start": t.t_start, "t_stop": t.t_stop,
                        "line": t.command.line, "command": t.command.text})
    return out


class TemperatureCheck(Check):
    name, group = "temperature", "statement"

    def run(self, material: Material, targets: dict) -> CheckResult:
        target, units = _target(targets)
        if target is None:
            return self.abstain("The statement gives no single target temperature.")
        script, log = material.script, material.log
        if units != script.temperature_units:
            return self.abstain(
                f"The statement gives the temperature in {units or 'units the check does not handle'} and the "
                f"script's units style ({script.units}) uses {script.temperature_units}; no conversion is attempted.",
                target=target, target_units=units, script_units=script.units)
        if script.control_flow:
            return self.abstain("The script uses loops, jumps or includes; the production run cannot be located.")
        seg = script.production_segment()
        if seg is None:
            return self.abstain("The script has no run command with a positive number of steps.")

        evidence: dict = {"target": target, "units": units, "production_run_line": seg.command.line,
                          "production_run": seg.command.text}
        thermostats = seg.thermostats
        thermostatted = bool(thermostats)
        evidence["production_thermostats"] = _thermostat_lines(thermostats)
        mismatches = set_mismatches(script, target)
        evidence["thermostat_target_mismatches"] = mismatches

        # -- measured ---------------------------------------------------------------------------------------------
        measured_fail, measured_note = False, ""
        run_blocks = log.run_blocks
        block = None
        if len(log.blocks) == len(script.segments) and log.blocks and log.blocks[seg.index].kind == "run":
            block = log.blocks[seg.index]
        elif run_blocks:
            block = run_blocks[-1]
        temp = block.column("Temp") if block is not None else None
        natoms = (block.natoms if block is not None else None) or log.natoms
        if temp is None or len(temp) < MIN_SAMPLES or not natoms or natoms < 2:
            measured_note = "no usable Temp column in the production run's thermodynamic output"
            evidence["measured"] = None
        else:
            mean, sem_sample, g = stats.mean_and_sem(temp)
            canonical_rel = math.sqrt(2.0 / (3.0 * natoms))            # relative sd of the kinetic temperature
            sem = max(sem_sample, target * canonical_rel / math.sqrt(len(temp)))
            tol = max(SIGMAS * sem, REL_FLOOR * target)
            if not thermostatted:
                tol = max(tol, NVE_SIGMAS * canonical_rel * target)
            deviation = mean - target
            measured_fail = abs(deviation) > tol
            evidence["measured"] = {"mean": mean, "sem": sem, "samples": int(len(temp)), "natoms": int(natoms),
                                    "statistical_inefficiency": g, "tolerance": tol, "deviation": deviation,
                                    "relative_deviation": deviation / target, "thermostatted": thermostatted,
                                    "thermo_block": block.index}

        if not measured_fail and not mismatches:
            if evidence["measured"] is None and not thermostats:
                return CheckResult(self.name, ABSTAIN, f"Nothing to compare the target temperature with: {measured_note}.",
                                   evidence)
            m = evidence["measured"]
            what = (f"measured {m['mean']:.6g} +/- {m['sem']:.2g} over {m['samples']} samples" if m
                    else "thermostat target matches (no measurement)")
            return CheckResult(self.name, PASS, f"Temperature agrees with the statement's {target:g} {units}: {what}.",
                               evidence)

        # -- failed: say what, name the family, suggest the change ----------------------------------------------------
        m = evidence["measured"]
        parts = []
        if m and measured_fail:
            parts.append(f"the production run's mean temperature is {m['mean']:.6g} +/- {m['sem']:.2g} {units} "
                         f"({m['relative_deviation']:+.1%} from the target; tolerance {m['tolerance'] / target:.1%})")
        if mismatches:
            parts.append("; ".join(f"`{x['command']}` (line {x['line']}) sets the thermostat to "
                                   f"{x['t_start']:g} -> {x['t_stop']:g}" for x in mismatches))
        summary = f"The statement asks for a temperature of {target:g} {units}, but " + " and ".join(parts) + "."

        earlier = [t for s in script.segments[: seg.index] for t in s.thermostats]
        if mismatches:
            family = "ensemble_thermostat"
            suggestion = (f"Set the thermostat target to {target:g} (both the start and the stop value) in "
                          + ", ".join(f"fix {x['fix']} on line {x['line']}" for x in mismatches)
                          + f". Make every earlier stage that prepares the state (initial velocities, equilibration "
                          f"thermostats) use {target:g} as well.")
        elif thermostatted:
            family = "ensemble_thermostat"
            suggestion = (f"The production thermostat is set to {target:g} but the temperature that is reported is "
                          f"not. Make the thermostat act on the atoms whose temperature is measured, with a damping "
                          f"time short enough to reach the target, and give the system time to reach it before the "
                          f"production run.")
        elif any(v is not None and abs(v - target) > SET_REL_TOL * target
                 for t in earlier for v in (t.t_stop,)):
            family = "ensemble_thermostat"
            suggestion = (f"The stage before the production run thermostats at a temperature other than {target:g}. "
                          f"Equilibrate at {target:g} before the production run.")
        elif earlier:
            family = "equilibration"
            suggestion = (f"The production run has no thermostat and its temperature left the {target:g} that the "
                          f"earlier stage was set to. Equilibrate longer at {target:g} before the production run, so "
                          f"that the constant-energy run starts from a state at the target temperature.")
        else:
            family = "initialization"
            suggestion = (f"No stage of the script controls the temperature, so the system settled away from the "
                          f"velocities it was given (kinetic energy flows into potential energy as the starting "
                          f"structure relaxes). Add an equilibration stage with a thermostat at {target:g} before "
                          f"the production run.")
        if not thermostatted:
            # A constant-energy run cannot be aimed at a temperature better than the canonical spread of its
            # starting state. Unless the task asks for constant energy, hold the temperature where it is measured.
            if (targets or {}).get("ensemble") == "NVE":
                suggestion += " Keep the production run at constant energy, as the task asks."
            else:
                suggestion = (f"Nothing holds the temperature during the production run. Thermostat the production run "
                              f"itself at {target:g} (for example `fix ID all nvt temp {target:g} {target:g} Tdamp`, Tdamp "
                              f"about 100 timesteps in time units, in place of the constant-energy integrator), from the "
                              f"start of the script. A thermostat during equilibration only is not enough: the "
                              f"constant-energy run that follows settles a few percent away from the target.")
        return CheckResult(self.name, FAIL, summary, evidence, fault_family=family, suggestion=suggestion,
                           needs_rerun=True, symptom=not mismatches)

    def recheck_script(self, script: Script, targets: dict, finding: CheckResult) -> list[str]:
        target, units = _target(targets)
        if target is None or script.control_flow:
            return []
        if script.production_segment() is None:
            return ["the corrected in.lammps has no run command with a positive number of steps"]
        return [f"in the corrected in.lammps, `{x['command']}` (line {x['line']}) still sets the production "
                f"thermostat to {x['t_start']:g} -> {x['t_stop']:g}, not {target:g}"
                for x in set_mismatches(script, target)]
