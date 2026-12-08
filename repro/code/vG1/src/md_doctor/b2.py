"""Arm B2: the generic re-check. The control for D1.

Each round (one call of verify, after a LAMMPS run that exited 0) is one model request: the model is shown the
statement, the input script, the analysis script, the log, the files the run wrote and what analyze.py printed,
and is asked whether the result is right and, if not, for corrected files. The verdict and the fault family are
the model's.

It shares with D1 (module shared): the model object, the time reserve, the reply layout (edits of the current
files), the reference text on LAMMPS syntax, the guards on a revision, the single re-ask for an unusable reply, the
note that a revision was rewritten by the crash-fix step, and the rendering of the raw material. It does not get: the conditions
extracted from the statement, any check result or computed evidence, any physics checklist or domain guidance, and
the re-examination of a corrected script before it is run. See README.md in this folder.
"""
from __future__ import annotations

from harness.hook import HookContext, HookDecision

from . import shared


def _earlier_rounds(ctx) -> str:
    if not ctx.previous:
        return "(this is the first review of this task)"
    out = []
    for i, d in enumerate(ctx.previous, 1):
        changed = ", ".join(sorted(d.files)) if d.files else "nothing"
        out.append(f"Round {i}: changed {changed}. {d.diagnosis or ''}".strip())
    note = shared.crash_fix_note(ctx)
    return "\n".join(out + ([note] if note else []))


class GenericRecheck:
    name = "generic-recheck-b2"

    def verify(self, ctx: HookContext) -> HookDecision:
        revised_before = any(d.action == "revise" for d in ctx.previous)
        earlier_family = next((d.fault_family for d in reversed(ctx.previous) if d.fault_family not in (None, "none")), None)
        evidence: dict = {"arm": "B2", "model_requests": 0}
        if not ctx.can_revise:
            # Nothing can change any more, so a request would only cost time. Keep what was said before.
            evidence["note"] = "last call: no revision is left, no request made"
            return HookDecision.accept(declared_broken=True if revised_before else None, fault_family=earlier_family,
                                       evidence=evidence)

        script, analysis_source, log_text = ctx.script, ctx.analysis_source or "", ctx.log_text
        rerun_ok = shared.rerun_fits(ctx, shared.last_run_seconds(log_text))
        budget = (f"LAMMPS runs left: {max(0, ctx.run_budget - ctx.runs_used)}. Revisions left: "
                  f"{max(0, ctx.max_revisions - ctx.revisions_done)}."
                  + ("" if rerun_ok else " No LAMMPS run can be made now, so only analyze.py can be changed."))
        user = shared.prompt(
            "b2_user.txt", statement=ctx.statement, metric_name=ctx.metric_name,
            metric_units=ctx.metric_units or "(none given)", script=script, analysis_source=analysis_source,
            log=shared.log_excerpt(log_text), output_files=shared.output_files_excerpt(ctx.workdir, ctx.given_dir),
            analysis=shared.analysis_report(ctx.analysis), earlier=_earlier_rounds(ctx), budget=budget,
            syntax=shared.syntax_reference(), file_rules=shared.prompt("shared_file_rules.txt"))
        result = shared.exchange(ctx, shared.prompt("b2_system.txt"), user, purpose="b2_review", script=script,
                                 analysis_source=analysis_source, rerun_allowed=rerun_ok, needs_verdict=True)
        evidence["model_requests"] = result.requests
        reply = result.reply
        if reply is None or reply.verdict is None:
            evidence["note"] = "no usable reply from the model"
            evidence["problems"] = result.problems
            return HookDecision.accept(declared_broken=True if revised_before else None, fault_family=earlier_family,
                                       evidence=evidence)
        if reply.verdict == "correct":
            if revised_before:
                return HookDecision.accept(declared_broken=True, fault_family=earlier_family, evidence=evidence,
                                           diagnosis="After the correction the review finds the result right: " + reply.diagnosis)
            return HookDecision.accept(declared_broken=False, fault_family="none", evidence=evidence,
                                       diagnosis=reply.diagnosis)
        family = reply.fault_family if reply.fault_family not in (None, "none") else earlier_family
        if not result.files:
            evidence["problems"] = result.problems
            return HookDecision.accept(declared_broken=True, fault_family=family, evidence=evidence,
                                       diagnosis=f"{reply.diagnosis} Not corrected: no usable correction was produced "
                                                 f"({'; '.join(result.problems)}).")
        current = {shared.SCRIPT_NAME: script, shared.ANALYZE_NAME: analysis_source}
        evidence["diff"] = {n: shared.diff(current[n], t, n) for n, t in result.files.items()}
        evidence["new_numeric_literals"] = {n: sorted(shared.numeric_literals(t) - shared.numeric_literals(current[n]))[:40]
                                            for n, t in result.files.items()}
        return HookDecision.revise(files=result.files, declared_broken=True, fault_family=family, evidence=evidence,
                                   diagnosis=reply.diagnosis or "files revised")
