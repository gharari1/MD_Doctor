"""The verification hook: the one place where arms B1, B2, D1 and D2 differ.

The harness calls the hook after every LAMMPS run that exits 0, before LammpsAgent's summary step. The hook looks
at the task statement, the script, the log and the outputs, and either accepts the run or asks for another round
with revised files. The harness owns the loop: it writes the revised files, reruns LAMMPS, lets LammpsAgent's own
crash-fix loop handle a revised script that fails, counts runs against the shared budget, and stops after
`max_revisions` revisions. A hook must not run LAMMPS or edit the working directory itself, except through the
helpers on the context. The harness checks the second: it hashes the working directory before and after each
verify() call and records any file changed without being asked for (`hook_side_effects` event; the manifest's
verification.unrequested_changes). LAMMPS runs started any other way still go through the guard and count against
the budget. A hook is ordinary Python in the agent process, so the rest is for code review at gate R3.

To write a hook (in src/md_doctor/, never in harness/):

    from harness.hook import HookContext, HookDecision

    class MyHook:
        name = "my-hook"
        def verify(self, ctx: HookContext) -> HookDecision:
            if looks_fine(ctx):
                return HookDecision.accept(declared_broken=False)
            return HookDecision.revise(files={"in.lammps": new_text}, declared_broken=True,
                                       fault_family="equilibration", diagnosis="averaging starts at step 0")

and export it by arm name from src/md_doctor/hooks.py:

    def get_hook(name: str):          # name is "B2", "D1" or "D2"
        ...return an object with .verify(ctx)

The harness loads `md_doctor.hooks.get_hook(arm)` for arms B2, D1 and D2 and its own NoOpHook for B1. Any other
hook can be run with `--hook package.module:attribute` (a class, a factory function or an instance).

A hook that wants a JSON reply from the model asks for it explicitly; nothing else in its requests is changed:

    from harness.replies import parse_json_reply
    reply = ctx.llm.with_json(schema).invoke(messages)    # schema: a JSON Schema dict, or None for any object
    data = parse_json_reply(reply.content, schema)        # tolerant read; raises ValueError

with_json asks the server for constrained output where the configuration says so (`replies.json` "schema") and
repairs the reply text when needed (harness/replies.py); an unreadable reply is retried like an empty one.
"""
from __future__ import annotations

import dataclasses
import importlib
import os
import sys
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Mapping, Protocol, runtime_checkable

from .settings import FAULT_FAMILIES, SRC_DIR
from .task import ANALYZE_NAME, SCRIPT_NAME


@dataclasses.dataclass(frozen=True)
class LammpsRun:
    """One LAMMPS run as the harness saw it."""

    number: int                 # 1 is the first run of the task (the given script, verbatim)
    returncode: int
    stdout: str
    stderr: str
    script: str                 # the input script that was run


@dataclasses.dataclass(frozen=True)
class HookContext:
    """What a hook receives. Everything is read-only; change files by returning HookDecision.revise(files=...)."""

    statement: str                      # the scientific intent, as written in task.json
    metric_name: str
    metric_units: str
    workdir: Path                       # the sandbox: in.lammps, analyze.py, log.lammps and every output file
    given_dir: Path                     # an untouched copy of the task's public files, for comparison
    round: int                          # 1 for the first call in a task, then 2, 3, ...
    revisions_done: int                 # revisions already applied in this task
    max_revisions: int
    can_revise: bool                    # False on the last call: a revise decision would not be applied
    runs_used: int                      # LAMMPS runs so far in this task (crash-fix reruns included)
    run_budget: int
    can_rerun: bool                     # False when the run budget is used up (analysis-only revisions still work);
                                        # rechecked after verify() returns, so diagnostic runs made inside it count
    lammps_timeout_s: int               # wall-clock limit of every LAMMPS run, diagnostic runs included
    last_run: LammpsRun                 # the successful run being verified
    run_history: tuple[LammpsRun, ...]  # every run of the task so far, oldest first (failed ones included)
    previous: tuple["HookDecision", ...]  # this hook's decisions in earlier rounds
    analysis: dict                      # result of running the current analyze.py on the current outputs:
                                        # {"status": "ok"|..., "value": float|None, "name", "units", "extra", ...}
    llm: Any                            # the run's chat model (LangChain BaseChatModel); its tokens are logged.
                                        # Replies are taken as they come, except that an empty reply is retried;
                                        # for a JSON reply use llm.with_json(schema) (see below)
    seed: int | None
    # Added 2026-11-27 (after the fields above, with defaults, so code that builds a context still works):
    revision_files: Mapping[str, str] = dataclasses.field(default_factory=lambda: MappingProxyType({}))
                                        # the files this hook's last APPLIED revision wrote (name -> text); empty
                                        # before the first applied revision
    crash_fixes_since_revision: int = 0  # LammpsAgent crash-fix rewrites of in.lammps since that revision: when > 0,
                                        # the run being verified is the crash-fix loop's script, not the hook's
    _deadline: float = dataclasses.field(repr=False, default=0.0)
    _run_analysis: Callable[[], dict] = dataclasses.field(repr=False, default=None)
    _run_extra: Callable[..., dict] = dataclasses.field(repr=False, default=None)
    _log: Callable[..., None] = dataclasses.field(repr=False, default=None)

    @property
    def script_from_crash_fix(self) -> bool:
        """True when the run being verified did not run the script this hook last wrote: the hook's in.lammps
        crashed LAMMPS and LammpsAgent's crash-fix loop rewrote it (compare `script` with
        `revision_files["in.lammps"]`). After a revision the crash-fix prompt adapts the hook's script, not the
        given one (harness/agent.py, difference 5)."""
        return self.crash_fixes_since_revision > 0

    @property
    def seconds_left(self) -> float:
        """Seconds until the task's wall-clock limit, now. Model requests, LAMMPS runs and the hook's own work all
        count against it; at the limit the harness stops the agent and reports whatever is in the working
        directory, with exit_status task_timeout."""
        import time

        return max(0.0, self._deadline - time.time())

    # -- convenience readers ---------------------------------------------------------------------------------
    @property
    def script(self) -> str:
        """The current in.lammps (the one whose run is being verified)."""
        return (self.workdir / SCRIPT_NAME).read_text()

    @property
    def given_script(self) -> str:
        return (self.given_dir / SCRIPT_NAME).read_text()

    @property
    def analysis_source(self) -> str | None:
        p = self.workdir / ANALYZE_NAME
        return p.read_text() if p.is_file() else None

    @property
    def log_text(self) -> str:
        p = self.workdir / "log.lammps"
        return p.read_text(errors="replace") if p.is_file() else ""

    # -- the two things a hook may do besides deciding -------------------------------------------------------
    def run_analysis(self) -> dict:
        """Run the current analyze.py again on the current outputs. Free: not counted against any budget."""
        return self._run_analysis()

    def run_extra_lammps(self, script_text: str, label: str, copy_files=()) -> dict:
        """Run a diagnostic LAMMPS script in a scratch directory, workdir/_mddr_extra/<label>.

        The scratch directory gets the script (as in.lammps), the task's support files (data and potential files,
        as they are now in the working directory), and the files named in `copy_files` (paths relative to the
        working directory, for example a restart file the main run wrote). Nothing else: not log.lammps, not the
        main run's other outputs. The run is charged to the shared run budget and has the same wall-clock limit as
        any other run (lammps_timeout_s). Returns {"returncode", "stdout", "stderr", "dir", "refused"}; refused is
        True when the budget is used up. The task's own working directory and outputs are not touched.
        """
        return self._run_extra(script_text, label, tuple(copy_files))

    def log(self, kind: str, **data) -> None:
        """Write a `hook_event` to the run's event log (for check verdicts, timings, anything worth keeping)."""
        self._log(kind, **data)


@dataclasses.dataclass(frozen=True)
class HookDecision:
    """What a hook returns."""

    action: str                                   # "accept" or "revise"
    files: dict[str, str] = dataclasses.field(default_factory=dict)   # relative path -> complete new text
    rerun: bool | None = None                     # None: rerun LAMMPS unless only analyze.py changed
    declared_broken: bool | None = None           # does the hook say the task as given was wrong?
    fault_family: str | None = None               # one of harness.settings.FAULT_FAMILIES
    diagnosis: str = ""                           # free text: what is wrong and what was changed
    evidence: dict = dataclasses.field(default_factory=dict)   # JSON-serialisable detail, kept in the event log

    @classmethod
    def accept(cls, **kw) -> "HookDecision":
        return cls(action="accept", **kw)

    @classmethod
    def revise(cls, files: dict[str, str], **kw) -> "HookDecision":
        return cls(action="revise", files=dict(files), **kw)

    def needs_rerun(self) -> bool:
        if self.rerun is not None:
            return bool(self.rerun)
        return any(name != ANALYZE_NAME for name in self.files)

    def problems(self) -> list[str]:
        """Reasons this decision cannot be used as it is (empty when it is fine)."""
        out = []
        if self.action not in ("accept", "revise"):
            out.append(f"action must be 'accept' or 'revise', not {self.action!r}")
        if self.action == "revise" and not self.files:
            out.append("a revise decision must carry at least one file")
        if self.action == "accept" and self.files:
            out.append("an accept decision must not carry files")
        for name, text in self.files.items():
            p = Path(name)
            if p.is_absolute() or ".." in p.parts or not name or name.startswith("_mddr"):
                out.append(f"file name {name!r} must be a plain relative path inside the working directory")
            if not isinstance(text, str):
                out.append(f"content of {name!r} must be text")
        if self.fault_family is not None and self.fault_family not in FAULT_FAMILIES:
            out.append(f"fault_family {self.fault_family!r} is not one of {FAULT_FAMILIES}")
        return out

    def public(self) -> dict:
        return {"action": self.action, "files": sorted(self.files), "rerun": self.needs_rerun() if self.action == "revise" else False,
                "declared_broken": self.declared_broken, "fault_family": self.fault_family,
                "diagnosis": self.diagnosis, "evidence": self.evidence}


@runtime_checkable
class VerificationHook(Protocol):
    def verify(self, ctx: HookContext) -> HookDecision: ...


class NoOpHook:
    """Arm B1: no verification. Accepts every successful run and says nothing about the task."""

    name = "noop"

    def verify(self, ctx: HookContext) -> HookDecision:
        return HookDecision.accept()


# Which hook each arm uses. B1 is the harness's own no-op; the others come from the implementer's package.
ARM_HOOKS = {"B1": "harness.hook:NoOpHook", "B2": "md_doctor.hooks:get_hook", "D1": "md_doctor.hooks:get_hook",
             "D2": "md_doctor.hooks:get_hook"}


def load_hook(spec: str, arm: str | None = None) -> VerificationHook:
    """Load a hook from "package.module:attribute".

    The attribute may be an instance with .verify, a class (instantiated with no arguments), or a factory. A
    factory named get_hook is called with the arm name (that is how md_doctor.hooks serves B2, D1 and D2); any
    other callable is called with no arguments.
    """
    if str(SRC_DIR) not in sys.path:
        sys.path.insert(0, str(SRC_DIR))
    # A hook module may also sit in the working directory (`--hook mymodule:MyHook` with mymodule.py in the task
    # folder). The working directory goes LAST, so a task file can never shadow a module the worker imports.
    cwd = os.getcwd()
    if cwd not in sys.path:
        sys.path.append(cwd)
    if ":" not in spec:
        raise ValueError(f"hook spec {spec!r} must look like 'package.module:attribute'")
    module_name, attr = spec.split(":", 1)
    obj = getattr(importlib.import_module(module_name), attr)
    if isinstance(obj, type):
        obj = obj()
    elif callable(obj) and not hasattr(obj, "verify"):
        obj = obj(arm) if attr == "get_hook" else obj()
    if not hasattr(obj, "verify"):
        raise TypeError(f"hook {spec!r} has no verify(ctx) method")
    return obj


def hook_spec_for(arm: str, override: str | None = None) -> str:
    if override:
        return override
    if arm not in ARM_HOOKS:
        raise ValueError(f"arm {arm} has no verification hook")
    return ARM_HOOKS[arm]


def summarize_decisions(decisions: list[HookDecision]) -> dict:
    """The agent's statement about the task, from its decisions: the latest decision that sets a field wins."""
    out: dict[str, Any] = {"declared_broken": None, "fault_family": None, "diagnosis": ""}
    texts = []
    for d in decisions:
        if d.declared_broken is not None:
            out["declared_broken"] = d.declared_broken
        if d.fault_family is not None:
            out["fault_family"] = d.fault_family
        if d.diagnosis:
            texts.append(d.diagnosis.strip())
    out["diagnosis"] = "\n\n".join(texts)
    return out
