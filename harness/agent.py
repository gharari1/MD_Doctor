"""The agents the harness runs: unmodified LammpsAgent (arm B0) and LammpsAgent with the verbatim entry point
and the verification hook (arms B1, B2, D1, D2).

Differences of HookedLammpsAgent from the pinned upstream LammpsAgent (ursa-ai 0.18.0), all in this file:

  1. `_load_given_script` replaces `_author`: the given in.lammps is run exactly as provided, not rewritten.
  2. `_verify` is a new node between a LAMMPS run that exits 0 and `_post_run` (then the summary step).
  3. `_route_run` adds one condition: no crash-fix rerun once the shared run budget is used up.
  4. The nodes that search the NIST potential repository are not added to the graph (they are unreachable in
     every arm anyway, because the harness always passes the user-potential arguments).
  5. After the hook revises in.lammps, the state's `template` becomes the hook's script, so that upstream's crash-fix
     prompt ("adapt the template") points at the revised script rather than back at the given one. Before any
     revision the template is the given script, as in B0. B1 never revises, so this changes nothing there.

Every other node (`_entry_router`, `_create_user_potential_wrapper`, `_run_lammps`, `_fix`, `_post_run`,
`_summarize`) is upstream code, called unchanged. Timeouts and run counting are not in the agent at all: they
live in the guard that `mpirun_cmd` points to (harness/guard.py), which is the same for B0.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from types import MappingProxyType
from typing import Any

from langgraph.graph import END
from ursa.agents.lammps_agent import LammpsAgent, LammpsState

from .events import send_result
from .hook import HookContext, HookDecision, LammpsRun, summarize_decisions
from .report import run_analysis
from .settings import canonical, sha256_text
from .task import SCRIPT_NAME, Task, agent_task_text, potential_hint

EXTRA_DIR = "_mddr_extra"


class HookedState(LammpsState, total=False):
    verify_round: int
    verify_revisions: int
    verify_next: str            # "accept", "rerun" or "reverify": where the graph goes after _verify


def agent_kwargs(task: Task, spec: dict) -> dict:
    """Constructor arguments shared by every LammpsAgent arm (B0 included)."""
    pair_style, pair_coeff = potential_hint(task)
    s = spec["settings"]
    return dict(
        potential_files=[],                       # with pair_style and pair_coeff: no NIST search (README, Potentials)
        pair_style=pair_style,
        pair_coeff=pair_coeff,
        max_fix_attempts=s["run_budget"] - 1,     # first run + fixes <= run budget
        mpi_procs=s["mpi_procs"],
        workspace=spec["workdir"],
        lammps_cmd="lmp",                         # the guard's name on PATH; the guard substitutes the real one
        mpirun_cmd=spec["guard_mpirun"],          # the guard: timeout, run budget, run log
        tiktoken_model=spec["model"].get("tiktoken_model", "gpt-4o"),
        summarize_results=s["summarize"],
        metrics_dir=spec["ursa_metrics_dir"],     # keep URSA's own telemetry out of the working directory
    )


def agent_inputs(task: Task) -> dict:
    """The invocation dict, the same in every LammpsAgent arm: the statement as `simulation_task` and the given
    script as `template`. B0 rewrites the template; the hooked arms run the file itself and keep the template
    only as context for LammpsAgent's crash-fix prompt."""
    return {
        "simulation_task": agent_task_text(task),
        "elements": list(task.elements),
        "template": (task.dir / SCRIPT_NAME).read_text(),
    }


# The attributes of a constructed LammpsAgent that decide what it does. agent_config() reads them from the live
# object, so the parity self-check compares what was actually built, not what the code intends.
AGENT_ATTRS = ("user_potential_files", "user_pair_style", "user_pair_coeff", "use_user_potential", "max_potentials",
               "max_fix_attempts", "find_potential_only", "data_file", "data_max_lines", "ngpus", "mpi_procs",
               "lammps_cmd", "mpirun_cmd", "tiktoken_model", "max_tokens", "summarize_results", "pair_styles",
               "workspace")


def agent_config(agent: LammpsAgent, inputs: dict, llm) -> dict:
    """A record of the constructed agent: its settings, the model it holds, and its inputs. Equal across arms that
    differ only in the hook. The graph's node list is reported separately, because B0's graph differs by design."""
    fields = {a: getattr(agent, a, None) for a in AGENT_ATTRS}
    fields["workspace"] = "<run working directory>"          # differs per run by construction
    fields["mpirun_cmd"] = Path(str(fields["mpirun_cmd"])).name
    model = {k: getattr(llm, k, None) for k in ("model_name", "model", "temperature", "top_p", "presence_penalty",
                                                  "frequency_penalty", "max_tokens", "seed", "max_retries",
                                                  "request_timeout", "extra_body", "mddr_policy")}
    model["class"] = type(llm).__name__
    model["base_url"] = str(getattr(llm, "openai_api_base", None) or getattr(llm, "anthropic_api_url", None))
    record = {"fields": fields, "model": model,
              "inputs_sha256": {k: sha256_text(canonical(v)) for k, v in inputs.items()},
              "class": type(agent).__name__}
    record["hash"] = sha256_text(canonical({k: record[k] for k in ("fields", "model", "inputs_sha256")}))
    record["graph_nodes"] = sorted(agent.graph.nodes) if getattr(agent, "graph", None) is not None else None
    return record


def build_b0(llm, task: Task, spec: dict) -> LammpsAgent:
    """Arm B0: the upstream class, unmodified."""
    return LammpsAgent(llm, **agent_kwargs(task, spec))


def _tree_digest(root: Path) -> dict:
    """sha256 of every file in the working directory except diagnostic scratch, by relative path. A link is
    recorded by its target, never read through (R1 re-check 2: a link out of the box made the read fail)."""
    out = {}
    for p in sorted(Path(root).rglob("*")):
        if EXTRA_DIR in p.relative_to(root).parts:
            continue
        if p.is_symlink():
            out[str(p.relative_to(root))] = "link:" + os.readlink(p)
        elif p.is_file():
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for block in iter(lambda: f.read(1 << 20), b""):
                    h.update(block)
            out[str(p.relative_to(root))] = h.hexdigest()
    return out


class HookedLammpsAgent(LammpsAgent):
    """LammpsAgent with the verbatim entry point and the verification hook."""

    state_type = HookedState

    def __init__(self, llm, *, hook, hook_llm, task: Task, spec: dict, events, **kwargs):
        # set before super().__init__: URSA builds the graph at the end of the base constructor
        self.hook = hook
        self.task = task
        self.spec = spec
        self.harness_events = events
        self.decisions: list[HookDecision] = []
        self.hook_errors: list[str] = []
        self.unresolved = False
        self._hook_llm = hook_llm
        self._revision: dict | None = None     # the hook's last applied revision: files, and the crash-fix count then
        super().__init__(llm, **kwargs)

    # -- helpers ----------------------------------------------------------------------------------------------
    @property
    def _settings(self) -> dict:
        return self.spec["settings"]

    def _runs_used(self) -> int:
        return self.harness_events.count("lammps_run")

    def _analysis(self) -> dict:
        return run_analysis(Path(self.workspace), self.spec["python"], self._settings["analysis_timeout_s"],
                            expected_metric=self.task.metric_name)

    def _extra_run(self, script_text: str, label: str, copy_files=()) -> dict:
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in label)[:60] or "run"
        work = Path(self.workspace)
        scratch = work / EXTRA_DIR / safe
        if scratch.exists():
            shutil.rmtree(scratch)
        scratch.mkdir(parents=True)
        for rel in (*self.task.support_files, *copy_files):     # potentials and data files, as they are now
            src = (work / rel).resolve()
            try:
                src.relative_to(work.resolve())
            except ValueError:
                continue                                         # only files inside the working directory
            if src.is_file():
                (scratch / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, scratch / rel)
        (scratch / SCRIPT_NAME).write_text(script_text)
        refused_before = self.harness_events.count("lammps_run_refused")
        proc = subprocess.run([self.mpirun_cmd, "-np", str(self.mpi_procs), self.lammps_cmd, "-in", SCRIPT_NAME],
                              cwd=scratch, capture_output=True, text=True, check=False)
        refused = self.harness_events.count("lammps_run_refused") > refused_before
        return {"returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr, "dir": scratch,
                "refused": refused}

    def _write_diagnosis(self) -> None:
        """Written after every round, so the statement survives a timeout or a run that never succeeds again."""
        summary = summarize_decisions(self.decisions)
        summary.update(source=f"hook:{getattr(self.hook, 'name', type(self.hook).__name__)}",
                       rounds=len(self.decisions), unresolved=self.unresolved,
                       extra_files=sorted({n for d in self.decisions for n in d.files if n not in self.task.files}))
        # sent to run_task on the worker's pipe (R1 re-check 2, finding 4), not written where the run's other
        # processes could replace it; nothing is added to the working directory, so the hooked arms leave no file
        # there that B0 does not
        send_result("diagnosis", diagnosis=summary)

    # -- nodes ------------------------------------------------------------------------------------------------
    def _load_given_script(self, state: HookedState, config=None) -> HookedState:
        """The verbatim entry point: the script on disk is the one the task gave; run it as it is."""
        script = (Path(self.workspace) / SCRIPT_NAME).read_text()
        self.harness_events.write("verbatim_entry", script_chars=len(script))
        return {**state, "input_script": script, "verify_round": 0, "verify_revisions": 0}

    def _route_run(self, state: HookedState, config=None) -> str:
        route = super()._route_run(state, config)
        if route == "need_fix" and self._runs_used() >= self._settings["run_budget"]:
            self.harness_events.write("run_budget_exhausted", where="crash_fix", runs_used=self._runs_used())
            return "done_failed"
        return route

    def _verify(self, state: HookedState, config=None) -> HookedState:
        round_no = state.get("verify_round", 0) + 1
        revisions = state.get("verify_revisions", 0)
        s = self._settings
        runs_used = self._runs_used()
        can_revise = revisions < s["max_revisions"]
        can_rerun = can_revise and runs_used < s["run_budget"]
        history = tuple(
            LammpsRun(number=i + 1, returncode=h.get("returncode"), stdout=h.get("stdout") or "",
                      stderr=h.get("stderr") or "", script=h.get("input_script") or "")
            for i, h in enumerate(state.get("run_history", []))
        )
        last = history[-1] if history else LammpsRun(0, state.get("run_returncode", 0), state.get("run_stdout", ""),
                                                      state.get("run_stderr", ""), state.get("input_script", ""))
        analysis = self._analysis()
        work = Path(self.workspace)
        # Did LammpsAgent's crash-fix loop rewrite the script after the hook's last revision? (upstream's _fix
        # increments fix_attempts each time it rewrites in.lammps)
        rev = self._revision
        fixes_since = max(0, int(state.get("fix_attempts", 0) or 0) - rev["fix_attempts"]) if rev else 0
        ctx = HookContext(
            statement=self.task.statement, metric_name=self.task.metric_name,
            metric_units=self.task.metric_units, workdir=work, given_dir=Path(self.spec["given_dir"]),
            round=round_no, revisions_done=revisions, max_revisions=s["max_revisions"], can_revise=can_revise,
            runs_used=runs_used, run_budget=s["run_budget"], can_rerun=can_rerun,
            lammps_timeout_s=s["lammps_timeout_s"], last_run=last, run_history=history,
            previous=tuple(self.decisions), analysis=analysis, llm=self._hook_llm, seed=self.spec.get("seed"),
            revision_files=MappingProxyType(dict(rev["files"])) if rev else MappingProxyType({}),
            crash_fixes_since_revision=fixes_since,
            _deadline=float(self.spec.get("deadline") or 0.0),
            _run_analysis=self._analysis, _run_extra=self._extra_run,
            _log=lambda kind, **data: self.harness_events.write("hook_event", kind=kind, round=round_no, **data),
        )
        before = _tree_digest(work)
        self.harness_events.write("verify_start", round=round_no, runs_used=runs_used)
        t0 = time.time()
        try:
            decision = self.hook.verify(ctx)
            if not isinstance(decision, HookDecision):
                raise TypeError(f"hook returned {type(decision).__name__}, not HookDecision")
            problems = decision.problems()
            if problems:
                raise ValueError("; ".join(problems))
        except Exception as exc:  # noqa: BLE001 - a hook that fails must not take the run down with it
            msg = f"{type(exc).__name__}: {exc}"
            self.hook_errors.append(msg)
            decision = HookDecision.accept(evidence={"hook_error": msg[:2000]})
        hook_seconds = round(time.time() - t0, 3)

        # Files the hook changed in the working directory without asking (the interface says it must not).
        after = _tree_digest(work)
        unrequested = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
        if unrequested:
            self.harness_events.write("hook_side_effects", round=round_no, files=unrequested)

        # The budget as it is now: diagnostic runs inside verify() count (review R1, finding 5).
        runs_now = self._runs_used()
        applied, unresolved, nxt, why = False, False, "accept", None
        update: dict[str, Any] = {}
        if decision.action == "revise":
            rerun = decision.needs_rerun()
            if not can_revise:
                unresolved, why = True, "max_revisions reached"
            elif rerun and runs_now >= s["run_budget"]:
                unresolved, why = True, "run budget used up; the revision was not written"
            else:
                for name, text in decision.files.items():
                    target = work / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(text)
                applied, revisions = True, revisions + 1
                nxt = "rerun" if rerun else "reverify"
                self._revision = {"files": dict(decision.files), "round": round_no,
                                  "fix_attempts": int(state.get("fix_attempts", 0) or 0)}
                if SCRIPT_NAME in decision.files:
                    # the run that follows uses the hook's script; if it crashes, upstream's crash-fix prompt
                    # adapts `template`, so that must be the hook's script too (difference 5 above)
                    update["input_script"] = decision.files[SCRIPT_NAME]
                    update["template"] = decision.files[SCRIPT_NAME]
        self.unresolved = unresolved or (self.unresolved and not applied)
        self.decisions.append(decision)
        self.harness_events.write(
            "verify_round", round=round_no, analysis_status=analysis["status"], analysis_value=analysis["value"],
            runs_used=runs_now, revisions_done=revisions, applied=applied, unresolved=unresolved, reason=why,
            next=nxt, hook_seconds=hook_seconds, crash_fixes_since_revision=fixes_since, **decision.public(),
        )
        self._write_diagnosis()
        return {**state, **update, "verify_round": round_no, "verify_revisions": revisions, "verify_next": nxt}

    # -- graph ------------------------------------------------------------------------------------------------
    def _build_graph(self):
        self.add_node(self._entry_router)                      # upstream
        self.add_node(self._create_user_potential_wrapper)     # upstream
        self.add_node(self._load_given_script)                 # replaces upstream _author
        self.add_node(self._run_lammps)                        # upstream
        self.add_node(self._fix)                               # upstream
        self.add_node(self._verify)                            # new
        self.add_node(self._post_run)                          # upstream
        self.add_agent_node("_summarize", self.result_summarizer,
                            input_fn=self._summarizer_input, output_fn=self._summarizer_output)   # upstream

        self.graph.set_entry_point("_entry_router")
        self.graph.add_edge("_entry_router", "_create_user_potential_wrapper")
        self.graph.add_edge("_create_user_potential_wrapper", "_load_given_script")
        self.graph.add_edge("_load_given_script", "_run_lammps")
        self.graph.add_conditional_edges(
            "_run_lammps", self._route_run,
            {"need_fix": "_fix", "done_success": "_verify", "done_failed": END},
        )
        self.graph.add_edge("_fix", "_run_lammps")
        self.graph.add_conditional_edges(
            "_verify", lambda state: state.get("verify_next", "accept"),
            {"rerun": "_run_lammps", "reverify": "_verify", "accept": "_post_run"},
        )
        self.graph.add_conditional_edges(
            "_post_run", lambda _: "summarize" if self.summarize_results else "skip",
            {"summarize": "_summarize", "skip": END},
        )
        self.graph.add_edge("_summarize", END)


def build_hooked(llm, hook_llm, task: Task, spec: dict, hook, events) -> HookedLammpsAgent:
    return HookedLammpsAgent(llm, hook=hook, hook_llm=hook_llm, task=task, spec=spec, events=events,
                             **agent_kwargs(task, spec))
