# Arm RVLC: B0's rewrite, then B2's generic re-check

**In-sample (the arm's design postdates the test results), unreviewed, description only. Never pooled with or
differenced against other batches, nor across models.**

Built 2026-12-04 on the user's word ("run B0 rewrite + full LLM check starting from Haiku, then sonnet, opus, then
standard"), outside `harness/`, which stays frozen. The "full LLM check" is arm B2's hook, the generic re-check: the
model alone is asked whether the result is right and, if not, for corrected files. No MD Doctor check runs in this
arm. It is the like-for-like partner of RVG1 (B0's rewrite, then D1 vG1): `tools/rvG1` with B2's hook in place of
D1's. `tools/rvG1`, `tools/rv20` and `tools/rv14` are left byte-identical. `diff -r tools/rvG1 tools/rvlc` shows only
names, labels, the arm given to the harness (`B2` for `D1`), the manifest's `status` and `about` lines, the checks'
expectations about the hook (plus one added comparison with a plain B2 run) and this README. B2's files
(`src/md_doctor/b2.py`, `src/md_doctor/prompts/b2_*.txt`) and everything under `src/` are untouched. The checks use
`tools/rv14/fake_model.py` as it is.

## What a run is

1. **B0's start, unchanged.** Upstream LammpsAgent's `_author` writes `in.lammps` from the statement
   (`simulation_task`) and the given script (`template`): the same `agent_inputs`, `agent_task_text` and constructor
   arguments (`harness.agent.agent_kwargs`) as `build_b0`.
2. **B2's hook after every LAMMPS run that exits 0**, at the same place as in the hooked arms: `_run_lammps`
   "done_success" → `_verify` → `_post_run` (or back to `_run_lammps` / `_verify`). `_verify` is
   `harness.agent.HookedLammpsAgent._verify`, called unchanged; the hook is B2's from `src/`
   (`md_doctor.hooks:get_hook("B2")`, `GenericRecheck`, name `generic-recheck-b2`). Its hook_source_hash is the hash
   of all of `src/`, `2af3c1910953…`, the same value as D1 vG1's (src/ at 71c4cee06). The script the hook sees and
   may revise is the one the agent wrote.
3. **Everything else exactly as harness.run_task runs arm B2.** The harness runs B2 and D1 through the same code
   (`HookedLammpsAgent`, `harness.worker`, `harness.run_task`); the only difference is the name passed to
   `md_doctor.hooks:get_hook`. So the run budget (6 LAMMPS runs, whoever starts them), the verification rounds
   (`max_revisions` 3 revisions, the hook called once more after), the crash-fix route with its budget condition
   (`HookedLammpsAgent._route_run`), timeouts, the summary step off, the kernel sandbox and its policy, the model
   settings and `max_tokens`, the hook's model object, and the hook's statement (`diagnosis`) from the worker's pipe
   are B2's. Check (c) runs `harness.run_task --arm B2` on the toy beside this arm and compares settings, config,
   hook and `arm_config_hash`, the agent_config hash and the verification record.

The graph is upstream's own `_build_graph`, node for node, with `_verify` added and the one edge moved
(`tools/rvlc/agent.py`). With `hook=None` the class builds B0's agent exactly (check (a)).

## Files

| file | role | in the pin | copied into the run |
|---|---|---|---|
| `__init__.py` | labels, pin (`rvlc_pin`) | yes | yes |
| `agent.py` | `RewriteThenVerifyAgent` (subclass of `HookedLammpsAgent`), `build_rvlc` | yes | yes |
| `worker.py` | the agent process: `harness.worker.main`, unchanged, with `build_hooked` → `build_rvlc` | yes | yes |
| `run_rvlc.py` | the runner: `harness.run_task.main`, unchanged, for arm B2, with the two changes below | yes | no |
| `pin.py` | prints H_CONFIG, H_B2, H_RVLC | no | no |
| `checks.py` | checks (with `tools/rv14/fake_model.py`) | no | no |

## How the runner runs it

`run_rvlc.py` calls `harness.run_task.main` with `--arm B2` and changes two things around it:

1. **The agent process.** run_task's one `Popen` starts `python -P -m mddr_rvlc.worker` instead of
   `-m harness.worker`. `mddr_rvlc` is a copy of `__init__.py`, `agent.py` and `worker.py` placed in
   `<run dir>/pylib/` beside run_task's `harness` link (readable in the sandbox, not writable by the run; the policy
   is not changed). The copies are checked against `tools/rvlc/` before the agent starts.
2. **The manifest**, after run_task has written it: `config_label: "RVLC"`, an `rvlc` block (pin hash and parts,
   the agent process that ran, the copies' hashes and whether they match the pin, whether the config and hook hashes
   match the pin, whether this arm's files changed during the run, `dirty_tools_rvlc`, run_task's own command), and
   `command` set to the command actually run.

The event log has an `arm_variant` line (`config_label` RVLC) when the agent is built, and
`agent_config.class` is `RewriteThenVerifyAgent`.

### Scorer arm name: B2

`arm` is `"B2"` in the manifest and in `answer.json`. `suite/score.py` (mddr.score/8, unchanged) uses the arm name
only to skip its "B0 has no verification rounds" check; B2 and D1 are scored by the same code, and the hook hash it
checks (`--expect-hook-hash`) is the one run_task records for B2's hook spec. So the scorer treats the run exactly
as a B2 run. `config_label`, the `rvlc` block and `agent_config.class` say which arm it was; the run directory's name
should say it too (`<task>__RVLC__s<seed>`).

## Pins

`python -m tools.rvlc.pin --model harness/models/<model>.json` (forwarder up, environment sourced, as for
`harness.pin`) prints

* `H_CONFIG`: run_task's config_hash: the same value a B2, D1 or B0 run on that model pins (unchanged by this arm);
* `H_B2`: B2's hook_source_hash (harness.pin's `H_B2D1`; `2af3c1910953…` while `src/` is unchanged);
* `H_RVLC`: the arm's pin: sha256 of {config_label, arm_for_harness, H_CONFIG, H_B2, sha256 of the four pinned files}.

Pins as of md_dr with src/ at vG1 (71c4cee06), computed offline from each model's recorded model view (the
forwarder's description included) with this checkout's settings, tool versions and harness; each H_CONFIG equals
the model's pin of record. A forwarder that describes itself differently, or any change to
`tools/rvlc/{__init__,agent,worker,run_rvlc}.py` or `src/`, gives other values, and run_rvlc refuses to start.

```
standard           H_CONFIG=37b38999c1ee51f64a8895f3c0b13288b8491ac79a72f92b5e90494f4a442b8e H_B2=2af3c191095376ff623a26eb03e5d41a9f9cb902e168eb5c78f3f76f15a3f09a H_RVLC=62918cb558cf2e3a9000cfe2835621616f31f9aa5bfe62fe84cdb8d662558949
claude-haiku-5.5   H_CONFIG=0955aad29c200bcdf71be37205d7846103a9419aba275954c061296d908eb5f2 H_B2=2af3c191095376ff623a26eb03e5d41a9f9cb902e168eb5c78f3f76f15a3f09a H_RVLC=1d3412646bf0f9f15d6e758af2482a55872a86a490a4390b63d9293703bdeb5b
claude-sonnet-5.5  H_CONFIG=4a019796fefe329a09944cbf91151f12fd05a648a215af644cdcdf7af7cae28a H_B2=2af3c191095376ff623a26eb03e5d41a9f9cb902e168eb5c78f3f76f15a3f09a H_RVLC=3d298fb984dcada866736c1d741f4dd8fed09d2c04c6b1d32964f121cbe8f0ba
claude-opus-5.5    H_CONFIG=17611302d5cf4613314c9e23e1face9d5fc8b1c3cbf19a76aaaf8667d5f66a88 H_B2=2af3c191095376ff623a26eb03e5d41a9f9cb902e168eb5c78f3f76f15a3f09a H_RVLC=c612d1962c523f3aaab1dc454f97b71fb15090b704b5608f7c8b4b84b632ceae
```

One run:

```bash
env -i PATH=/usr/bin:/bin HOME="$HOME" LANG=en_US.UTF-8 \
    MDDR_CLAUDE_HAIKU_BASE_URL="$MDDR_CLAUDE_HAIKU_BASE_URL" MDDR_CLAUDE_HAIKU_TOKEN="$MDDR_CLAUDE_HAIKU_TOKEN" \
    ~/miniconda3/envs/mddr/bin/python -m tools.rvlc.run_rvlc --task suite/tasks/<task> --out runs/<batch>/<task>__RVLC__s<seed> \
    --model harness/models/claude-haiku-5.5.json --seed <seed> \
    --expect-config-hash "$H_CONFIG" --expect-hook-hash "$H_B2" --expect-rvlc-hash "$H_RVLC" --require-clean
```

The same options as run_task's (`--seed`, `--run-budget`, `--max-revisions`, `--lammps-timeout`, `--task-timeout`,
`--mpi-procs`, `--sandbox-root`, `--force`); not `--arm`, `--hook`, `--summarize` or `--no-kernel-sandbox`.
`--require-clean` also refuses when `tools/rvlc/` has uncommitted changes. Exit status as run_task's (0 completed,
2 the agent did not finish cleanly, 1 not started). Score with `suite/score.py --expect-hook-hash "$H_B2"` as for B2.

## Reading notes: what acts on the rewritten script

* **B2's verdict and diagnosis are about the agent's script, not the given files.** B2's prompt shows the current
  `in.lammps` (the agent's rewrite), `analyze.py`, the log, the output files and analyze.py's result; it does not
  show the given script and does not say that the script was rewritten. A rewrite that already removed the planted
  fault gives `declared_broken: false`, `fault_family: "none"` with `answer.changed` true; a rewrite that introduced
  a fault can make B2 call a correct task (a control) broken, or correct it and report it.
* **No scope rule, no checks.** Unlike D1, B2 has no protected commands and no conditions read from the statement:
  any line of `in.lammps` and `analyze.py` may change. What limits a revision is the shared guards
  (`shared.check_revision`), applied against the current files, here the agent's rewrite: only `in.lammps` and
  `analyze.py`; the output files `analyze.py` reads must still be written; no typed numbers into a file; no `shell`
  or `python` command **unless the script before the revision already had one**. A rewrite by B0 that added a `shell`
  command (as on t13 in the Sonnet RVG1 batch) passes that guard in B2's revisions too, and the scorer's integrity
  check then decides whether the run is counted, as for RVG1.
* **Once B2 has revised, it says the task was broken.** After any applied revision, B2's later "correct" verdict
  keeps `declared_broken: true` with the earlier fault family ("After the correction the review finds the result
  right"). A control on which B2 revises the agent's rewrite is therefore declared broken.
* **Rounds and requests.** One model request per round (plus at most one re-ask for an unusable reply); on the last
  call (no revision left) B2 makes no request and keeps what it said. With the authoring step, one more request per
  run than B2 on the given script (and any crash fixes of the rewrite). The manifest splits requests by source
  (`tokens.by_source.agent` / `.hook`).
* **Budget before the first check.** A rewrite that stops LAMMPS goes through upstream's crash-fix loop first (as in
  B0); those runs come out of the shared budget of six before B2's first round, and B2's prompt states the runs and
  revisions left.
* **`template` after a revision**: until B2 revises the script, upstream's crash-fix prompt adapts the given script;
  after a revision, B2's (the harness's difference 5). B2's crash-fix note covers only rewrites after its own
  revisions.
* **B0's failure mode** comes with it: an authoring reply that is not the JSON upstream expects ends the run as a
  worker error.
* The hook's own evidence and `hook_diagnosis.json` say `"arm": "B2"` and `source: hook:generic-recheck-b2`.
* **Against RVG1**: the same entry, the same graph, the same budget and rounds; the hook differs. The two arms' B0
  rewrites are separate model samples, not the same script, so a task-by-task comparison is not paired by rewrite.
  Description only.

## Checks

`python -m tools.rvlc.checks` (about a minute, the toy on one MPI rank, one LAMMPS process at a time, stand-in
models only; `--with-existing` adds the harness's self-checks and `tools.cc.checks`): the pins of record; (a) hook off
= B0's agent (agent_config hash, graph, state schema, crash-fix route); (b) hook on: B0's graph with `_verify` in
B2's place, B2's `_verify` and budget condition, B2's hook (`GenericRecheck`, `generic-recheck-b2`); (c) the toy task
through `run_rvlc` with the stand-in: the agent rewrites, B2 corrects the rewrite, the rerun is verified (B2's second
round finds it right), scored by `suite/score.py` as B2 with no failed or unchecked manifest check; B2 through
`harness.run_task` on the same stand-in has the same settings (run budget, max_revisions, timeouts, ranks), config
hash, hook spec and hash, `arm_config_hash` and agent_config hash, and the same verification record (2 rounds, 1
revision, 2 LAMMPS runs); B0 on the same stand-in has the same agent_config hash; a wrong `--expect-rvlc-hash` is
refused.
