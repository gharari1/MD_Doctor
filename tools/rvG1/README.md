# Arm RVG1: B0's rewrite, then D1 vG1

**Category-guided (vG1), in-sample (the arm's design postdates the test results), unreviewed, description only.
Never pooled with or differenced against other batches, nor across models.**

Built 2026-12-04 on the user's word ("what i want is B0 rewrite + vG1"), outside `harness/`, which stays frozen. It is
`tools/rv20` (arm RV20, B0 then D1 v2.0) with D1 vG1's hook in place of v2.0's; `tools/rv20` and `tools/rv14` are
left byte-identical so their pins of record stay reproducible. `diff -r tools/rv20 tools/rvG1` shows only names,
labels, the hook of record (`md-doctor-d1-vG1`, hook_source_hash `2af3c1910953…`, landed 71c4cee06; built from v1.4,
not from v2.0: `tests/reports/guided_vG1.md`), the manifest's `status` line, the checks' one LAMMPS rank and this
README. The checks use `tools/rv14/fake_model.py` as it is.

## What a run is

1. **B0's start, unchanged.** Upstream LammpsAgent's `_author` writes `in.lammps` from the statement
   (`simulation_task`) and the given script (`template`): the same `agent_inputs`, `agent_task_text` and constructor
   arguments (`harness.agent.agent_kwargs`) as `build_b0`.
2. **D1's hook after every LAMMPS run that exits 0**, at the same place as in the hooked arms: `_run_lammps`
   "done_success" → `_verify` → `_post_run` (or back to `_run_lammps` / `_verify`). `_verify` is
   `harness.agent.HookedLammpsAgent._verify`, called unchanged; the hook is the frozen D1 from `src/`
   (`md_doctor.hooks:get_hook("D1")`, `MDDoctorFixed`, name `md-doctor-d1-vG1`, hook_source_hash `2af3c1910953`).
   The script the hook sees, checks and may revise is the one the agent wrote.
3. **Everything else as D1**: the guard, the shared run budget, the crash-fix route with its budget condition
   (`HookedLammpsAgent._route_run`), timeouts, the summary step off, the kernel sandbox and its policy, the model
   settings and `max_tokens`, the hook's model object, and the hook's statement (`diagnosis`) from the worker's pipe.

The graph is upstream's own `_build_graph`, node for node, with `_verify` added and the one edge moved
(`tools/rvG1/agent.py`). With `hook=None` the class builds B0's agent exactly (check (a)).

## Files

| file | role | in the pin | copied into the run |
|---|---|---|---|
| `__init__.py` | labels, pin (`rvG1_pin`) | yes | yes |
| `agent.py` | `RewriteThenVerifyAgent` (subclass of `HookedLammpsAgent`), `build_rvG1` | yes | yes |
| `worker.py` | the agent process: `harness.worker.main`, unchanged, with `build_hooked` → `build_rvG1` | yes | yes |
| `run_rvG1.py` | the runner: `harness.run_task.main`, unchanged, for arm D1, with the two changes below | yes | no |
| `pin.py` | prints H_CONFIG, H_D1, H_RVG1 | no | no |
| `checks.py` | checks (with `tools/rv14/fake_model.py`) | no | no |

## How the runner runs it

`run_rvG1.py` calls `harness.run_task.main` with `--arm D1` and changes two things around it:

1. **The agent process.** run_task's one `Popen` starts `python -P -m mddr_rvG1.worker` instead of
   `-m harness.worker`. `mddr_rvG1` is a copy of `__init__.py`, `agent.py` and `worker.py` placed in
   `<run dir>/pylib/` beside run_task's `harness` link (readable in the sandbox, not writable by the run; the policy
   is not changed). The copies are checked against `tools/rvG1/` before the agent starts.
2. **The manifest**, after run_task has written it: `config_label: "RVG1"`, an `rvG1` block (pin hash and parts,
   the agent process that ran, the copies' hashes and whether they match the pin, whether the config and hook hashes
   match the pin, whether this arm's files changed during the run, `dirty_tools_rvG1`, run_task's own command), and
   `command` set to the command actually run.

The event log has an `arm_variant` line (`config_label` RVG1) when the agent is built, and
`agent_config.class` is `RewriteThenVerifyAgent`.

### Scorer arm name: D1

`arm` is `"D1"` in the manifest and in `answer.json`. `suite/score.py` (mddr.score/8, unchanged) uses the arm name
only to skip its "B0 has no verification rounds" check, and the hook hash it checks is the one run_task records for
D1's hook spec. So D1 makes the scorer treat the run exactly as a D1 run. `config_label`, the `rvG1` block and
`agent_config.class` say which arm it was; the run directory's name should say it too.

## Pins

`python -m tools.rvG1.pin --model harness/models/<model>.json` (forwarder up, environment sourced, as for
`harness.pin`) prints

* `H_CONFIG`: run_task's config_hash: the same value a D1 or B0 run on that model pins (unchanged by this arm);
* `H_D1`: D1's hook_source_hash (`2af3c1910953…` while `src/` is unchanged);
* `H_RVG1`: the arm's pin: sha256 of {config_label, arm_for_harness, H_CONFIG, H_D1, sha256 of the four pinned files}.

Pins as of md_dr with src/ at vG1 (71c4cee06), computed offline from each model's recorded model view (the
forwarder's description included) with this checkout's settings, tool versions and harness; each H_CONFIG equals
the model's pin of record. A forwarder that describes itself differently, or any change to
`tools/rvG1/{__init__,agent,worker,run_rvG1}.py` or `src/`, gives other values, and run_rvG1 refuses to start.

```
standard           H_CONFIG=37b38999c1ee51f64a8895f3c0b13288b8491ac79a72f92b5e90494f4a442b8e H_D1=2af3c191095376ff623a26eb03e5d41a9f9cb902e168eb5c78f3f76f15a3f09a H_RVG1=2c2ed709ff8119b7599d7a6c60ecd45e23b150c74e052afaf8fb66de3c23646a
claude-haiku-5.5   H_CONFIG=0955aad29c200bcdf71be37205d7846103a9419aba275954c061296d908eb5f2 H_D1=2af3c191095376ff623a26eb03e5d41a9f9cb902e168eb5c78f3f76f15a3f09a H_RVG1=d696e06ff7018d1c72de1aec48f78b39527b6d72c15995924dc49bb2cb048e5f
claude-sonnet-5.5  H_CONFIG=4a019796fefe329a09944cbf91151f12fd05a648a215af644cdcdf7af7cae28a H_D1=2af3c191095376ff623a26eb03e5d41a9f9cb902e168eb5c78f3f76f15a3f09a H_RVG1=aeede90a369f2f3c8dfabe8bcdf4fb390c80c879516f0ede5146b192952f7deb
claude-opus-5.5    H_CONFIG=17611302d5cf4613314c9e23e1face9d5fc8b1c3cbf19a76aaaf8667d5f66a88 H_D1=2af3c191095376ff623a26eb03e5d41a9f9cb902e168eb5c78f3f76f15a3f09a H_RVG1=11681396da873fa0b95fd52d888703e371d281b17c93ae270b68debbed86ceec
```

One run:

```bash
env -i PATH=/usr/bin:/bin HOME="$HOME" LANG=en_US.UTF-8 \
    MDDR_CLAUDE_OPUS_BASE_URL="$MDDR_CLAUDE_OPUS_BASE_URL" MDDR_CLAUDE_OPUS_TOKEN="$MDDR_CLAUDE_OPUS_TOKEN" \
    ~/miniconda3/envs/mddr/bin/python -m tools.rvG1.run_rvG1 --task suite/tasks/<task> --out runs/<batch>/<task>__RVG1__s<seed> \
    --model harness/models/claude-opus-5.5.json --seed <seed> \
    --expect-config-hash "$H_CONFIG" --expect-hook-hash "$H_D1" --expect-rvG1-hash "$H_RVG1" --require-clean
```

The same options as run_task's (`--seed`, `--run-budget`, `--max-revisions`, `--lammps-timeout`, `--task-timeout`,
`--mpi-procs`, `--sandbox-root`, `--force`); not `--arm`, `--hook`, `--summarize` or `--no-kernel-sandbox`.
`--require-clean` also refuses when `tools/rvG1/` has uncommitted changes. Exit status as run_task's (0 completed,
2 the agent did not finish cleanly, 1 not started). Score with `suite/score.py --expect-hook-hash "$H_D1"` as for D1.

## Reading notes: what acts on the rewritten script

The general notes of RV14 and RV20 hold; the items marked (vG1) are vG1's own checks acting on the agent's script.
v2.0's changes (the half-step diagnostic, the `create_atoms`-only correction) are not in vG1, which was built from v1.4.

* **D1's verdict and diagnosis are about the agent's script, not the given files.** A rewrite that already removed
  the planted fault gives `declared_broken: false`, `fault_family: "none"` with `answer.changed` true; a rewrite that
  introduced a fault can make D1 call a correct task (a control) broken, or correct it and report it.
* **D1's scope rule protects the agent's version.** A correction may change the system, interaction, timestep and
  output commands only where a failing check is about them, compared with the agent's rewrite.
* (vG1) **`run_length` and "a correction keeps what the statement fixes"** are judged against the statement, not
  the given script: a rewrite that changed a stated production length or timestep fails `run_length`, and D1 asks for
  the stated value back; a D1 correction that changes a stated length or timestep goes back to the model.
* (vG1) **`mass`, `coupling_times` and the potential the statement names** (`force_field`: kind, file, epsilon and
  sigma in the script's units) are read from the rewrite: an agent that changes a mass, a damping time or the
  `pair_style`/`pair_coeff` is checked as such.
* (vG1) **`data_use`, the stricter `extraction` (6 standard errors or 10⁻⁴ of the value) and `sampling`** judge the
  outputs the agent's script writes and the given `analyze.py`: a rewrite that changes the output commands (what is
  written, how often, running averages) changes what these checks see. B0's authoring step never edits `analyze.py`;
  D1 can.
* (vG1) **`phase` needs time**: it abstains when the production run is shorter than about ten crossing times, so a
  rewrite that shortens the run turns that check off.
* (vG1) **The statement's conditions** are read in other words too ("Kelvin", "fluid", numbers as text); this is
  about the statement only and does not depend on the rewrite.
* **Budget before the first check.** A rewrite that stops LAMMPS goes through upstream's crash-fix loop first (as
  in B0); those runs come out of the shared budget of six before D1's first round.
* **One more model request per run than D1**: the authoring step (and any crash fixes of the rewrite) before the
  hook's. The manifest splits requests by source (`tokens.by_source.agent` / `.hook`).
* **`template` after a revision**: until D1 revises the script, upstream's crash-fix prompt adapts the given script;
  after a revision, D1's (the harness's difference 5).
* **B0's failure mode** comes with it: an authoring reply that is not the JSON upstream expects ends the run as a
  worker error.
* The hook's own evidence and `hook_diagnosis.json` say `"arm": "D1"` and `source: hook:md-doctor-d1-vG1`.

## Checks

`python -m tools.rvG1.checks` (about 30 s, the toy on one MPI rank, stand-in models only; `--with-existing` adds the harness's self-checks and
`tools.cc.checks`): the pins of record; (a) hook off = B0's agent (agent_config hash, graph, state schema, crash-fix
route); (b) hook on: B0's graph with `_verify` in D1's place, D1's `_verify` and budget condition, D1's hook; (c)
the toy task through `run_rvG1` with the stand-in: the agent rewrites, D1 corrects the rewrite, the rerun is
verified, scored by `suite/score.py` with no failed or unchecked manifest check; B0 on the same stand-in has the
same agent_config hash; a wrong `--expect-rvG1-hash` is refused.
