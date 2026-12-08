"""Arm RVLC's agent: upstream LammpsAgent's own graph (B0), with the harness's `_verify` node between a LAMMPS run
that exits 0 and `_post_run`, at the same place as in the hooked arms.

RewriteThenVerifyAgent subclasses harness.agent.HookedLammpsAgent and changes only the entry and the graph:

  * entry: upstream `_author` (B0's rewrite of the given script), not the harness's `_load_given_script`;
  * graph: upstream LammpsAgent._build_graph, node for node and edge for edge, except that `_run_lammps`'s
    "done_success" goes to `_verify` instead of `_post_run`; `_verify` goes on as in the hooked arms
    ("rerun" -> `_run_lammps`, "reverify" -> `_verify`, "accept" -> `_post_run`). The potential-search nodes stay
    in the graph as in B0 (unreachable: the harness always passes the user-potential arguments).

Called unchanged from harness.agent.HookedLammpsAgent: `_verify` (the hook call, the budget, writing a revision,
the diagnosis on the pipe) and `_route_run` (no crash-fix rerun once the shared run budget is used up). From
upstream: every other node. The constructor arguments are harness.agent.agent_kwargs, as for B0, B2 and D1.

With hook=None the agent is B0's: upstream's graph, upstream's `_route_run` and LammpsState (checks.py, check (a)).
"""
from __future__ import annotations

from langgraph.graph import END
from ursa.agents.lammps_agent import LammpsAgent, LammpsState

from harness.agent import HookedLammpsAgent, agent_kwargs

from . import CONFIG_LABEL


class RewriteThenVerifyAgent(HookedLammpsAgent):
    """B0's LammpsAgent, followed by the verification hook after each LAMMPS run that exits 0."""

    def __init__(self, llm, *, hook, hook_llm, task, spec, events, **kwargs):
        if hook is None:
            self.state_type = LammpsState          # B0's state schema (set before the base builds the graph)
        super().__init__(llm, hook=hook, hook_llm=hook_llm, task=task, spec=spec, events=events, **kwargs)

    def _route_run(self, state, config=None) -> str:
        if self.hook is None:
            return LammpsAgent._route_run(self, state, config)
        return super()._route_run(state, config)          # the hooked arms' (B2's): the budget condition on the crash-fix route

    def _build_graph(self):
        if self.hook is None:
            return LammpsAgent._build_graph(self)          # B0, exactly
        # upstream LammpsAgent._build_graph (ursa-ai 0.18.0), with _verify added after a successful run
        self.add_node(self._entry_router)
        self.add_node(self._find_potentials)
        self.add_node(self._summarize_one)
        self.add_node(self._build_summaries)
        self.add_node(self._choose)
        self.add_node(self._create_user_potential_wrapper)
        self.add_node(self._author)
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
        self.graph.add_edge("_author", "_run_lammps")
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


def build_rvlc(llm, hook_llm, task, spec: dict, hook, events) -> RewriteThenVerifyAgent:
    """harness.agent.build_hooked's signature, so the unchanged harness worker builds this agent for arm RVLC."""
    if events is not None:
        events.write("arm_variant", config_label=CONFIG_LABEL, entry="upstream LammpsAgent._author (B0)",
                     verify="harness.agent.HookedLammpsAgent._verify after a run that exits 0",
                     hook=getattr(hook, "name", type(hook).__name__) if hook is not None else None)
    return RewriteThenVerifyAgent(llm, hook=hook, hook_llm=hook_llm, task=task, spec=spec, events=events,
                                  **agent_kwargs(task, spec))
