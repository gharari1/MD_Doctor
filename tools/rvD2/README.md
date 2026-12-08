# Arm RVD2: B0's rewrite, D1's script checks before the first run, then D1 vG1

**D2 on RVG1. Category-guided checks (vG1), in-sample (the arm's design postdates the test results), unreviewed,
description only. Compared with the RVG1 batches run earlier, which is a comparison across batches.**

Built 2026-12-05 on the user's go-ahead for the project's 125% goal (D2 against D1), outside `harness/`, which stays
frozen. It is `tools/rvG1` (arm RVG1: B0's rewrite, then D1 vG1 after every run) with one node added to the agent's
graph. `tools/rvG1`, `tools/rv20`, `tools/rv14` and `tools/rvlc` are left byte-identical so their pins of record stay
reproducible. The aim: no LAMMPS run on a script D1 can already see is wrong.

## What a run is

1. **B0's start, unchanged.** Upstream LammpsAgent's `_author` writes `in.lammps` from the statement and the given
   script, with the same inputs and constructor arguments as `build_b0`.
2. **The step before the first run (`_precheck`, this arm's node).** It calls the D2 hook's `precheck`
   (`md_doctor.hooks:get_hook("D2")`, `src/md_doctor/d2_prerun.py`) on the script the agent wrote:
   - the statement's conditions are read (the request D1 makes in its first round; it is not made again later);
   - every check of D1 vG1 is run on the material as it is before a run, and what it reads is recorded. A check is
     made now when, on this script, it read nothing a run produces and wanted no diagnostic run;
   - if one of those fails, D1's own correction request is made (the same prompt, the same rules for what may
     change), and the corrected script is written. It counts as one of the task's revisions.
   No LAMMPS run is made in this step.
3. **The first LAMMPS run**, of the script as it now is.
4. **D1 after every LAMMPS run that exits 0**, as in RVG1: `harness.agent.HookedLammpsAgent._verify`, called
   unchanged, with the same hook, whose `verify` is `MDDoctorFixed.verify` (inherited, not touched).
5. **Everything else as D1 and RVG1**: the guard, the shared run budget, the crash-fix route with its budget
   condition, timeouts, the summary step off, the kernel sandbox and its policy, the model settings, the hook's
   model object, and the hook's statement from the worker's pipe.

The graph is RVG1's with `_author` → `_precheck` → `_run_lammps` in place of `_author` → `_run_lammps`
(`agent.py`). With `hook=None` the class builds B0's agent exactly; with D1's hook, which has no `precheck`, the node
does nothing and the agent is RVG1's.

## The two overlaps

Both are meant to hide waiting time; neither changes what is asked of the model or what LAMMPS runs. There are three settings, each with its own `H_RVD2`, and the manifest's `rvd2` block says which a run had (`overlap`, `early_diagnostic`):

| Options on `run_rvD2` and `pin` | The statement request early (1) | The diagnostic run early (2) |
|---|---|---|
| none, or `--no-early-diagnostic` (the default, named) | yes | no |
| `--no-overlap` | no | no |
| `--early-diagnostic` | yes | yes |

**Overlap 2 is off unless asked for (the user's choice, 2026-12-05: "Overlap 1 only").** On the Haiku 5.5 dev pilot of 2026-12-05 (five tasks, one seed, the runner's commits `660b4493f` and `f5daef511`, as the planner reported them) both overlaps against none gave the same repairs and no refused run, but the runs were slower with both: 31.5 s against 28.7 s mean wall time. The statement request hid about 1.4 s in every run and nothing was waited for at the join. The early diagnostic cost more than it hid: beside the first run it took 6.5 to 10.9 s where it takes about 4 to 5 s alone, the first run slowed down too, and it was discarded in three of the five runs (two needed no diagnostic after the run, one needed a different one), each time one LAMMPS run more (14 against 11) that the agent then waits for. With it off nothing of it happens: no diagnostic run is planned or started early, the run count is the harness's own, and D1's diagnostic run is made in D1's round exactly as in RVG1.

**1. The statement request while the script is written.** When `_author` starts, the hook's request for the statement's conditions (`read_conditions`, the request `precheck` would make) is started in a thread. `_precheck` waits for it and hands the result to `precheck`, which then asks nothing. If the early request raises, `precheck` asks itself, as without the overlap.

**2. The diagnostic run beside the first LAMMPS run (only with `--early-diagnostic`).** After `_precheck`, the hook says which diagnostic run D1 will ask for after the run of the script that is now in the working directory (`diagnostic_before_run`; D1's own builder makes the script). That run is started in a thread, through the harness's own `_extra_run`, one second (`EARLY_GRACE_S`) after the first LAMMPS run starts, and not at all if the first run has ended by then. When D1 later calls `ctx.run_extra_lammps`:

- the same script text, the same label and the same copied files: the early result is returned (after waiting for it if it is still going). It is marked **used**;
- anything else: the early run is marked **discarded** and the request is run as always.

It is also discarded when the first run does not exit 0 (whatever runs next is another script), and when D1 asks for no diagnostic run in the round after the first run. Before any later LAMMPS run starts, and before the agent ends, an early run is waited for: none is left running.

**The run budget.** The guard charges every LAMMPS run, the early one included. While it is still open whether D1 will ask for the early run, the agent's run count (`_runs_used`) leaves it out, so D1 and the harness's `_verify` see the count they would see without the overlap; once it is used it counts as the run D1 made. With a used early run every count and every decision is as without the overlap. A discarded one counts as what it was: one of the task's six runs spent for nothing. The one-second wait is there for that: a script LAMMPS rejects stops within a second, and no diagnostic of it is started.

**Two LAMMPS runs at once.** Each run uses `mpi_procs` ranks (4 in the batches), so the first run and the early diagnostic use 8 at once; the machine has 8 performance cores, and the runner runs one task at a time. They fit, with nothing to spare for the agent's own process.

**Wrappers.** For the overlaps the agent's `_author`, `_run_lammps` and `_verify` are thin wrappers that call upstream's and the harness's own methods and return what they return; `_extra_run` and `_runs_used` are the harness's with the exceptions above.

**In the event log.** `overlap` events, each with the log's own `time`: `what` "conditions" with `phase` start / end (with `seconds`) / joined (with `waited_seconds`); `what` "diagnostic" with `phase` planned (with what was wanted and the script's sha256) / not_planned / not_started / start / end (with `seconds`, `returncode`) / **used** (with `waited_seconds`) / **discarded** (with the reason). Requests and LAMMPS runs have their own start and end events from the harness (`llm_request_start`, `llm_call`; `lammps_run_start`, `lammps_run`).

## How the step is recorded

- The decision of the step is kept with the hook's other decisions, so the rounds after the run get it as an earlier
  round and the statement (declared broken, the family, the text) includes it.
- It is written to the event log as a `verify_round` event with `"stage": "before_run"` and round 1; the rounds
  after the run are 2, 3, ... The harness's own counts therefore include it: `verification.rounds` is one more than
  RVG1's for the same course of events, and `verification.revisions` counts a correction made before the run.
  **Anything that reads "round 1" of an RVG1 run as D1's first look after a run must read round 2 here.**
- `hook_event` lines of the step carry `"stage": "before_run"`; the line of kind `before_run` lists the checks made
  and the checks waiting, and the decision's evidence (`before_run`) has what each check read.
- `arm` is `D2` in the manifest and in `answer.json` (the harness's own arm name for a hook loaded as
  `get_hook("D2")`), `config_label` is `RVD2`, and the manifest has an `rvd2` block with the pin.

## Files

| File | What it is |
|---|---|
| `__init__.py` | the arm's names and its pin (`rvD2_pin`); also imported inside the run |
| `agent.py` | `PrecheckThenVerifyAgent`: RVG1's agent with the `_precheck` node |
| `worker.py` | the harness's worker, building this agent |
| `run_rvD2.py` | the runner: `harness.run_task` for arm D2, with this arm's agent process and manifest block |
| `pin.py` | prints `H_CONFIG`, `H_D2`, `H_RVD2` |
| `checks.py`, `fake_model.py` | the arm's checks and their stand-in model (not part of a run, not in the pin) |

The pin (`H_RVD2`) also holds which overlaps are on.

## Running it

From the project root, from `env -i`, as for `harness.run_task` and RVG1:

    eval "$(... ~/miniconda3/envs/mddr/bin/python -m tools.rvD2.pin --model harness/models/<model>.json)"
    ... ~/miniconda3/envs/mddr/bin/python -m tools.rvD2.run_rvD2 --task <task dir> --out <run dir> \
        --model harness/models/<model>.json --expect-config-hash "$H_CONFIG" --expect-hook-hash "$H_D2" \
        --expect-rvd2-hash "$H_RVD2" --require-clean

The overlap options (the table above) go on both commands alike: `pin` prints the `H_RVD2` of the setting it is given. For the default give none, or `--no-early-diagnostic` to name it.

`H_CONFIG` is the harness's config_hash and `H_D2` the hook's source hash, both computed by the unchanged harness
code. The hook's hash covers all of `src/`, so it is the same value for D1 and D2 on one tree, and it is not the
hash the RVG1 batches ran under (`2af3c1910953`): `src/` gained `d2_prerun.py`, the D2 branch of `get_hook` and a
README section, and nothing of D1's changed (`d1.py`, `checks/`, the prompts and `b2.py` are byte-identical).
`H_RVD2` is this arm's pin: `H_CONFIG`, `H_D2` and the files `__init__.py`, `agent.py`, `worker.py`, `run_rvD2.py`.

## What to expect against RVG1

Where the step finds nothing, a run is RVG1's with the statement read before the first LAMMPS run instead of after
it: the same requests, the same LAMMPS runs, the same decisions after the run (check (c2)). Where it finds a fault,
the first LAMMPS run is of the corrected script, and RVG1's first run and whatever diagnostic run its first round
made are not spent. A replay of the step on the first script of every counted run of the Haiku 5.5 and `standard`
RVG1 batches, without a model, is in `tests/reports/arm_D2_prerun.md` (`tests/replay_prerun.py`).

## Checks

    ~/miniconda3/envs/mddr/bin/python -m tools.rvD2.checks

Stand-in models only, one MPI rank. The pins of record; (a) hook off is B0; (b) the graph, the hook and the node
with a hook that has no step, and that the wrappers call the harness's and upstream's own methods; (c1) the toy with a rewrite the script alone shows to be wrong: found and corrected
before the run, one LAMMPS run, scored; (c2) the toy with a rewrite whose fault only the run shows: the step changes
nothing, and the run equals RVG1's on the same stand-in; (c3) the three settings on a stand-in that makes D1 ask for its diagnostic run: against `--no-overlap`, the default and `--early-diagnostic` each give the same decisions, revisions, script, answer, score, requests and LAMMPS runs; with the default the request starts early and nothing of the early diagnostic happens; with `--early-diagnostic` the early run is used; (c4) the same with a first run that stops with an error and is fixed: the default as without overlap, and with `--early-diagnostic` the early run discarded and one LAMMPS run more. `tests/run_harness_checks.py` runs these after its own.
