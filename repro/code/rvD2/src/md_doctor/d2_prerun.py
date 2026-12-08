"""Arm D2: D1's script checks before the first LAMMPS run, then D1.

After a LAMMPS run D2 is D1: `verify` is MDDoctorFixed.verify, inherited and not touched. What D2 adds is `precheck`,
which the agent calls once, on the script that is about to be run for the first time (tools/rvD2: after B0's
rewrite, before the first run). The aim is that no LAMMPS run is spent on a script D1 can already see is wrong.

What `precheck` does:

  1. It reads the statement's conditions, as D1 does in its first round (the same request; D1 then finds them in
     the earlier decision and does not ask again).
  2. It finds out which checks can be made before a run. That is not a list. Every check of D1 is run on the
     material as it is before a run (the statement, the metric's name and units, the script, analyze.py as given,
     the given files; an empty log, no analysis result, no diagnostic run), and what it reads is recorded. A check
     is made before the run when, on this script, it read nothing that a run produces and asked for no diagnostic
     run. Because it read none of it, it returns after the run what it returns now: a finding made here is one D1
     would make in its first round on the same script.
  3. A finding that a change of analyze.py alone could resolve, and every finding of the checks that judge the
     analysis, wait for the round after the run: a corrected analysis can only be tried on a run's files.
  4. The checks that are left are handed to D1's own `verify` (MDDoctorFixed.verify, called as it is, with those
     checks in place of all of them). So the correction is D1's in every respect: the same request, the same
     findings text, the same rules for what a correction may change, the same look at the corrected script before
     it is accepted, the same reply handling.

`precheck` returns a HookDecision like `verify`. The agent applies a revision the way the harness applies one after
a run, counts it as one of the task's revisions, and keeps the decision with the others, so the rounds after the
run see it as an earlier round: nothing is asked twice, and a correction made here is confirmed or not by the
checks on the run that follows.

No LAMMPS run is made here, whatever a check asks for.

Two things the agent may do early, to hide waiting time. Neither changes what is asked or what is run:

  * `read_conditions` is the request of step 1 on its own. The agent may make it while the script is still being
    written (the request does not show the script) and hand the result to `precheck`, which then asks nothing.
  * `diagnostic_before_run` says which diagnostic LAMMPS run D1 will ask for in its first round after the run of a
    script, as far as that can be told before the run: what the checks want from one on the material as it is
    before a run, built into a script by D1's own builder (diagnostics.instrument). The agent may make that run
    beside the first run and give D1 its result when D1 asks for exactly that run. This module makes no run.

What this arm gives up, and where a false alarm can pass, is in README.md ("Arm D2").
"""
from __future__ import annotations

import dataclasses

from harness.hook import HookContext, HookDecision

from . import diagnostics, lammps_log, lammps_script, spec
from .checks import FAIL, Material
from .d1 import MDDoctorFixed

# What there is before any LAMMPS run, by the names the checks read it under (checks/base.py, Material): the
# statement and the metric, the script and what is derived from the script alone, analyze.py's source, the folder of
# the given files. Every other name is a run's: the log, the analysis result, the files in the working directory,
# the tables and series read from them, the probe, the diagnostic run.
BEFORE_A_RUN = frozenset({"statement", "metric_name", "metric_units", "script_text", "script", "analysis_source",
                          "given_dir", "kind", "fixes", "fix_for"})
NOT_RUN = {"status": "not_run", "value": None}
PREFIX = "Before the first LAMMPS run (checks that read only the statement and the script): "
DIAGNOSTIC_LABEL = "diagnostic"      # the label D1 gives its diagnostic run (checks/base.py, Material.diagnose)


def _refuse(*args, **kwargs) -> dict:
    """In place of the extra LAMMPS run: nothing is run before the first run."""
    return {"returncode": None, "stdout": "", "stderr": "", "dir": None, "refused": True}


def material_before_a_run(ctx) -> Material:
    """The material as it is before a run, whatever is lying in the working directory."""
    script_text = ctx.script
    return Material(statement=ctx.statement, metric_name=ctx.metric_name, metric_units=ctx.metric_units,
                    script_text=script_text, script=lammps_script.parse(script_text),
                    analysis_source=ctx.analysis_source or "", log_text="", log=lammps_log.parse(""),
                    analysis=dict(NOT_RUN), workdir=ctx.workdir, given_dir=ctx.given_dir)


def watched(material: Material, reads: set) -> Material:
    """The same material, with every name read from it added to `reads`."""

    class Watched(Material):
        def __getattribute__(self, name):
            if not (name.startswith("__") and name.endswith("__")):
                reads.add(name)
            return object.__getattribute__(self, name)

    return Watched(**{f.name: getattr(material, f.name) for f in dataclasses.fields(material)})


def what_each_check_reads(checks, material: Material, targets: dict) -> list[dict]:
    """One row per check, in the library's order: its verdict on the material as it is before a run, what it read
    beyond what there is before a run, what it wanted from a diagnostic run, and from those whether it is made
    before the run ("before_run") or waits for the round after it ("waits", with the reason)."""
    reads: set = set()
    m = watched(material, reads)
    rows = []
    for check in checks:
        reads.clear()
        error = None
        try:
            wants = sorted(check.wants(m, targets))
        except Exception as exc:  # noqa: BLE001 - a check that cannot say what it wants is not made here
            wants, error = [], f"{type(exc).__name__}: {exc}"[:200]
        try:
            r = check.run(m, targets)
        except Exception as exc:  # noqa: BLE001 - nor one that cannot run
            r, error = None, f"{type(exc).__name__}: {exc}"[:200]
        beyond = sorted(reads - BEFORE_A_RUN)
        row = {"check": check.name, "verdict": r.verdict if r is not None else None, "reads_of_a_run": beyond,
               "wants": wants, "before_run": False, "waits": None}
        if error:
            row["waits"] = f"it could not be run before a run ({error})"
        elif beyond or wants:
            row["waits"] = "it reads what a run produces"
        elif r.verdict == FAIL and (r.analysis_fix or r.analysis_only or check.group == "extraction"):
            row["waits"] = "its finding can be resolved in analyze.py, which can only be tried on a run's files"
        else:
            row["before_run"] = True
        rows.append(row)
    return rows


class MDDoctorPreRun(MDDoctorFixed):
    """D1 after every run (verify, inherited unchanged), and D1's script checks before the first one (precheck)."""

    name = "md-doctor-d2-prerun-vG1"

    def read_conditions(self, ctx: HookContext) -> tuple[dict | None, int]:
        """The statement's conditions, read as D1 reads them: (the conditions, model requests made)."""
        return spec.read_targets(dataclasses.replace(ctx, _run_extra=_refuse))

    def diagnostic_before_run(self, ctx: HookContext, targets) -> dict | None:
        """The diagnostic run the checks want for the script in ctx, as far as it can be told before a run:
        {"script", "label", "copy_files", "wanted"}, or None when none is wanted or none can be built."""
        if not isinstance(targets, dict):
            return None
        material = material_before_a_run(ctx)
        wanted: set[str] = set()
        for check in self.checks:                           # as D1 collects them (d1.py)
            try:
                wanted |= check.wants(material, targets)
            except Exception:  # noqa: BLE001
                pass
        text = diagnostics.instrument(material.script, wanted) if wanted else None
        if text is None:
            return None
        return {"script": text, "label": DIAGNOSTIC_LABEL, "copy_files": (), "wanted": sorted(wanted)}

    def precheck(self, ctx: HookContext, conditions: tuple[dict | None, int] | None = None) -> HookDecision:
        """`conditions`: what read_conditions returned, when the agent has made that request already."""
        ctx = dataclasses.replace(ctx, _run_extra=_refuse)
        targets, spec_requests = self.read_conditions(ctx) if conditions is None else conditions
        if targets is None:
            # as in D1: without the statement's conditions no check can be made, and nothing is said about the task
            return HookDecision.accept(evidence={"arm": "D2", "stage": "before_run", "targets": None,
                                                 "model_requests": spec_requests,
                                                 "note": "the statement's conditions could not be read; no check was run"})
        rows = what_each_check_reads(self.checks, material_before_a_run(ctx), targets)
        names = {row["check"] for row in rows if row["before_run"]}
        ctx.log("before_run", made=sorted(names), waiting=[row["check"] for row in rows if not row["before_run"]])

        # D1's own round, on the checks that can be made now. The conditions are handed over as an earlier round
        # would hand them, so that they are not asked for a second time.
        inner = MDDoctorFixed()
        inner.checks = tuple(c for c in self.checks if c.name in names)
        carrier = HookDecision.accept(evidence={"targets": targets})
        d = MDDoctorFixed.verify(inner, dataclasses.replace(ctx, previous=(*ctx.previous, carrier), analysis=dict(NOT_RUN)))

        evidence = dict(d.evidence)
        evidence.update(arm="D2", stage="before_run", before_run=rows,
                        model_requests=int(evidence.get("model_requests") or 0) + spec_requests)
        return dataclasses.replace(d, evidence=evidence, diagnosis=PREFIX + d.diagnosis if d.diagnosis else "")
