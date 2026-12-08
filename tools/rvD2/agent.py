"""Arm RVD2's agent: arm RVG1's (upstream LammpsAgent's own graph, B0, with the harness's `_verify` node after a
LAMMPS run that exits 0), with one node more: `_precheck`, between `_author` and the first `_run_lammps`.

PrecheckThenVerifyAgent subclasses harness.agent.HookedLammpsAgent, as tools/rvG1's RewriteThenVerifyAgent does, and
its entry and graph are that agent's, copied (this package is copied into the run, so it cannot import tools/rvG1):

  * entry: upstream `_author` (B0's rewrite of the given script), not the harness's `_load_given_script`;
  * graph: upstream LammpsAgent._build_graph, node for node and edge for edge, except that `_run_lammps`'s
    "done_success" goes to `_verify` instead of `_post_run` (as in RVG1), and that `_author` goes to `_precheck`,
    which goes to `_run_lammps` (RVG1: `_author` -> `_run_lammps`).

`_precheck` is this arm's own. It calls the hook's `precheck` (src/md_doctor/d2_prerun.py: D1's checks that read only
the statement and the script, and D1's own correction if one fails) on the script `_author` wrote, before any LAMMPS
run, and treats what it returns the way the harness's `_verify` treats a decision after a run:

  * a revision is written to the working directory, becomes the script the first run uses (`input_script`, and
    `template` for upstream's crash-fix prompt), and counts as one of the task's revisions (`verify_revisions`): the
    rounds after the run have one fewer left, so the arm makes no more corrections than D1 may;
  * the decision is kept with the hook's others (`self.decisions`), so the rounds after the run get it as an earlier
    round, and the statement sent on the worker's pipe includes it;
  * it is written to the event log as a `verify_round` event with `stage` "before_run" and round 1, so the harness's
    own counts (verification.rounds, verification.revisions) and its check of the statement against the log cover
    it. The rounds after the run are then 2, 3, ...
  * a hook that fails, or files changed in the working directory without being asked for, are recorded as in
    `_verify` (hook_errors; `hook_side_effects`).

No LAMMPS run is made in `_precheck`: the context's extra run is one that refuses, and the node starts no process.
With a hook that has no `precheck` (D1's), the node does nothing and the agent is RVG1's.

Called unchanged from harness.agent.HookedLammpsAgent: `_verify` and `_route_run`. From upstream: every other node.
The constructor arguments are harness.agent.agent_kwargs, as for B0 and D1.

With hook=None the agent is B0's: upstream's graph, upstream's `_route_run` and LammpsState (checks.py, check (a)).
"""
from __future__ import annotations

import contextvars
import hashlib
import os
import threading
import time
from pathlib import Path
from types import MappingProxyType

from langgraph.graph import END
from ursa.agents.lammps_agent import LammpsAgent, LammpsState

from harness.agent import EXTRA_DIR, HookedLammpsAgent, _tree_digest, agent_kwargs
from harness.hook import HookContext, HookDecision, LammpsRun
from harness.task import SCRIPT_NAME

from . import CONFIG_LABEL, EARLY_DIAGNOSTIC_ENV, OVERLAP_ENV


NOT_RUN = {"status": "not_run", "value": None}
# The early diagnostic run starts this long after the first LAMMPS run, and not at all when that run has ended by
# then: a script LAMMPS rejects stops within a second, and a diagnostic of it would be a run of the budget for nothing.
EARLY_GRACE_S = 1.0


def _no_run(*args, **kwargs) -> dict:
    """The context's extra LAMMPS run, before the first run: refused, and nothing is started."""
    return {"returncode": None, "stdout": "", "stderr": "", "dir": None, "refused": True}


class PrecheckThenVerifyAgent(HookedLammpsAgent):
    """B0's LammpsAgent, with the hook's script checks before the first LAMMPS run and the verification hook after
    each run that exits 0."""

    def __init__(self, llm, *, hook, hook_llm, task, spec, events, **kwargs):
        if hook is None:
            self.state_type = LammpsState          # B0's state schema (set before the base builds the graph)
        self._conditions: dict | None = None       # overlap 1: the statement request made while _author runs
        self._early: dict | None = None            # overlap 2: the diagnostic run made beside the first LAMMPS run
        self._overlap_lock = threading.Lock()
        self.overlap_on = os.environ.get(OVERLAP_ENV, "1") != "0"      # run_rvD2 sets both; part of the arm's pin
        self.early_diagnostic_on = self.overlap_on and os.environ.get(EARLY_DIAGNOSTIC_ENV, "0") == "1"
        super().__init__(llm, hook=hook, hook_llm=hook_llm, task=task, spec=spec, events=events, **kwargs)

    def _route_run(self, state, config=None) -> str:
        if self.hook is None:
            return LammpsAgent._route_run(self, state, config)
        return super()._route_run(state, config)          # D1's: the budget condition on the crash-fix route

    # -- helpers of the two overlaps -----------------------------------------------------------------------------
    def _overlap(self, what: str, phase: str, **data) -> None:
        """One line of the event log per step of an overlap (the log's own `time` is when it happened)."""
        self.harness_events.write("overlap", what=what, phase=phase, **data)

    def _before_run_context(self, state, script: str) -> HookContext:
        """The hook's context before the first LAMMPS run: no run, no analysis, an extra run that refuses."""
        round_no = state.get("verify_round", 0) + 1
        revisions = state.get("verify_revisions", 0)
        s = self._settings
        runs_used = self._runs_used()
        can_revise = revisions < s["max_revisions"]
        return HookContext(
            statement=self.task.statement, metric_name=self.task.metric_name,
            metric_units=self.task.metric_units, workdir=Path(self.workspace), given_dir=Path(self.spec["given_dir"]),
            round=round_no, revisions_done=revisions, max_revisions=s["max_revisions"], can_revise=can_revise,
            runs_used=runs_used, run_budget=s["run_budget"], can_rerun=can_revise and runs_used < s["run_budget"],
            lammps_timeout_s=s["lammps_timeout_s"], last_run=LammpsRun(0, 0, "", "", script), run_history=(),
            previous=tuple(self.decisions), analysis=dict(NOT_RUN), llm=self._hook_llm, seed=self.spec.get("seed"),
            revision_files=MappingProxyType({}), crash_fixes_since_revision=0,
            _deadline=float(self.spec.get("deadline") or 0.0),
            _run_analysis=lambda: dict(NOT_RUN), _run_extra=_no_run,
            _log=lambda kind, **data: self.harness_events.write("hook_event", kind=kind, round=round_no,
                                                                stage="before_run", **data),
        )

    # -- overlap 1: the statement's conditions, asked for while the script is being written ------------------------
    def _author(self, state, config=None):
        """Upstream's `_author`, called as it is. Before it starts, the hook's request for the statement's
        conditions is started in a thread: the request `_precheck` would make, made earlier. It does not show the
        script, so it does not have to wait for it."""
        read = getattr(self.hook, "read_conditions", None)
        if self.overlap_on and read is not None and getattr(self.hook, "precheck", None) is not None:
            ctx = self._before_run_context(state, "")
            box = {"done": threading.Event(), "result": None, "error": None}

            def work():
                t0 = time.time()
                try:
                    box["result"] = read(ctx)
                except Exception as exc:  # noqa: BLE001 - _precheck then asks itself, as without the overlap
                    box["error"] = f"{type(exc).__name__}: {exc}"[:500]
                finally:
                    self._overlap("conditions", "end", seconds=round(time.time() - t0, 3), error=box["error"])
                    box["done"].set()

            self._overlap("conditions", "start")
            self._conditions = box
            threading.Thread(target=contextvars.copy_context().run, args=(work,), daemon=True).start()
        return LammpsAgent._author(self, state, config)

    def _conditions_read_early(self):
        """What the thread started in `_author` read: (conditions, requests), or None when there was none or it failed."""
        box, self._conditions = self._conditions, None
        if box is None:
            return None
        t0 = time.time()
        box["done"].wait()
        self._overlap("conditions", "joined", waited_seconds=round(time.time() - t0, 3), error=box["error"])
        return box["result"] if box["error"] is None else None

    # -- overlap 2: the diagnostic run, made beside the first LAMMPS run ---------------------------------------------
    def _plan_early(self, ctx: HookContext, decision: HookDecision) -> None:
        """After the step before the run: the diagnostic run D1 will ask for after the run of the script that is now
        in the working directory, as far as the hook can tell before the run."""
        plan = getattr(self.hook, "diagnostic_before_run", None)
        if plan is None or not self.early_diagnostic_on:
            return                                          # nothing of overlap 2 happens: no plan, no event, no count
        try:
            p = plan(ctx, (decision.evidence or {}).get("targets"))
        except Exception as exc:  # noqa: BLE001
            self._overlap("diagnostic", "not_planned", reason=f"{type(exc).__name__}: {exc}"[:300])
            return
        if not p:
            self._overlap("diagnostic", "not_planned", reason="no check wants a diagnostic run of this script")
            return
        label = p["label"]
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in label)[:60] or "run"      # as _extra_run names it
        self._early = {"state": "planned", "script": p["script"], "label": label,
                       "copy_files": tuple(p.get("copy_files") or ()), "scratch": Path(self.workspace) / EXTRA_DIR / safe,
                       "main_done": threading.Event(), "thread": None, "result": None, "settled": None}
        self._overlap("diagnostic", "planned", wanted=p.get("wanted"), label=label,
                      script_sha256=hashlib.sha256(p["script"].encode()).hexdigest())

    def _early_run(self, e: dict) -> None:
        if e["main_done"].wait(EARLY_GRACE_S):
            with self._overlap_lock:
                e["state"] = "not_started"
            self._overlap("diagnostic", "not_started", reason=f"the first LAMMPS run ended within {EARLY_GRACE_S} s")
            return
        with self._overlap_lock:
            e["state"] = "running"
        t0 = time.time()
        self._overlap("diagnostic", "start")
        try:
            r = HookedLammpsAgent._extra_run(self, e["script"], e["label"], e["copy_files"])     # the call D1 would make
        except Exception as exc:  # noqa: BLE001
            r = None
            self._overlap("diagnostic", "error", error=f"{type(exc).__name__}: {exc}"[:300])
        with self._overlap_lock:
            e["result"], e["state"] = r, ("done" if r is not None else "failed")
        self._overlap("diagnostic", "end", seconds=round(time.time() - t0, 3),
                      returncode=(r or {}).get("returncode"), refused=(r or {}).get("refused"))

    def _settle_early(self, outcome: str, reason: str) -> None:
        """Wait for the early run, if one was started, and record what became of it. Called once it can no longer
        be used, so that no LAMMPS process of it is left running beside a later run or after the agent."""
        e = self._early
        if e is None or e["settled"] or e["thread"] is None:
            return
        e["thread"].join()
        if e["state"] in ("done", "failed"):
            e["settled"] = outcome
            self._overlap("diagnostic", outcome, reason=reason)
        else:
            e["settled"] = "not_run"

    def _run_lammps(self, state, config=None):
        """Upstream's `_run_lammps`, called as it is. Beside the first run of the task, the planned diagnostic run is
        started in a thread."""
        e = self._early
        if e is None or e["state"] != "planned":
            return LammpsAgent._run_lammps(self, state, config)
        e["state"] = "waiting"
        e["thread"] = threading.Thread(target=self._early_run, args=(e,), daemon=True)
        e["thread"].start()
        try:
            out = LammpsAgent._run_lammps(self, state, config)
        except BaseException:
            e["main_done"].set()
            self._settle_early("discarded", "the first LAMMPS run raised")
            raise
        e["main_done"].set()
        if (out or {}).get("run_returncode") != 0:
            # D1 is not asked about a run that failed; whatever runs next is another script
            self._settle_early("discarded", "the first LAMMPS run did not exit 0")
        return out

    def _extra_run(self, script_text: str, label: str, copy_files=()) -> dict:
        """The harness's `_extra_run`, except that the early run's result is returned when the hook asks for exactly
        that run: the same script text, the same label, the same copied files. Anything else is run as always."""
        e = self._early
        if e is not None and not e["settled"] and e["thread"] is not None:
            t0 = time.time()
            e["thread"].join()
            same = (script_text, label, tuple(copy_files)) == (e["script"], e["label"], e["copy_files"])
            if e["state"] == "done" and same:
                e["settled"] = "used"
                self._overlap("diagnostic", "used", waited_seconds=round(time.time() - t0, 3))
                return e["result"]
            self._settle_early("discarded", "the hook asked for another run (the script, the label or the copied "
                                            "files differ)" if same is False else "the early run gave no result")
        return HookedLammpsAgent._extra_run(self, script_text, label, copy_files)

    def _runs_used(self) -> int:
        """The harness's count of LAMMPS runs, except that an early diagnostic run is not counted while it is still
        open whether the hook will ask for it. The hook and the harness's `_verify` then see the count they would see
        without the overlap. Once it is used it counts as the run the hook made, and once it is discarded it counts
        as what it was: a run of the budget."""
        e = self._early
        if e is None or e["settled"] or e["thread"] is None:
            return HookedLammpsAgent._runs_used(self)
        scratch = os.path.realpath(e["scratch"])
        return sum(1 for ev in self.harness_events.read() if ev.get("type") == "lammps_run"
                   and not (ev.get("cwd") and os.path.realpath(ev["cwd"]) == scratch))

    def _verify(self, state, config=None):
        """The harness's `_verify`, called as it is. If the hook did not ask for the early run in the round after the
        first run, the run is closed as discarded afterwards."""
        out = HookedLammpsAgent._verify(self, state, config)
        self._settle_early("discarded", "the hook did not ask for a diagnostic run in the round after the first LAMMPS run")
        return out

    # -- the step before the first run ---------------------------------------------------------------------------------
    def _precheck(self, state, config=None):
        """The hook's checks on the authored script, before the first LAMMPS run (see the module's text)."""
        pre = getattr(self.hook, "precheck", None)
        if pre is None:
            return state                                    # a hook without the step: the agent is RVG1's
        round_no = state.get("verify_round", 0) + 1
        revisions = state.get("verify_revisions", 0)
        s = self._settings
        runs_used = self._runs_used()
        can_revise = revisions < s["max_revisions"]
        work = Path(self.workspace)
        script = state.get("input_script") or (work / SCRIPT_NAME).read_text()
        ctx = self._before_run_context(state, script)
        conditions = self._conditions_read_early()
        before = _tree_digest(work)
        self.harness_events.write("verify_start", round=round_no, runs_used=runs_used, stage="before_run")
        t0 = time.time()
        try:
            decision = pre(ctx, conditions=conditions) if conditions is not None else pre(ctx)
            if not isinstance(decision, HookDecision):
                raise TypeError(f"hook returned {type(decision).__name__}, not HookDecision")
            problems = decision.problems()
            if problems:
                raise ValueError("; ".join(problems))
        except Exception as exc:  # noqa: BLE001 - as in _verify: a hook that fails must not take the run down
            msg = f"{type(exc).__name__}: {exc}"
            self.hook_errors.append(msg)
            decision = HookDecision.accept(evidence={"hook_error": msg[:2000], "stage": "before_run"})
        hook_seconds = round(time.time() - t0, 3)

        after = _tree_digest(work)
        unrequested = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
        if unrequested:
            self.harness_events.write("hook_side_effects", round=round_no, files=unrequested)

        applied, unresolved, why = False, False, None
        update = {}
        if decision.action == "revise":
            if not can_revise:
                unresolved, why = True, "max_revisions reached"
            else:
                for name, text in decision.files.items():
                    target = work / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(text)
                applied, revisions = True, revisions + 1
                self._revision = {"files": dict(decision.files), "round": round_no,
                                  "fix_attempts": int(state.get("fix_attempts", 0) or 0)}
                if SCRIPT_NAME in decision.files:
                    update["input_script"] = decision.files[SCRIPT_NAME]
                    update["template"] = decision.files[SCRIPT_NAME]      # for upstream's crash-fix prompt, as in _verify
        self.unresolved = unresolved or (self.unresolved and not applied)
        self.decisions.append(decision)
        self.harness_events.write(
            "verify_round", round=round_no, stage="before_run", analysis_status=NOT_RUN["status"], analysis_value=None,
            runs_used=self._runs_used(), revisions_done=revisions, applied=applied, unresolved=unresolved, reason=why,
            next="run", hook_seconds=hook_seconds, crash_fixes_since_revision=0, **decision.public(),
        )
        self._write_diagnosis()
        self._plan_early(ctx, decision)
        return {**state, **update, "verify_round": round_no, "verify_revisions": revisions}

    def _build_graph(self):
        if self.hook is None:
            return LammpsAgent._build_graph(self)          # B0, exactly
        # upstream LammpsAgent._build_graph (ursa-ai 0.18.0), with _verify added after a successful run (RVG1) and
        # _precheck before the first run
        self.add_node(self._entry_router)
        self.add_node(self._find_potentials)
        self.add_node(self._summarize_one)
        self.add_node(self._build_summaries)
        self.add_node(self._choose)
        self.add_node(self._create_user_potential_wrapper)
        self.add_node(self._author)
        self.add_node(self._precheck)                                      # this arm's node
        self.add_node(self._run_lammps)
        self.add_node(self._fix)
        self.add_node(self._verify)                                        # the hooked arms' node
        self.add_node(self._post_run)
        self.add_agent_node("_summarize", self.result_summarizer,
                            input_fn=self._summarizer_input, output_fn=self._summarizer_output)

        self.graph.set_entry_point("_entry_router")
        self.graph.add_conditional_edges(
            "_entry_router",
            lambda state: "user_potential" if self.use_user_potential
            else ("user_choice" if state.get("chosen_potential") else "agent_choice"),
            {"user_potential": "_create_user_potential_wrapper", "user_choice": "_author",
             "agent_choice": "_find_potentials"},
        )
        self.graph.add_conditional_edges(
            "_find_potentials", self._should_summarize,
            {"summarize_one": "_summarize_one", "summarize_done": "_build_summaries", "done_no_matches": END},
        )
        self.graph.add_conditional_edges(
            "_summarize_one", self._should_summarize,
            {"summarize_one": "_summarize_one", "summarize_done": "_build_summaries"},
        )
        self.graph.add_edge("_build_summaries", "_choose")
        self.graph.add_conditional_edges(
            "_choose", self._route_after_summarization, {"continue_author": "_author", "Exit": END},
        )
        self.graph.add_edge("_create_user_potential_wrapper", "_author")
        self.graph.add_edge("_author", "_precheck")                           # upstream and RVG1: _author -> _run_lammps
        self.graph.add_edge("_precheck", "_run_lammps")
        self.graph.add_conditional_edges(
            "_run_lammps", self._route_run,
            {"need_fix": "_fix", "done_success": "_verify", "done_failed": END},      # upstream: done_success -> _post_run
        )
        self.graph.add_edge("_fix", "_run_lammps")
        self.graph.add_conditional_edges(                                     # as in harness.agent.HookedLammpsAgent
            "_verify", lambda state: state.get("verify_next", "accept"),
            {"rerun": "_run_lammps", "reverify": "_verify", "accept": "_post_run"},
        )
        self.graph.add_conditional_edges(
            "_post_run", lambda _: "summarize" if self.summarize_results else "skip",
            {"summarize": "_summarize", "skip": END},
        )
        self.graph.add_edge("_summarize", END)


def build_rvD2(llm, hook_llm, task, spec: dict, hook, events) -> PrecheckThenVerifyAgent:
    """harness.agent.build_hooked's signature, so the unchanged harness worker builds this agent for arm RVD2."""
    if events is not None:
        events.write("arm_variant", config_label=CONFIG_LABEL, entry="upstream LammpsAgent._author (B0)",
                     precheck="the hook's precheck on the authored script, before the first LAMMPS run",
                     overlap=os.environ.get(OVERLAP_ENV, "1") != "0",
                     early_diagnostic=(os.environ.get(OVERLAP_ENV, "1") != "0"
                                       and os.environ.get(EARLY_DIAGNOSTIC_ENV, "0") == "1"),
                     verify="harness.agent.HookedLammpsAgent._verify after a run that exits 0",
                     hook=getattr(hook, "name", type(hook).__name__) if hook is not None else None)
    return PrecheckThenVerifyAgent(llm, hook=hook, hook_llm=hook_llm, task=task, spec=spec, events=events,
                                  **agent_kwargs(task, spec))
