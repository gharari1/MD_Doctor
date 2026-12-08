"""Checks on what the run produced and on how analyze.py reads it: equilibration, sampling, extraction.

These are the checks for faults that leave the script plausible and the log clean.

equilibration
    The data that the reported value is computed from must not include the relaxation from the starting state.
    Two tests.
    (a) By construction: a script that builds its starting state itself (create_atoms, velocity create; no restart
        or data file) and starts collecting the analysed data with no dynamics run before it is averaging over
        the relaxation, whatever the numbers look like. Applies when analyze.py uses the earliest data (found by
        the probe), or when the data are not a per-time table (a g(r) file): then when the averaging fix samples
        from its first steps.
    (b) By the numbers: stats.transient_test on each series analyze.py averages, from the first row it uses. If
        analyze.py does not average a per-time series (it fits one, or reads a g(r) file), the same test on the
        potential energy and the volume of the production run in the log.
sampling
    For a diffusion coefficient: the mean squared displacement over the second half of the run must be linear in
    time (log-log slope <= 1.25); above that the motion is still ballistic and no fit window gives a diffusion
    coefficient. For a mean, the check counts the independent samples it rests on (n / g, g the statistical
    inefficiency) and records the count, but does not fail the run on it: whether a count is enough depends on
    the precision the task needs, which the layer does not know, and on my own cases the count failed a correct
    simulation whose observable fluctuates slowly (a density under a slow barostat) four times in five.
extraction
    analyze.py's value is compared with the same quantity computed independently from the raw outputs by its
    definition (properties.py). Tolerances: for a mean of a thermodynamic quantity, max(6 standard errors, 0.5 %);
    for a diffusion coefficient a factor 1.35 either way, or twice the difference between the slopes of the third
    and fourth quarters of the run if that is larger (how far the fit window moves a single-trajectory slope);
    for a g(r) peak position 1.5 bins or 1 %; for its height 5 %; for a coordination number max(10 %, twice the
    change across one bin, 0.3).
analysis_runs
    analyze.py must produce a finite value, and a positive one for quantities that cannot be negative.

Changed and added in vG1:

extraction
    A mean (density, energies per atom, lattice constant, pressure, temperature) is compared within
    max(6 standard errors, 1e-4 of the value). The 0.5 % floor of v1 is gone: two estimates of one mean from one
    trajectory differ by sampling error and by the rounding of printed numbers, nothing else, and for a crystal
    0.5 % of an energy or a lattice constant is far more than a wrong choice of rows or of column moves the value.
    Where the file analyze.py reads is written from a variable whose expression is the quantity itself
    (properties.column_meaning), the comparison is with the mean of that column, which has many more samples
    behind it than the log's thermodynamic rows.
    A reported standard error (metric names with "standard error", "sem", "uncertainty") is not compared with a
    mean. It is judged by what it does with correlation: if putting the rows of the file in another order leaves
    the reported number unchanged, the analysis treats the samples as independent; that is a fault when they are
    not (statistical inefficiency g >= 2, so the naive error is too small by sqrt(g) or more). An error that does
    depend on the order is compared with sd * sqrt(g / n) where the column is the quantity itself and the series
    holds at least 50 independent samples: more than 2.5 times under it, or 4 times over it, fails.
data_use
    Which rows of the file the value rests on, found by the probe. Fails when (a) the value depends on no row of
    the second half of the file: a result "over the production run" taken from its early part only, where a
    transient sits and where a displacement is not yet diffusive; (b) a mean rests on
    under a quarter of the production rows (the last row alone, the last few); (c) the file holds running
    averages (`ave running`: each row is already the mean of all samples before it) and the analysis averages
    the rows again, which counts the early samples many times.
sampling
    For a g(r) peak: the statistical error of the peak bin from the number of pairs counted in it,
    1 / sqrt(frames * N * dn / 2), dn the mean number of neighbours in that bin; above 5 % the maximum over noisy
    neighbouring bins is biased upwards and its position jitters.
    For a diffusion coefficient: a mean squared displacement that still grows faster than linearly after the atoms
    have moved more than two interatomic spacings is not the short-time ballistic regime (that ends within a
    fraction of one spacing): the whole system is drifting. The finding then says so, and asks for the
    centre-of-mass motion to be removed, not for a longer run.
    Where the statement fixes the length of the production run, no finding asks for a longer one.
"""
from __future__ import annotations

import math

import numpy as np

from .. import lammps_script, probe, properties, statement_text, stats
from .base import Check, CheckResult, FAIL, Material
from .statement import box_volume

MIN_NEFF = 5.0
SAMPLING_MIN_ROWS = 20      # fewer rows than this cannot show how correlated they are
MSD_MAX_EXPONENT = 1.25
SCALAR_SIGMAS = 6.0         # standard errors between analyze.py's mean and the independent one
DIFFUSION_FACTOR = 1.35
DRIFT_SPACINGS_SQUARED = 4.0   # a superlinear displacement beyond this many squared spacings is a drift, not ballistic motion
RDF_NOISE_LIMIT = 0.05      # relative counting error of the g(r) peak bin above which a peak reading is not trusted
ORDER_BLIND = 1e-9          # relative change of a reported error under reordering below which it ignores the order
CORRELATED_FROM = 2.0       # statistical inefficiency from which correlated samples make a naive error wrong
SEM_FACTOR_LOW, SEM_FACTOR_HIGH = 2.5, 4.0   # how far a reported standard error may lie under and over the one recomputed
SEM_MIN_INDEPENDENT = 50.0  # independent samples the series must hold for that comparison to be made
END_UNUSED_FROM = 0.5       # a value that depends on no row past this fraction of the file ignores the late part of the run
FEW_ROWS_BELOW = 0.25       # a mean that rests on less than this fraction of the production rows
POSITIVE_KINDS = ("density", "lattice_constant", "diffusion", "rdf_peak_position", "rdf_peak_height", "coordination_number")


def _fresh_start(script: lammps_script.Script) -> bool:
    names = {c.name for c in script.commands}
    return "read_restart" not in names and "read_data" not in names and ("create_atoms" in names or "velocity" in names)


def _immediate(fx) -> bool:
    """Whether an averaging fix samples from its first steps: no `start`, and the first output's window reaches
    back to within one sampling interval of where the fix began."""
    if fx.start:
        return False
    if None in (fx.nevery, fx.nrepeat, fx.nfreq):
        return True
    return fx.nfreq - (fx.nrepeat - 1) * fx.nevery <= max(fx.nevery, 1)


class EquilibrationCheck(Check):
    name, group = "equilibration", "equilibration"

    def _static(self, m: Material) -> list[dict]:
        """Analysed files whose collection starts with the simulation itself."""
        if not _fresh_start(m.script) or m.script.control_flow:
            return []
        out = []
        for name in m.analysed_names:
            fx = m.fix_for(name)
            if fx is None or fx.md_steps_before != 0 or fx.first_segment is None:
                continue
            if m.script.segments[fx.first_segment].kind != "run":
                continue
            t = m.tables.get(name)
            if t is not None and t.kind == "rows" and fx.ave == "one":
                pr = m.probe(name)
                first = pr.first_used_row() if pr is not None and pr.segment_response else (0 if not m.use_probe else None)
                if first != 0:
                    continue                                   # the analysis skips the start, or could not be probed
            elif not _immediate(fx):
                continue
            out.append({"file": name, "fix": fx.fix_id, "line": fx.command.line, "command": fx.command.text})
        return out

    def run(self, m: Material, targets: dict) -> CheckResult:
        seg = m.script.production_segment()
        if seg is None:
            return self.abstain("The script runs no dynamics.")
        static = self._static(m)
        analysed = m.analysed_means
        series = analysed or m.proxies
        tests = []
        for s in series:
            r = stats.transient_test(s.values)
            if r is not None:
                tests.append({"series": s.label, "role": s.role, "file": s.file, "first_row": s.first_row, **r})
        evidence = {"collection_from_the_first_step": static, "tests": tests,
                    "series_tested": [s.label for s in series]}
        dynamic = [t for t in tests if t["transient"]]
        if not static and not dynamic:
            if not tests:
                return self.abstain("No series long enough to test for a transient, and data collection does not "
                                    "start with the simulation.", **evidence)
            return self.passed("No transient in " + ", ".join(t["series"] for t in tests) + ".", **evidence)

        parts, hints = [], []
        for d in static:
            parts.append(f"`{d['command']}` (line {d['line']}) starts collecting {d['file']} at the first step of the "
                         f"simulation, with no dynamics run before it, and the analysis uses that data from its start")
        for t in dynamic:
            parts.append(f"{t['series']} starts away from where it settles: its first {t['prefix_rows']} row(s) average "
                         f"{t['prefix_mean']:.6g} against {t['reference_mean']:.6g} +/- {t['reference_sem']:.2g} for the "
                         f"second half, and that moves the overall mean by {t['bias_in_sem']:+.1f} standard errors")
            if t["transient_rows"]:
                hints.append(f"in {t['series']} the transient covers about the first {t['transient_rows']} of {t['rows']} rows")
        analysis_fix = bool(analysed) and all(t["role"] == "analysed" for t in dynamic) and all(
            (m.tables.get(d["file"]) is not None and m.tables[d["file"]].kind == "rows") for d in static)
        suggestion = ("Let the system equilibrate before any data are collected: add a `run` of dynamics, in the same "
                      "ensemble and at the same conditions as the production run, before the command that starts "
                      "writing the analysed file, and leave the production run's length as it is. The equilibration "
                      "must be long enough to pass the transient"
                      + (" (" + "; ".join(hints) + ")" if hints else "") + ".")
        if analysis_fix:
            suggestion += (" If in.lammps cannot be changed, make analyze.py leave out the rows that belong to the "
                           "transient instead.")
        return CheckResult(self.name, FAIL, "The reported value includes the relaxation from the starting state: "
                           + "; ".join(parts) + ".", evidence, fault_family="equilibration", suggestion=suggestion,
                           needs_rerun=True, analysis_fix=analysis_fix, symptom=not static)

    def recheck_script(self, script, targets, finding) -> list[str]:
        if not finding.evidence.get("collection_from_the_first_step") or script.control_flow:
            return []
        from ..outputs import averaging_fixes

        files = {d["file"] for d in finding.evidence["collection_from_the_first_step"]}
        return [f"in the corrected in.lammps, `{fx.command.text}` still starts collecting {fx.file} with no dynamics "
                f"run before it" for fx in averaging_fixes(script)
                if fx.file in files and fx.md_steps_before == 0 and _immediate(fx)]


class SamplingCheck(Check):
    name, group = "sampling", "sampling"

    def run(self, m: Material, targets: dict) -> CheckResult:
        seg = m.script.production_segment()
        if seg is None:
            return self.abstain("The script runs no dynamics.")
        evidence: dict = {}
        problems, hints = [], []
        if m.kind == "diffusion":
            est = properties.diffusion(m.script, m.log, m.tables, m.fixes)
            if est is not None and est.detail.get("loglog_exponent") is not None:
                e = est.detail["loglog_exponent"]
                evidence["msd_loglog_exponent"] = e
                found = properties.msd_series(m.script, m.log, m.tables, m.fixes)
                vol, n = box_volume(m), m.log.natoms
                moved = float(found[1][-1]) / (vol / n) ** (2.0 / 3.0) if found is not None and vol and n else None
                evidence["msd_end_in_spacings_squared"] = moved
                if e > MSD_MAX_EXPONENT and moved is not None and moved > DRIFT_SPACINGS_SQUARED:
                    evidence["drift"] = True
                    com = [c.text for c in m.script.find("compute") if len(c.args) >= 3 and lammps_script.strip_suffix(c.args[2]) == "msd"
                           and not ("com" in c.args and c.args[c.args.index("com") + 1:][:1] == ("yes",))]
                    return CheckResult(
                        self.name, FAIL,
                        f"The mean squared displacement grows as time^{e:.2f} over the second half of the production run "
                        f"although the atoms have already moved {moved:.0f} squared interatomic spacings. Thermal motion is "
                        f"ballistic (time^2) only within a fraction of one spacing and linear in time after that; a "
                        f"displacement that keeps growing as time^2 over many spacings is the whole system drifting: the "
                        f"atoms carry a net momentum, and the displacement includes the motion of the centre of mass.",
                        evidence, fault_family="initialization", needs_rerun=True,
                        suggestion="Remove the centre-of-mass motion: create the velocities with zero total momentum "
                                   "(`velocity ... mom yes`, which is also the default; remove `mom no`), and measure the "
                                   "displacement relative to the centre of mass (`compute ID all msd com yes`"
                                   + (f"; now: `{com[0]}`" if com else "") + "). Do not lengthen the run for this: a longer "
                                   "run of a drifting system drifts further.")
                if e > MSD_MAX_EXPONENT:
                    problems.append(f"the mean squared displacement still grows as time^{e:.2f} over the second half of "
                                    f"the production run (a diffusing system gives 1), so the run ends before the "
                                    f"motion is diffusive")
                    if "production" in statement_text.run_lengths(m.statement):
                        hints.append("the statement fixes the length of the production run, so leave it as it is and find "
                                     "what keeps the displacement from becoming linear within it: the output must cover "
                                     "the whole production run from its first step, with time measured from the start of "
                                     "that run")
                    else:
                        hints.append("lengthen the production run until the mean squared displacement is linear in time "
                                     "(several times longer)")
        if m.kind in ("rdf_peak_position", "rdf_peak_height"):
            noise = self._rdf_noise(m)
            if noise is not None:
                evidence["rdf"] = noise
                if noise["relative_error_of_peak_bin"] > RDF_NOISE_LIMIT:
                    need = math.ceil(noise["frames"] * (noise["relative_error_of_peak_bin"] / 0.01) ** 2)
                    return CheckResult(
                        self.name, FAIL,
                        f"g(r) is averaged over {noise['frames']} frame(s) of {noise['atoms']} atoms: the bin at the first "
                        f"peak counts about {noise['pairs_per_frame']:.0f} pairs per frame, so its value is uncertain by "
                        f"{noise['relative_error_of_peak_bin']:.1%} (limit {RDF_NOISE_LIMIT:.0%}). The maximum over such "
                        "noisy bins is biased upwards, and where it falls is partly chance.", evidence,
                        fault_family="sampling_uncertainty", needs_rerun=True,
                        suggestion=f"Average g(r) over many more frames spread over the production run: in `{noise['command']}` "
                                   f"raise Nrepeat (and, if needed, Nfreq, keeping Nevery x Nrepeat <= Nfreq and Nfreq no "
                                   f"longer than the run) so that the file holds the mean of at least {need} frames. Keep the "
                                   "number of bins, the cutoff and the length of the run.")
        series = ([s for s in m.analysed_means if len(s.values) >= SAMPLING_MIN_ROWS]
                  or [s for s in m.proxies if len(s.values) >= SAMPLING_MIN_ROWS])
        rows = []
        for s in series:
            g = stats.conservative_inefficiency(s.values)
            n = len(s.values)
            n_eff = n / g if g is not None else None
            rows.append({"series": s.label, "role": s.role, "rows": n, "statistical_inefficiency": g, "n_eff": n_eff})
        evidence["series"] = rows
        if problems:
            return CheckResult(self.name, FAIL, "The production run is too short for the reported value: "
                               + "; ".join(problems) + ".", evidence, fault_family="sampling_uncertainty",
                               suggestion="Collect more data: " + "; ".join(dict.fromkeys(hints)) + ". Keep the "
                               "equilibration, and keep the output intervals so that analyze.py reads the same format.",
                               needs_rerun=True)
        if "msd_loglog_exponent" not in evidence:
            return self.abstain("Nothing the check can fail a run on: it judges only whether a mean squared displacement "
                                "is linear in time"
                                + (f" (independent samples counted, fewest {min((r['n_eff'] or 0) for r in rows):.0f}, "
                                   "recorded only)" if rows else "") + ".", **evidence)
        return self.passed("The mean squared displacement is linear in time.", **evidence)

    def _rdf_noise(self, m: Material) -> dict | None:
        """The counting error of the g(r) bin at the first peak, from the number of frames the file averages."""
        ids = {c.args[0] for c in m.script.find("compute") if len(c.args) >= 3 and lammps_script.strip_suffix(c.args[2]) == "rdf"}
        n = (m.production_block.natoms if m.production_block else None) or m.log.natoms
        for fx in m.fixes:
            t = m.tables.get(fx.file or "")
            if (t is None or t.kind != "blocks" or fx.file not in m.analysed_names or not n
                    or not any(v.startswith(tuple(f"c_{i}" for i in ids)) for v in fx.values)):
                continue
            b = t.mean_block()
            if b is None or b.shape[1] < 4 or b.shape[0] < 8:
                continue
            f = properties.rdf_features(b[:, 1], b[:, 2], b[:, 3])
            if f is None:
                continue
            ip = int(np.argmin(np.abs(b[:, 1] - f["peak_r"])))
            neighbours = float(b[ip, 3] - b[ip - 1, 3]) if ip > 0 else 0.0
            frames = len(t.block_sizes) * (fx.nrepeat or 1)
            if neighbours <= 0.0 or frames <= 0:
                continue
            pairs = n * neighbours / 2.0
            return {"frames": int(frames), "blocks": len(t.block_sizes), "atoms": int(n), "pairs_per_frame": pairs,
                    "relative_error_of_peak_bin": 1.0 / math.sqrt(frames * pairs), "command": fx.command.text}
        return None

    def recheck_script(self, script, targets, finding) -> list[str]:
        return []


class DataUseCheck(Check):
    """Which rows of the file it reads analyze.py's value rests on (found by the probe), against what the file is."""

    name, group = "data_use", "extraction"

    def run(self, m: Material, targets: dict) -> CheckResult:
        if m.analysis.get("status") != "ok" or m.analysis.get("value") is None or not m.use_probe:
            return self.abstain("analyze.py gave no value, or the probe is off.")
        seg = m.script.production_segment()
        if seg is None or m.script.control_flow:
            return self.abstain("The script's stages cannot be followed, or it runs no dynamics.")
        looked, problems, fixes, families = [], [], [], []
        kind = m.kind or ""
        for name in m.analysed_names:
            t, fx = m.tables.get(name), m.fix_for(name)
            if t is None or fx is None or t.kind != "rows" or fx.mode != "scalar" or t.nrows < 5 or fx.first_segment is None:
                continue
            pr = m.probe(name)
            used = pr.rows_used() if pr is not None and pr.complete and len(pr.segment_response) == len(pr.segment_bounds) else None
            if used is None:
                continue
            first, stop, count = used
            n = t.nrows
            responses = [r for r in pr.segment_response if abs(r) > probe.SENSITIVE]
            mean_like = min(responses) * max(responses) > 0 and not kind.startswith("sem:") and kind != "diffusion"
            # the share of the file's rows that belong to the production run (the fix may have been collecting before)
            lengths = [s.steps for s in m.script.segments[fx.first_segment:] if s.kind == "run"]
            share = (seg.steps / sum(lengths)) if seg.steps and lengths and all(x is not None for x in lengths) and sum(lengths) > 0 else None
            row = {"file": name, "rows": n, "first_row_used": first, "last_row_used": stop - 1, "rows_in_used_stretches": count,
                   "ave": fx.ave, "production_share_of_file": share, "mean_like": mean_like}
            looked.append(row)
            if fx.ave == "running":
                if mean_like and first < 0.5 * n:
                    problems.append(f"{name} is written with `ave running`: each row is already the average of every sample up "
                                    f"to its time, and the last row is the average over the whole run. analyze.py's value "
                                    f"depends on rows {first + 1} to {stop} of {n}: it averages these running averages again, "
                                    "which counts the earliest samples in every row")
                    fixes.append(f"take the last row of {name} as the result (or write plain block averages, without "
                                 "`ave running`, and average those)")
                    families.append("analysis_extraction")
                continue
            if fx.ave != "one":
                continue
            if stop <= END_UNUSED_FROM * n:
                problems.append(f"analyze.py's value depends only on rows {first + 1} to {stop} of the {n} rows of {name}: the "
                                f"last {n - stop} rows, the whole later part up to the end of the production run, do not enter it")
                fixes.append(f"use the rows of {name} up to the last one" + (" (for a slope, fit the late part of the curve, "
                             "where the displacement is linear in time)" if kind == "diffusion" else ""))
                families.append("analysis_extraction")
            elif mean_like and share is not None and count < FEW_ROWS_BELOW * share * n:
                problems.append(f"analyze.py's value rests on {count} of the {n} rows of {name} (rows {first + 1} to {stop}): a "
                                f"small part of the {round(share * n)} rows the production run wrote, so the reported mean is "
                                "far noisier than the run allows")
                fixes.append(f"average over all rows of {name} that belong to the production run (leave out only a "
                             "transient at the start, if there is one)")
                families.append("sampling_uncertainty")
        ev = {"files": looked}
        if not looked:
            return self.abstain("No file of one row per output time that the analysis could be probed on.", **ev)
        if not problems:
            return self.passed("analyze.py's value rests on the rows of the production run up to its end.", **ev)
        return CheckResult(self.name, FAIL, "analyze.py does not use the data the run wrote as the task asks: " + "; ".join(problems) + ".",
                           ev, fault_family=families[0], needs_rerun=False, analysis_fix=True, analysis_only=True,
                           suggestion="In analyze.py, " + "; ".join(fixes) + ". The files hold the right data: leave in.lammps "
                                      "exactly as it is.")


def _ratio_hint(ratio: float, natoms: int | None) -> str:
    """A reading of the ratio reported / recomputed, when it is close to a factor with a known meaning."""
    candidates = {6.0: "a missing division by 6 (2 x dimensions)", 3.0: "a factor 3 (one Cartesian component against the total)",
                  2.0: "a factor 2", 23.0605: "eV against kcal/mol", 96.485: "eV against kJ/mol", 1000.0: "a factor 1000 (unit prefix)",
                  10.0: "a factor 10 (unit conversion)", 100.0: "a factor 100 (unit conversion)", 1e4: "a factor 10^4 (A^2/ps against cm^2/s)",
                  0.602214: "the g/cm^3 conversion of (g/mol)/A^3"}
    if natoms:
        candidates[float(natoms)] = f"the number of atoms ({natoms}): a total against a per-atom value"
    for f, text in candidates.items():
        for r, how in ((f, "larger"), (1.0 / f, "smaller")):
            if r > 0 and abs(ratio / r - 1.0) < 0.03:
                return f" The reported value is {how} by {text}."
    return ""


class ExtractionCheck(Check):
    name, group = "extraction", "extraction"

    def run(self, m: Material, targets: dict) -> CheckResult:
        if m.analysis.get("status") != "ok" or m.analysis.get("value") is None:
            return self.abstain("analyze.py gave no value to compare.")
        kind = m.kind or ((targets or {}).get("property") if (targets or {}).get("property") in properties.KINDS else None)
        if kind is None:
            return self.abstain(f"The metric `{m.metric_name}` is not one the check can recompute.")
        if kind.startswith("sem:"):
            return self._standard_error(m, kind[4:])
        # the mean of the analysed file's own column, where the variable written to it is the quantity: many more
        # samples than the log's thermodynamic rows; otherwise the estimate from the log and the other outputs
        est = (properties.file_mean(kind, m.script, m.log, m.tables, m.fixes, m.analysed_names)
               or properties.estimate(kind, m.script, m.log, m.tables, m.fixes))
        if est is None:
            return self.abstain(f"The outputs do not hold what is needed to recompute the {kind.replace('_', ' ')} independently.", kind=kind)
        factor = properties.conversion(kind, m.script.units, m.metric_units)
        if factor is None:
            return self.abstain(f"The metric's units `{m.metric_units}` are not recognised for a {kind.replace('_', ' ')} "
                                f"in `{m.script.units}` units; no comparison is made.", kind=kind)
        if kind == "diffusion" and (est.detail.get("loglog_exponent") or 1.0) > MSD_MAX_EXPONENT:
            return self.abstain("The mean squared displacement is not linear in time; there is no diffusion coefficient "
                                "to compare with (see the sampling check).", kind=kind)
        expected, reported = est.value * factor, float(m.analysis["value"])
        sem = (est.sem or 0.0) * abs(factor)
        if kind in properties.MEAN_KINDS:
            tol = max(SCALAR_SIGMAS * sem, est.detail.get("rel_floor", properties.REL_FLOOR) * abs(expected))
        elif kind == "diffusion":
            tol = max(abs(expected) * (1.0 - 1.0 / DIFFUSION_FACTOR), 2.0 * sem)
        elif kind == "rdf_peak_position":
            tol = max(1.5 * sem, 0.01 * abs(expected))
        elif kind == "rdf_peak_height":
            tol = 0.05 * abs(expected)
        else:
            tol = max(0.10 * abs(expected), 2.0 * sem, 0.3)
        ratio = reported / expected if expected else math.inf
        evidence = {"kind": kind, "reported": reported, "recomputed": expected, "recomputed_sem": sem, "tolerance": tol,
                    "ratio": ratio, "source": est.source, "units": m.metric_units, "detail": est.detail}
        ok = abs(reported - expected) <= tol
        if kind in ("rdf_peak_position", "rdf_peak_height", "coordination_number"):
            # a noisy g(r) can have its highest point a little away from the first maximum, and an analysis may
            # read one block of the file instead of their mean; any of these readings is right
            keys = {"rdf_peak_position": ("peak_r", "highest_r"), "rdf_peak_height": ("peak_g", "highest_g"),
                    "coordination_number": ("coordination",)}[kind]
            readings = [f.get(k) for f in [est.detail, *est.detail.get("alternatives", [])] for k in keys]
            ok = ok or any(v is not None and abs(reported - v * factor) <= tol for v in readings)
        if kind == "diffusion":
            # within the factor either way, or within twice the spread between the two late quarter-slopes
            ok = (expected > 0 and 1.0 / DIFFUSION_FACTOR <= ratio <= DIFFUSION_FACTOR) or abs(reported - expected) <= 2.0 * sem
        if ok:
            return self.passed(f"analyze.py's value {reported:.6g} agrees with {expected:.6g} computed from {est.source}.", **evidence)
        columns = []
        styles = {c.args[0]: lammps_script.strip_suffix(c.args[2]) for c in m.script.find("compute") if len(c.args) >= 3}
        for name in m.analysed_names:
            fx, pr = m.fix_for(name), m.probe(name)
            if fx is not None:
                cols = ", ".join(f"column {j + 2} = {v}" for j, v in enumerate(fx.values))
                used = (" analyze.py's value responds to column(s) " + ", ".join(str(c + 1) for c in pr.columns_used) + "."
                        if pr is not None and pr.columns_used else "")
                notes = ""
                for cid, style in styles.items():
                    if any(v.startswith(f"c_{cid}") for v in fx.values):
                        if style == "msd":
                            notes += f" (c_{cid}[4] is the total squared displacement; [1], [2], [3] are its x, y and z parts.)"
                        elif style == "rdf":
                            notes += f" (c_{cid}[1] is r, c_{cid}[2] is g(r), c_{cid}[3] is the running coordination number.)"
                columns.append(f"{name} is written by `{fx.command.text}`: column 1 = {'row number' if fx.mode == 'vector' else 'timestep'}, {cols}.{notes}{used}")
        evidence["columns"] = columns
        hint = _ratio_hint(ratio, (m.production_block.natoms if m.production_block else None) or m.log.natoms)
        # when the recomputation used the very file analyze.py reads, that file holds the right data
        from_analysed_file = any(name in est.source for name in m.analysed_names if name != "log.lammps")
        factor_in_file = est.detail.get("factor")
        if factor_in_file is not None and not math.isclose(factor_in_file, 1.0, rel_tol=1e-9):
            # the file's column is a constant times the quantity: either file can carry the correction
            from_analysed_file = False
            where = (f"By the variable's expression the column holds {factor_in_file:.6g} times the {kind.replace('_', ' ')}: "
                     "correct the variable in in.lammps so that it is the quantity itself, or divide by that factor in "
                     "analyze.py, not both.")
        else:
            where = ("The file analyze.py reads holds the right data: the value above was computed from it. Change analyze.py "
                     "only, and leave in.lammps exactly as it is." if from_analysed_file else
                     "If the file itself holds the wrong quantity, correct the command in in.lammps that writes it.")
        return CheckResult(
            self.name, FAIL,
            f"analyze.py reports {reported:.6g} {m.metric_units}, but the {kind.replace('_', ' ')} computed from "
            f"{est.source} is {expected:.6g} {m.metric_units} (ratio {ratio:.4g}; tolerance {tol:.2g}).{hint}",
            evidence, fault_family="analysis_extraction",
            suggestion=("Correct how the value is extracted so that it is the quantity the task asks for: the right "
                        "column, the rows of the production run, the right normalisation and the conversion to "
                        f"{m.metric_units or 'the stated units'}. " + " ".join(columns) + " " + where),
            needs_rerun=False, analysis_fix=True, analysis_only=from_analysed_file)


    def _standard_error(self, m: Material, base: str) -> CheckResult:
        """A reported standard error of a mean: does it take the correlation of the samples into account?"""
        reported = float(m.analysis["value"])
        if base and base not in properties.MEAN_KINDS:
            return self.abstain(f"The metric is the standard error of a {base.replace('_', ' ')}, which is not a plain time "
                                "average; it is not judged.")
        for name in m.analysed_names:
            t, fx = m.tables.get(name), m.fix_for(name)
            if t is None or t.kind != "rows" or t.nrows < 20 or (fx is not None and fx.ave != "one"):
                continue
            pr = m.probe(name)
            cols = [c for c in (pr.columns_used if pr is not None else []) if c != 0] or ([1] if not m.use_probe else [])
            if not cols or cols[0] >= t.ncols:
                continue
            x = t.data[:, cols[0]]
            n, sd = len(x), float(np.std(x, ddof=1))
            g = stats.statistical_inefficiency(x)
            g_safe = stats.conservative_inefficiency(x) or g
            naive, correlated = sd / math.sqrt(n), sd * math.sqrt(g_safe / n)
            change = probe.order_response(m.workdir, name, reported) if m.use_probe else None
            ev = {"kind": "standard_error", "of": base or None, "reported": reported, "file": name, "column": cols[0] + 1, "rows": n,
                  "standard_deviation": sd, "statistical_inefficiency": g, "naive_standard_error": naive,
                  "standard_error_with_correlation": correlated, "change_when_rows_are_reordered": change}
            if reported <= 0.0:
                return CheckResult(self.name, FAIL, f"analyze.py reports {reported:.6g} for a standard error, which must be positive.",
                                   ev, fault_family="analysis_extraction", needs_rerun=False, analysis_fix=True, analysis_only=True,
                                   suggestion="Compute the standard error of the mean from the samples of the production run.")
            d = x - x.mean()
            lag1 = float(np.dot(d[:-1], d[1:]) / np.dot(d, d)) if float(np.dot(d, d)) > 0.0 else 0.0
            ev["lag_1_autocorrelation"] = lag1
            # correlated beyond doubt: g of 2 or more, and a lag-1 autocorrelation three of its own standard errors
            # (1 / sqrt(n) for independent samples) above zero
            if g < CORRELATED_FROM or lag1 < 3.0 / math.sqrt(n):
                return self.passed(f"The {n} samples in {name} are not measurably correlated (statistical inefficiency {g:.2f}, "
                                   f"lag-1 autocorrelation {lag1:.2f}), so the plain standard error of their mean is sound.", **ev)
            if change is None:
                return self.abstain("The samples are correlated, but analyze.py could not be tried on reordered rows to see "
                                    "whether its error estimate accounts for that.", **ev)
            if abs(change) > ORDER_BLIND:
                # It looks at the order. Where the column is the quantity itself (by its variable) and the units are
                # known, the number can also be compared: an estimate that accounts for correlation and is still
                # several times too small (blocks shorter than the correlation time) or too large (a standard
                # deviation in place of a standard error) is wrong by more than two estimators of one error differ.
                c = properties.column_meaning(base, fx.values[cols[0] - 1], m.script, (m.production_block.natoms if m.production_block else None) or m.log.natoms) \
                    if base and fx is not None and cols[0] - 1 < len(fx.values) else None
                factor = properties.conversion(base, m.script.units, m.metric_units) if base else None
                if c and factor and n / g_safe >= SEM_MIN_INDEPENDENT:
                    expected = correlated / abs(c) * abs(factor)
                    ev.update(expected_standard_error=expected, ratio=reported / expected)
                    if reported < expected / SEM_FACTOR_LOW or reported > expected * SEM_FACTOR_HIGH:
                        low = reported < expected
                        return CheckResult(
                            self.name, FAIL,
                            f"analyze.py reports a standard error of {reported:.6g} {m.metric_units}; the {n} samples in {name}, with "
                            f"their correlation taken into account (statistical inefficiency g = {g_safe:.1f}, about {n / g_safe:.0f} "
                            f"independent samples), give {expected:.6g}: the reported error is {expected / reported if low else reported / expected:.1f} "
                            f"times too {'small' if low else 'large'}."
                            + (" Blocks shorter than the correlation time, or too few lags of the autocorrelation, leave most of "
                               "the correlation in." if low else " A standard deviation of the samples is not the standard error "
                               "of their mean."), ev, fault_family="sampling_uncertainty", needs_rerun=False, analysis_fix=True,
                            analysis_only=True,
                            suggestion="In analyze.py only: estimate the standard error of the mean as sd * sqrt(g / n), with g = 1 + 2 * "
                                       "(sum of the autocorrelation function up to its first zero), or by block averaging with "
                                       f"blocks at least {max(10, int(5 * g_safe))} rows long (several correlation times) and at least 10 "
                                       "blocks. Leave in.lammps exactly as it is.")
                return self.passed(f"analyze.py's standard error depends on the order of the samples in {name} (it changes by "
                                   f"{change:+.1%} when the rows are reordered): it takes their correlation into account.", **ev)
            return CheckResult(
                self.name, FAIL,
                f"analyze.py reports a standard error of {reported:.6g} that does not change when the {n} rows of {name} are put "
                f"in another order: it treats them as independent samples. They are not: successive rows are correlated, "
                f"with a statistical inefficiency g = {g:.1f}, so only about {n / g:.0f} of the {n} are independent and the "
                f"true standard error is about sqrt(g) = {math.sqrt(g):.1f} times the naive sd/sqrt(n).", ev,
                fault_family="sampling_uncertainty", needs_rerun=False, analysis_fix=True, analysis_only=True,
                suggestion="Estimate the standard error with the correlation of the samples taken into account, in analyze.py "
                           "only: block averaging (cut the series into consecutive blocks much longer than the correlation "
                           "time, at least 10 blocks, and take the standard deviation of the block means divided by the "
                           "square root of the number of blocks), or sd * sqrt(g / n) with g = 1 + 2 * (sum of the "
                           "autocorrelation function up to its first zero). Leave in.lammps exactly as it is.")
        return self.abstain("The metric is a standard error, and no file of at least 20 rows per output time that analyze.py "
                            "reads was found to judge it on.")


class AnalysisRunsCheck(Check):
    name, group = "analysis_runs", "extraction"

    def run(self, m: Material, targets: dict) -> CheckResult:
        a = m.analysis
        if a.get("status") == "ok" and a.get("value") is not None:
            v = float(a["value"])
            if m.kind in POSITIVE_KINDS and v <= 0.0:
                return CheckResult(self.name, FAIL, f"analyze.py reports {v:.6g} for a {m.kind.replace('_', ' ')}, which "
                                   "cannot be zero or negative.", {"value": v, "kind": m.kind},
                                   fault_family="analysis_extraction", needs_rerun=False, analysis_fix=True,
                                   suggestion="Find why the extracted value has the wrong sign or is zero (column, "
                                              "sign convention, fitting range) and correct it.")
            return self.passed("analyze.py ran and printed a finite value.", value=v)
        tail = (str(a.get("stderr_tail") or "") + "\n" + str(a.get("stdout_tail") or "")).strip()[-800:]
        return CheckResult(self.name, FAIL, f"analyze.py did not produce a value (status: {a.get('status')}).",
                           {"status": a.get("status"), "output_tail": tail}, fault_family="analysis_extraction",
                           needs_rerun=False, analysis_fix=True,
                           suggestion="Make analyze.py run on the files this simulation writes and print the required "
                                      "JSON line. Its output ended with:\n" + tail)
