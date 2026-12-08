"""Arm D1: MD Doctor with a fixed set of checks.

Each round (one call of verify, after a LAMMPS run that exited 0):

  1. read the conditions the statement asks for (one model request in the first round, reused afterwards);
  2. ask every check what it needs from a diagnostic LAMMPS run (diagnostics.py) and make at most one, which
     counts against the run budget; then run every check in checks.FIXED_CHECKS on the script, the log, the
     outputs, analyze.py and the diagnostic (no model request);
  3. if no check fails, accept;
  4. otherwise ask the model for corrected files, giving it the statement, the two files and the failing checks'
     findings (what was measured, against what, and what to change);
  5. before anything is written or run, look at the proposal again: each failing check re-examines a corrected
     script (recheck_script), and a corrected analyze.py is run on a copy of the outputs and the checks it was
     meant to satisfy are applied to its value. A proposal that visibly does not resolve the findings goes back
     to the model once, with the reasons;
  6. return the revision; the harness reruns LAMMPS if the script changed and calls verify again either way.

The verdict (broken or not, and the fault family) comes from the checks, never from the model. When several checks
fail, the family reported is that of the first failing check, in the library's order, that names a cause (a wrong
setting, a warning); a finding that only measures a deviation is taken for its effect.

If the run budget or the time is spent, findings that analyze.py alone can resolve are still corrected; the rest
are reported and left.

A correction may change the commands that define the system, the interaction and the timestep only where a failing
check is about them (checks.statement.scope_problems), and its nvt, npt and nph lines must be ones LAMMPS accepts.

A correction must also keep what the statement fixes outright: where the statement gives the number of steps of
a stage or the timestep, a corrected script that has other values goes back to the model (vG1;
checks.statement.statement_fixed_problems).

A correction has to be confirmed by the check that asked for it: if a check that failed in an earlier round can no
longer be made after a revision (it abstains), D1 does not take that for success. It reports the finding as
unconfirmed and asks for the part of the revision that removed the evidence to be undone.

When a revised script stops LAMMPS, LammpsAgent's crash-fix loop rewrites it until it runs, and the harness says
so (ctx.script_from_crash_fix). D1 does not trust the rewrite any more than its own revision: every round verifies
whatever is in the working directory from scratch. It records the fact, and tells the model in the next repair
prompt that the script shown is the crash-fix rewrite and what the error was. It does not yet put back the last
script that ran cleanly; with the syntax pre-check and the scope rule a revision that stops LAMMPS should be rare.
"""
from __future__ import annotations

import dataclasses
import shutil

from harness.hook import HookContext, HookDecision

from . import diagnostics, lammps_script, probe, shared, spec
from .checks import FAIL, FIXED_CHECKS, CheckResult, Material
from .checks.statement import integrator_syntax_problems, scope_problems, statement_fixed_problems

MAX_SUMMARY_CHARS = 1200


def _carry(ctx) -> tuple[bool, str | None]:
    """What earlier rounds declared: (revised before, fault family named then)."""
    revised = any(d.action == "revise" for d in ctx.previous)
    family = next((d.fault_family for d in ctx.previous if d.fault_family not in (None, "none")), None)
    return revised, family


def _findings_text(findings) -> str:
    """The findings, causes first. A finding that only measures that something is off (a temperature away from a
    correctly set thermostat, a transient in the numbers) may be nothing but the effect of a finding that names a
    cause; when both kinds are present the model is told so, so that it does not also retune what was never wrong."""
    causes = [f for f in findings if not f.symptom]
    out = []
    for i, f in enumerate(causes + [f for f in findings if f.symptom], 1):
        if f.symptom and causes:
            out.append(f"Finding {i} (check: {f.check})\n  What was found: {f.summary}\n  What to change: Probably nothing "
                       f"for this finding itself: it is most likely a consequence of the finding(s) above. Correct those, and "
                       f"leave every other setting exactly as it is; the next run will show whether this one remains.")
        else:
            out.append(f"Finding {i} (check: {f.check})\n  What was found: {f.summary}\n  What to change: {f.suggestion}")
    return "\n\n".join(out)


def _earlier_text(ctx) -> str:
    rows = [f"Round {i}: changed {', '.join(sorted(d.files))}. {d.diagnosis[-600:]}" for i, d in enumerate(ctx.previous, 1)
            if d.action == "revise"]
    note = shared.crash_fix_note(ctx)
    rows += [note] if note else []
    return "\n".join(rows) if rows else "(none: this is the first correction)"


def _short(results) -> str:
    return " ".join(r.summary for r in results)[:MAX_SUMMARY_CHARS]


class MDDoctorFixed:
    name = "md-doctor-d1-vG1"
    checks = FIXED_CHECKS

    def run_checks(self, ctx, material: Material, targets: dict) -> list:
        results = []
        for check in self.checks:
            try:
                r = check.run(material, targets)
            except Exception as exc:  # noqa: BLE001 - one check failing to run must not stop the others
                r = check.abstain(f"The check could not run ({type(exc).__name__}: {exc}).")
                ctx.log("check_error", check=check.name, error=f"{type(exc).__name__}: {exc}"[:300])
            results.append(r)
            ctx.log("check", check=r.check, verdict=r.verdict, summary=r.summary[:500])
        return results

    def verify(self, ctx: HookContext) -> HookDecision:
        revised_before, earlier_family = _carry(ctx)
        material = Material.from_context(ctx)
        targets, spec_requests = spec.read_targets(ctx)
        evidence: dict = {"arm": "D1", "targets": targets, "model_requests": spec_requests,
                          "script_from_crash_fix": bool(getattr(ctx, "script_from_crash_fix", False))}
        if targets is None:
            # Without the statement's conditions the statement checks cannot run; say nothing new about the task.
            evidence["note"] = "the statement's conditions could not be read; no check was run"
            return HookDecision.accept(declared_broken=True if revised_before else None,
                                       fault_family=earlier_family, evidence=evidence)

        # The diagnostic run: at most one per round, for everything the checks want from it, and none when an
        # earlier round already measured this script. A run is kept back for a correction unless this round can
        # only confirm one.
        known: dict = {}
        for d in ctx.previous:
            known.update((d.evidence or {}).get("diagnostics") or {})
        last_seconds = shared.last_run_seconds(material.log_text)
        runs_left = ctx.run_budget - ctx.runs_used
        keep_back = 0 if (revised_before or not ctx.can_revise) else 1
        allowed = (runs_left > keep_back
                   and ctx.seconds_left > shared.RERUN_MARGIN * (last_seconds if last_seconds is not None else 120) + shared.MODEL_RESERVE_S)
        # A sample that an earlier round measured to be a liquid is not measured again after a correction made for
        # another finding: the diagnostic is there to find a crystal that never melted, and this one had.
        carried: dict = {}
        for d in ctx.previous:
            ev = d.evidence or {}
            verdicts = {c.get("check"): c.get("verdict") for c in ev.get("checks", [])}
            measured_then = (ev.get("diagnostics") or {}).get(ev.get("script_key") or "", {})
            if verdicts.get("phase") == "pass" and "mobility" in measured_then:
                carried = {"mobility": measured_then["mobility"]}
            elif verdicts.get("phase") == FAIL:
                carried = {}
        evidence["script_key"] = diagnostics.key(material.script_text)
        material = dataclasses.replace(material, run_extra=lambda text, label: ctx.run_extra_lammps(text, label),
                                       diagnostic_allowed=allowed, known_diagnostics=known, carried=carried)
        wanted: set[str] = set()
        for check in self.checks:
            try:
                wanted |= check.wants(material, targets)
            except Exception:  # noqa: BLE001
                pass
        if wanted:
            measured = material.diagnose(wanted)
            if measured:
                known[diagnostics.key(material.script_text)] = measured
            ctx.log("diagnostic", asked_for=sorted(wanted), allowed=allowed, measured=measured,
                    **{k: v for k, v in material._diag.items() if k not in ("result", "wanted")})
        evidence["diagnostics"] = known
        evidence["diagnostic_run"] = {k: v for k, v in material._diag.items() if k != "result"}

        results = self.run_checks(ctx, material, targets)
        evidence["checks"] = [r.public() for r in results]
        evidence["probes"] = {name: p.public() for name, p in material._probes.items() if p is not None}
        failing = [r for r in results if r.verdict == FAIL]
        passed = [r.check for r in results if r.verdict == "pass"]
        # A correction must be confirmed by the check that asked for it. If a check that failed in an earlier round
        # can no longer be made at all, the correction removed what it needs, and nothing has been shown.
        asked = {}
        for d in ctx.previous:
            for c in (d.evidence or {}).get("checks", []):
                if c.get("verdict") == FAIL:
                    asked.setdefault(c["check"], c)
        script_changed = any(shared.SCRIPT_NAME in d.files for d in ctx.previous)
        for r in results:
            if r.verdict == "abstain" and r.check in asked and revised_before and not r.evidence.get("no_diagnostic"):
                first = asked[r.check]
                failing.append(CheckResult(
                    r.check, FAIL,
                    f"After the earlier correction the {r.check} check can no longer be made ({r.summary}), so the "
                    f"correction it asked for is unconfirmed. It had found: {first['summary'][:400]}",
                    {"abstained_now": r.summary}, fault_family=first.get("fault_family"),
                    suggestion=f"Undo the part of the earlier correction that took away what the {r.check} check needs "
                               f"(put the affected commands back as they were given), and resolve the original finding "
                               f"without it.", needs_rerun=script_changed, analysis_fix=not script_changed))

        if not failing:
            if revised_before:
                return HookDecision.accept(declared_broken=True, fault_family=earlier_family, evidence=evidence,
                                           diagnosis=f"After the correction no check fails ({len(passed)} passed).")
            return HookDecision.accept(declared_broken=False, fault_family="none", evidence=evidence,
                                       diagnosis=f"No check failed ({len(passed)} passed: {', '.join(passed)}).")

        family = earlier_family or next((f for f in failing if not f.symptom), failing[0]).fault_family
        found = _short(failing)
        rerun_ok = shared.rerun_fits(ctx, shared.last_run_seconds(material.log_text))
        fixable = failing if rerun_ok else [f for f in failing if f.analysis_fix or not f.needs_rerun]
        if not ctx.can_revise or not fixable:
            why = "no revision is left" if not ctx.can_revise else "no LAMMPS run (or not enough time for one) is left"
            return HookDecision.accept(declared_broken=True, fault_family=family, evidence=evidence,
                                       diagnosis=f"{found} Not corrected: {why}.")

        by_name = {c.name: c for c in self.checks}
        must_change_script = rerun_ok and all(f.needs_rerun and not f.analysis_fix for f in fixable)
        analysis_only = all(f.analysis_only for f in fixable)
        # Files the findings do not concern are left as they are: an edit to analyze.py offered with the correction
        # of a script fault is dropped (and the other way round), not allowed to sink the whole reply.
        script_only = not any(f.analysis_fix or by_name[f.check].group == "extraction" for f in fixable)
        leave_out = (shared.ANALYZE_NAME,) if script_only else ((shared.SCRIPT_NAME,) if analysis_only else ())

        def recheck(files: dict[str, str]) -> list[str]:
            problems = []
            if analysis_only and shared.SCRIPT_NAME in files:
                return ["in.lammps must not be changed for these findings: the file analyze.py reads already holds the "
                        "right data. Give analyze.py only."]
            if shared.SCRIPT_NAME in files:
                new_script = lammps_script.parse(files[shared.SCRIPT_NAME])
                # nothing the findings do not concern may change, and the integrator lines must be ones LAMMPS accepts
                problems += scope_problems(material.script, new_script, [f.check for f in fixable])
                # what the statement fixes outright (the lengths of the stages, the timestep) stays as stated,
                # whatever the finding: a correction that reaches the result by another simulation is none
                try:
                    problems += statement_fixed_problems(ctx.statement, targets, new_script)
                except Exception:  # noqa: BLE001 - a reader that trips on a statement must not stop the round
                    pass
                problems += integrator_syntax_problems(new_script)          # also the form of every fix and compute
                # A finding that only measures a deviation is presented as the probable effect of a finding that
                # names a cause (see _findings_text); it then does not put its own demand on the correction either.
                # The next round shows whether it remains, and it is corrected then if it does. (vG1)
                has_cause = any(not f.symptom for f in fixable)
                for f in fixable:
                    if f.symptom and has_cause:
                        continue
                    try:
                        problems += by_name[f.check].recheck_script(new_script, targets, f)
                    except Exception:  # noqa: BLE001
                        pass
            elif must_change_script:
                problems.append("the findings need a change to in.lammps, and the reply does not change it")
            if shared.ANALYZE_NAME in files and shared.SCRIPT_NAME not in files:
                # the outputs stay as they are, so the new analysis can be tried on them now
                tmp, analysis = probe.run_candidate(material.workdir, files[shared.ANALYZE_NAME])
                try:
                    if analysis["status"] != "ok":
                        problems.append("the corrected analyze.py does not give a value on this run's files: "
                                        + str(analysis.get("stderr_tail"))[:700])
                    else:
                        trial = dataclasses.replace(material, analysis=analysis, analysis_source=files[shared.ANALYZE_NAME],
                                                    workdir=tmp)
                        # every check that judges the analysis, not only the ones that failed before
                        for check in self.checks:
                            if check.group == "extraction" or any(f.check == check.name and f.analysis_fix for f in fixable):
                                r = check.run(trial, targets)
                                if r.verdict == FAIL:
                                    problems.append(f"with the corrected analyze.py the {check.name} check fails: {r.summary[:500]}")
                except Exception:  # noqa: BLE001
                    pass
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
            return problems

        # Findings about the analysis cannot be resolved without seeing what it reads: the files' own headers and rows.
        if any(f.analysis_fix or by_name[f.check].group == "extraction" for f in fixable):
            material_text = ("### LAMMPS log (log.lammps; long tables of numbers are shortened)\n\n```\n"
                             + shared.log_excerpt(material.log_text) + "\n```\n\n### Other files the run wrote\n\n```\n"
                             + shared.output_files_excerpt(material.workdir, ctx.given_dir) + "\n```")
        else:
            material_text = "(not shown: the findings concern the script)"
        limits = (f"LAMMPS runs left: {max(0, ctx.run_budget - ctx.runs_used)}. Corrections left: "
                  f"{max(0, ctx.max_revisions - ctx.revisions_done)}."
                  + ("" if rerun_ok else " No LAMMPS run can be made now, so only analyze.py can be changed: resolve "
                                         "what can be resolved there."))
        result = shared.exchange(
            ctx, shared.prompt("d1_repair_system.txt"),
            shared.prompt("d1_repair_user.txt", statement=ctx.statement, metric_name=ctx.metric_name,
                          metric_units=ctx.metric_units or "(none given)", script=material.script_text,
                          analysis_source=material.analysis_source, findings=_findings_text(fixable),
                          earlier=_earlier_text(ctx), limits=limits, outputs=material_text,
                          syntax=shared.syntax_reference(),
                          file_rules=shared.prompt("shared_file_rules.txt")),
            purpose="d1_repair", script=material.script_text, analysis_source=material.analysis_source,
            rerun_allowed=rerun_ok, needs_verdict=False, extra_validator=recheck, leave_out=leave_out)
        evidence["model_requests"] += result.requests
        if result.reply is not None and result.reply.left_out:
            evidence["edits_left_out"] = sorted(set(result.reply.left_out))
        if not result.files:
            evidence["repair_problems"] = result.problems
            return HookDecision.accept(declared_broken=True, fault_family=family, evidence=evidence,
                                       diagnosis=f"{found} Not corrected: no usable correction was produced "
                                                 f"({'; '.join(result.problems)[:600]}).")
        current = {shared.SCRIPT_NAME: material.script_text, shared.ANALYZE_NAME: material.analysis_source}
        evidence["diff"] = {n: shared.diff(current[n], t, n) for n, t in result.files.items()}
        evidence["new_numeric_literals"] = {n: sorted(shared.numeric_literals(t) - shared.numeric_literals(current[n]))[:40]
                                            for n, t in result.files.items()}
        changed = (result.reply.diagnosis if result.reply else "") or "files revised"
        return HookDecision.revise(files=result.files, declared_broken=True, fault_family=family, evidence=evidence,
                                   diagnosis=f"{found} Correction: {changed}")
