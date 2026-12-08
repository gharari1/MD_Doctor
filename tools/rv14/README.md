# Arm RV14: B0's rewrite, then D1 v1.4

Built 2026-12-03 on the user's word ("I want to rerun D1 1.4v but with B0 as the baseline on all models starting
from Opus to sonnet to haiku to standard"), outside `harness/`, which stays frozen. **In-sample** (designed after
the test results were read) and **not reviewed**: a pilot arm.

## What a run is

1. **B0's start, unchanged.** Upstream LammpsAgent's `_author` writes `in.lammps` from the statement
   (`simulation_task`) and the given script (`template`): the same `agent_inputs`, `agent_task_text` and constructor
   arguments (`harness.agent.agent_kwargs`) as `build_b0`.
2. **D1's hook after every LAMMPS run that exits 0**, at the same place as in the hooked arms: `_run_lammps`
   "done_success" → `_verify` → `_post_run` (or back to `_run_lammps` / `_verify`). `_verify` is
   `harness.agent.HookedLammpsAgent._verify`, called unchanged; the hook is the frozen D1 from `src/`
   (`md_doctor.hooks:get_hook("D1")`, `MDDoctorFixed`, name `md-doctor-d1-v1.4`, hook_source_hash `f510bdc4f8b4`).
   The script the hook sees, checks and may revise is the one the agent wrote.
3. **Everything else as D1**: the guard, the shared run budget, the crash-fix route with its budget condition
   (`HookedLammpsAgent._route_run`), timeouts, the summary step off, the kernel sandbox and its policy, the model
   settings and `max_tokens`, the hook's model object, and the hook's statement (`diagnosis`) from the worker's pipe.

The graph is upstream's own `_build_graph`, node for node, with `_verify` added and the one edge moved
(`tools/rv14/agent.py`). With `hook=None` the class builds B0's agent exactly (check (a)).

## Files

| file | role | in the pin | copied into the run |
|---|---|---|---|
| `__init__.py` | labels, pin (`rv14_pin`) | yes | yes |
| `agent.py` | `RewriteThenVerifyAgent` (subclass of `HookedLammpsAgent`), `build_rv14` | yes | yes |
| `worker.py` | the agent process: `harness.worker.main`, unchanged, with `build_hooked` → `build_rv14` | yes | yes |
| `run_rv14.py` | the runner: `harness.run_task.main`, unchanged, for arm D1, with the two changes below | yes | no |
| `pin.py` | prints H_CONFIG, H_D1, H_RV14 | no | no |
| `fake_model.py`, `checks.py` | stand-in model and checks | no | no |

## How the runner runs it

`run_rv14.py` calls `harness.run_task.main` with `--arm D1` and changes two things around it:

1. **The agent process.** run_task's one `Popen` starts `python -P -m mddr_rv14.worker` instead of
   `-m harness.worker`. `mddr_rv14` is a copy of `__init__.py`, `agent.py` and `worker.py` placed in
   `<run dir>/pylib/` beside run_task's `harness` link (readable in the sandbox, not writable by the run; the policy
   is not changed). The copies are checked against `tools/rv14/` before the agent starts.
2. **The manifest**, after run_task has written it: `config_label: "RV14"`, an `rv14` block (pin hash and parts,
   the agent process that ran, the copies' hashes and whether they match the pin, whether the config and hook hashes
   match the pin, whether this arm's files changed during the run, `dirty_tools_rv14`, run_task's own command), and
   `command` set to the command actually run.

The event log has an `arm_variant` line (`config_label` RV14) when the agent is built, and
`agent_config.class` is `RewriteThenVerifyAgent`.

### Scorer arm name: D1

`arm` is `"D1"` in the manifest and in `answer.json`. `suite/score.py` (mddr.score/8, unchanged) uses the arm name
only to skip its "B0 has no verification rounds" check, and the hook hash it checks is the one run_task records for
D1's hook spec. So D1 makes the scorer treat the run exactly as a D1 run. `config_label`, the `rv14` block and
`agent_config.class` say which arm it was; the run directory's name should say it too.

## Pins

`python -m tools.rv14.pin --model harness/models/<model>.json` (forwarder up, environment sourced, as for
`harness.pin`) prints

* `H_CONFIG`: run_task's config_hash: the same value a D1 or B0 run on that model pins (unchanged by this arm);
* `H_D1`: D1's hook_source_hash (`f510bdc4f8b4…` while `src/` is unchanged);
* `H_RV14`: the arm's pin: sha256 of {config_label, arm_for_harness, H_CONFIG, H_D1, sha256 of the four pinned files}.

One run:

```bash
env -i PATH=/usr/bin:/bin HOME="$HOME" LANG=en_US.UTF-8 \
    MDDR_CLAUDE_OPUS_BASE_URL="$MDDR_CLAUDE_OPUS_BASE_URL" MDDR_CLAUDE_OPUS_TOKEN="$MDDR_CLAUDE_OPUS_TOKEN" \
    ~/miniconda3/envs/mddr/bin/python -m tools.rv14.run_rv14 --task suite/tasks/<task> --out runs/<batch>/<task>__RV14__s<seed> \
    --model harness/models/claude-opus-5.5.json --seed <seed> \
    --expect-config-hash "$H_CONFIG" --expect-hook-hash "$H_D1" --expect-rv14-hash "$H_RV14" --require-clean
```

The same options as run_task's (`--seed`, `--run-budget`, `--max-revisions`, `--lammps-timeout`, `--task-timeout`,
`--mpi-procs`, `--sandbox-root`, `--force`); not `--arm`, `--hook`, `--summarize` or `--no-kernel-sandbox`.
`--require-clean` also refuses when `tools/rv14/` has uncommitted changes. Exit status as run_task's (0 completed,
2 the agent did not finish cleanly, 1 not started). Score with `suite/score.py --expect-hook-hash "$H_D1"` as for D1.

## What behaves differently once a hook follows the authoring step

* **D1's verdict describes the agent's script, not the given files.** The hook's first round checks what the agent
  wrote. If the rewrite already removed the planted fault, D1 finds nothing and declares `declared_broken: false`,
  `fault_family: "none"`, although `answer.changed` is true; if the rewrite introduced a fault, D1 can declare a
  correct task broken. The scorer compares that statement with the planted fault as for D1.
* **D1's scope rule protects the agent's version.** A D1 correction may change the system, interaction, timestep and
  output commands only where a failing check is about them, compared with the script before the correction: here
  that is the agent's rewrite. Changes the agent already made to those commands are not limited by D1, and D1 holds
  a correction to the agent's version of them.
* **Budget before the first check.** The authoring step uses no LAMMPS run, but a rewrite that stops LAMMPS goes
  through upstream's crash-fix loop first (as in B0); those runs come out of the shared budget before D1's first round,
  leaving less for D1's diagnostic run and its correction. D1 does not treat such a script as a crash-fix rewrite
  (`script_from_crash_fix` is about rewrites after one of its own revisions), as in D1 when a given script crashes.
* **`template` after a revision.** Until D1 revises the script, upstream's crash-fix prompt adapts the given script
  (as in B0); after a revision it adapts D1's script (the harness's difference 5, as in D1).
* **Model requests.** The agent's own requests (authoring, crash fixes) come before the hook's; the manifest splits
  them by source (`tokens.by_source.agent` / `.hook`). One more request per run than D1 on a task whose given script
  runs.
* **Failure modes of B0** come with it: an authoring reply that is not the JSON upstream expects ends the run as a
  worker error, as in B0.
* The hook's own evidence and `hook_diagnosis.json` say `"arm": "D1"` and `source: hook:md-doctor-d1-v1.4` (the
  frozen hook does not know the arm it runs in).

## Checks

`python -m tools.rv14.checks` (about 30 s, stand-in models only; `--with-existing` adds the harness's self-checks and
`tools.cc.checks`): the pins of record; (a) hook off = B0's agent (agent_config hash, graph, state schema, crash-fix
route); (b) hook on: B0's graph with `_verify` in D1's place, D1's `_verify` and budget condition, D1's hook; (c)
the toy task through `run_rv14` with the stand-in: the agent rewrites, D1 corrects the rewrite, the rerun is
verified, scored by `suite/score.py` with no failed or unchecked manifest check; B0 on the same stand-in has the
same agent_config hash; a wrong `--expect-rv14-hash` is refused.
