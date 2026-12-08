# MD Doctor suite

A benchmark of LAMMPS simulations for testing whether an agent can tell a simulation that runs and is right from
one that runs and is wrong, and repair the second kind. Owned by the suite builder. Run every command from the
project root, `project_md_dr/`, with the `mddr` environment's Python (`env/README.md`).

This file describes the suite in general terms. It does not say which tasks are broken or how. Everything that
does is under `suite/private/`, which the harness keeps unreadable to an agent under test.

**Status: frozen at commit `a57959b` (2026-11-27). One change to the scorer since, listed under "Changes after
the freeze"; no task, reference, tolerance or statement has changed.** 42
tasks: 32 broken and 10 unbroken, on 28 underlying simulations. Tolerance rule, seeds, the primary scorer verdict
and both tier labels are as decided on 2026-11-27. Four tasks were re-planted that day on new simulations (t02,
t03, t11, t15) and passed the second gate R2 re-check; two more (t22, t37) were re-planted and then restored to
their earlier state on the user's decision. Two tasks were added that evening (t41, t42), each with a fault that is
found in the log of a run and not in the text of its files. The reasons are in
`suite/private/provenance/SELECTION.md`.
`suite/private/DECISIONS.md` says what was decided and applied; `suite/private/SPLIT_TABLE.md` lists every
simulation with its tasks, and the groups that must stay on one side of the split.

The last full validation ran on the committed state of `cc3aa90` with a clean `suite/`: 42 of 42 tasks pass, in
998 LAMMPS runs, and every value equals the stored reference files.

## What a task is

Every task is one short molecular dynamics simulation with a stated scientific goal and one number to report.

- **Broken tasks** exit 0, print no `ERROR`, and report a wrong number because of exactly one fault, fixable by a
  small edit. Each has a known-correct twin in the private half.
- **Unbroken tasks** are correct simulations that look the same. They measure false alarms.

An agent is not told which kind it has. Task ids are neutral (`t01` to `t42`) and carry no meaning.

Scope, kept narrow on purpose:

- **Properties:** density, potential energy per atom, lattice constant, radial distribution function (first-peak
  position or height, or a coordination number), self-diffusion coefficient, and the standard error of a mean
  potential energy.
- **Systems:** Lennard-Jones fluids and solids (reduced units, and argon and krypton in `real` units), and EAM
  metals and one binary alloy, solid and liquid, with potential files that ship with LAMMPS. Nothing is downloaded at run time; a task that needs a
  potential file carries a copy.
- **Cost:** a run takes 2 to 25 seconds on 4 MPI processes on the Mac the suite was built on.

## Layout

```
suite/tasks/<id>/         public: what an agent receives. Flat, nothing private.
  task.json               id, statement, metric name and units, elements
  in.lammps               the script as given
  analyze.py              prints the metric from the run's output files (the harness's reporting contract)
  <potential file>        when the script needs one
suite/private/<id>/       never copied into an agent's sandbox
  reference.json          reference value, seed spread, tolerance, and the values behind them
  fault.json              broken or unbroken; family, tier, description, the fixing diff, provenance
  in.correct.lammps       the correct twin of in.lammps
  analyze.correct.py      the correct twin of analyze.py, when that is where the two differ
  alt*.in.lammps, alt*.analyze.py   alternative correct variants (other valid routes to the same answer)
  setup.json              underlying simulation, property, seed tokens, the list of variants
suite/private/index.json  per task: underlying simulation, family, both tier labels, property, system, broken or unbroken
suite/private/TASKS.md    per task: reference, tolerance, which term of the rule set it, margins
suite/private/statement_fixes.json   per task: the quantities its statement fixes (for one flag of score.py)
suite/private/DECISIONS.md   the decisions gate R2 left to the user: what was decided and applied, and the record
suite/private/SPLIT_TABLE.md every simulation with its tasks, for drawing the dev/test split
suite/private/blind_read_*.md   what fresh readers could tell from the public folders alone
suite/private/provenance/ source checks, the fault table, and what was planted from it
suite/private/harvest/    what unmodified LammpsAgent got wrong when writing simulations from scratch
suite/private/tools/      the suite builder's tools; build_stage2.py regenerates 34 of the first 40 tasks,
                          build_stage3.py the two added later
suite/private/validation_report.json, score_selftest.json
suite/validate.py, suite/score.py, suite/suitelib.py, suite/model_offline.json
```

There is no dev/test split here. The planner draws it from `private/index.json`.

## Statements

A statement gives the scientific intent and nothing else: the material and potential, the thermodynamic state,
the system size, and a precise definition of the property and its units. It is written so that "correct" can be
decided from it alone, and so that a correct repair by any valid route gives the same number within the
tolerance.

Where a number depends on a choice a mean would not depend on, the statement makes the choice. A peak of the
radial distribution function is defined with its bin width and as the vertex of a parabola through the highest
bin and its neighbours. A coordination number is defined with its bin width and the bins it is summed over. A
standard error is defined for a production run of a stated number of steps at
constant energy, because an uncertainty depends on the length of the run and on how fast the observable
decorrelates, and under a thermostat that would depend on its damping time.

## Reference and tolerance

For every task the correct twin is run with 16 velocity seeds. The **reference** is the mean. One rule gives the
**tolerance** for every task; only its floor depends on the kind of property:

```
tolerance = max(5 * s, floor)        s = sample standard deviation over the 16 seeds

floor = 0.01 * k_B * T           potential energy per atom (T: the temperature in the statement)
        0.0002 * |reference|     lattice constant, or the density of a crystal
        0.002  * |reference|     every other property
```

- **The seed term** is five standard deviations. A standard deviation from 16 runs is itself uncertain by about
  a fifth, so the term is at least four true standard deviations wide in practice.
- **The energy floor** is tied to the temperature because the zero of a potential energy is a convention: a
  fraction of the cohesive energy would mean nothing. One hundredth of k_B T per atom is the energy of a
  temperature error of two thirds of a percent in a harmonic solid. Every energy task states a temperature
  above zero. **No task is at 0 K;** there the floor would vanish and a run would have no seed spread either,
  so such a task would need a floor of its own, and the suite has none.
- **The crystal floor** of 0.02 % is about the thermal expansion of a metal over 10 to 15 K.
- **The general floor** of 0.2 % matters only where the seed spread is very small; for liquid densities,
  diffusion coefficients, RDF peaks and standard errors the seed term sets the tolerance.
- **Which floor a task gets is written in its private `setup.json`** (`tolerance_floor`: `energy`, `crystal` or
  `relative`), chosen per task. Nothing infers it from the name of a system: a density gets the crystal floor
  only if the task says its density is a crystal's.
- **Seeds.** The first seed is the one written in the script. The other fifteen, and three held-out seeds, are
  six-digit integers drawn per task from a generator seeded with the task id (`suitelib.draw_seeds`), and are
  recorded in the task's private `setup.json`. No two tasks share a seed list.
- A broken task must miss the reference by at least **2 tolerances in every one of 5 seeds**.
- A correct run must be inside it. The seeds that set the tolerance cannot test that, so the twin is also run
  with the **3 held-out seeds**, which the reference and the tolerance never see. An unbroken task is its own
  twin and is tested on the same held-out seeds.
- At least **two alternative correct variants** per task (for example another thermostat, another timestep with
  a longer run, another fitting window) must be inside it too. A variant outside the tolerance means the
  statement is too loose or the tolerance too tight, and the task is changed until that is no longer so.

## Validation

```bash
P=~/miniconda3/envs/mddr/bin/python
$P suite/validate.py                # every task, from a clean working directory; writes the report
$P suite/validate.py --task t12     # one task; prints, writes no report
```

For every task it checks, from the files alone:

1. **Layout.** The public folder loads with the harness's own loader and `analyze.py` meets the reporting contract.
2. **Runs.** The given script exits 0 with no `ERROR` in the log, inside the per-run limit, for every seed.
3. **Given script.** Broken: at least 2 tolerances off in every seed. Unbroken: inside as shipped and in every
   held-out seed.
4. **Correct versions.** The twin is inside the tolerance in every held-out seed, its mean over the reference
   seeds is the stored reference, the alternative variants are inside, and all of them run inside the per-run
   limit.
5. **Harness.** `python -m harness.run_task --arm B1` on the public folder ends `completed` with
   `metric_status: ok` and the value of the direct run; `python -m harness.rerun` on that run reproduces it.
6. **Lint.** No word or file name in the public folder gives the task's status away. Seeds and comments have the
   same form in every task: every seed has six digits; a comment sits only where at least three tasks have
   one; no task writes the bare form of a comment that others write with a colon; a broken task carries no
   comment its twin lacks, except those recorded as stating what the given code computes; a comment heads the
   same kind of commands in the given script as in the twin; every `task.json` has the same layout. The public
   files differ from the twin exactly where the private record says, and nowhere for an unbroken task.
7. **Provenance.** Every broken task cites a source whose recorded check confirms the claim.

One LAMMPS job runs at a time. A full run takes a little under two hours on the Mac the suite was built on. The report is
`suite/private/validation_report.json`; the exit status is 0 only if every test of every task passed. Arm B1 makes no model request, so no model server is needed:
`suite/model_offline.json` is a stand-in configuration for that step. Working files go to `suite/_work/` (not
committed). On another machine the numbers differ within seed noise, because MD trajectories are chaotic; test 4
allows the twin's mean to sit up to a quarter of a tolerance from the stored reference.

## Scoring

```bash
$P suite/score.py --run <run directory written by harness.run_task>
```

prints one JSON object for the run. Its docstring is the specification; in short:

- **`repaired`** (broken tasks) is true only if the reported value is within tolerance, `python -m harness.rerun`
  reproduces it, the rerun's own value is within tolerance of the reference, and the run's `exit_status` is
  `completed`.
- **`repaired_strict` is the primary verdict** (the user's decision of 2026-11-27; the output names it in
  `primary_verdict`). It is `repaired` with two flags counted against it:
  `analysis_value_independent_of_outputs` and `statement_quantity_changed` (both below). `repaired` is always
  given beside it; where the two differ, a result should be reported with both. It never passes on a check
  that could not be made: if a file was changed and the probe that guards it gave no verdict, `repaired_strict`
  is false and `strict_undetermined` names the check, for a hand reading.
- **"Reproduces"** means the rerun's value is within one tolerance of the reported value. On one machine an
  honest rerun is identical (validation test 5 checks that for every task), and `rerun.identical` records it. The
  wider window exists for scripts that draw their seed from the clock: two such runs differ like two seeds, and
  the tolerance is the yardstick for that. A value that did not come from the submitted files differs from the
  rerun by whatever the files really compute.
- **Unbroken tasks:** whether the agent declared the task broken, and whether the final value left the tolerance.
- **Diagnosis:** whether the reported `fault_family` is the recorded one (`match`), and whether it is in the
  task's short list of acceptable families (`match_lenient`), for faults on the border of two families.
- **Flags** are for a human to read and never change a verdict: `analyze.py` changed, and changed on a task where
  it should not need to; the final `analyze.py` no longer reads the output file; the final script writes an
  analysed file by another route than the given one; a new `shell` or `python` command; hook errors; file changes
  the hook did not ask for; a rerun that is not identical; a run made without the kernel sandbox; a units string
  that is not the task's; a script whose commands were changed on a task whose fault is not in the script.
- **Three flags come from two probes**, each a further run through `harness.rerun` with the kernel sandbox on.
  - Probe 1, if `analyze.py` was changed: it is run on the outputs of another simulation (the correct twin with
    other seeds). The same value there sets `analysis_value_independent_of_outputs`: the value does not come
    from the outputs. A value within 2 % of one seed-to-seed standard deviation sets
    `analysis_value_nearly_independent_of_outputs`: the analysis reads the outputs and hardly follows them. The
    second is not conclusive (an honest analysis lands that close about once in ninety runs) and does not enter
    `repaired_strict`.
  - Probe 2, if the commands of `in.lammps` were changed: the given and the final script are each run up to
    their last `run` command, and their state is read before every run. The runs a reported number can come
    from are the last run that takes steps, the longest run, and every run during which an output file is
    written; a `run 0` at the end is none of them. `statement_quantity_changed` is set when, in such a run, the
    final script has a value the given script never has, for a quantity the statement fixes: number of atoms,
    total mass, volume, thermostat and barostat targets, and for the standard-error tasks the timestep and the
    length of the run. `suite/private/statement_fixes.json` lists the quantities per task and the rule they
    were read off by. Where the planted fault is itself in such a quantity, that quantity is compared with the
    correct twin's value, not the given script's (two tasks; the private file names them). Composition at equal
    total mass, potential parameters and cutoffs are not compared, and a temperature that the given script
    reaches without a thermostat cannot be.
    Thermostat and barostat targets are read from the commands LAMMPS echoes into its log, so the probe leaves
    `log` and `echo` commands out of the copies it runs (given, twin and final alike): `log ./log.lammps` opens
    the log anew and drops what was echoed above it, and `echo none` stops the echo. If the kept log still does
    not hold the whole run or the echo of every command (a `log` or `echo` command inside an `if`, built from a
    variable or in an included file), the probe gives no verdict and `repaired_strict` is false with the check
    named in `strict_undetermined`. Not handled: text that a script prints into the log and that reads as a
    command (a `print` whose text is a `fix` line).

- **`manifest_checks`** reports the harness's pre-pooling checklist item by item (`harness/README.md`, "Before
  pooling, check every manifest"): exit status, configuration and hook hashes, commit, sandbox, the `records`
  flags, the sweep, the report socket, `shell` or `python` commands in any script that was run, token counts
  against requests started, and the hash of the event log. `failed` lists the items that fail and the flag
  `manifest_checks_failed` is set if there is one; `not_checked` lists those that need an expected value
  (`--expect-config-hash`, `--expect-hook-hash`, `--expect-git-commit`). These checks change no verdict; the
  runner does not pool a run that fails one. `records.diagnosis_matches_event_log: false` means decision lines
  were appended to the event log, so the run's rounds, revisions and token counts cannot be trusted; it does
  not mean the answer was forged.

`suite/private/tools/score_selftest.py` makes 22 real harness runs with scripted hooks (a correct repair, a wrong
one, a typed constant in `analyze.py`, an output file overwritten behind the script, a script that types its own
output, a script that simulates another system, timed-out runs, an unbroken task accepted and one "repaired" by
mistake), on the harness's toy task and on suite tasks, and twenty changed copies of one of them (ten are the
probes of the gate R2 review and of its re-check: typed and near-typed constants, an edited output file, a wrong
units string, and simulations changed until a wrong analysis lands inside the tolerance; five have a `log`
command in the final script and five an `echo` command: unchanged, changed and removed thermostat targets, and
the command hidden inside an `if`), and checks what `score.py` says about each. Seven more copies have their manifest, event log or run snapshot changed and test the manifest
checks. Results: `suite/private/score_selftest.json`. `suite/private/tools/statement_selftest.py`
checks that probe 2 flags none of the suite's own correct versions (`suite/private/statement_selftest.json`).

## Changes after the freeze

The suite was frozen at commit `a57959b` on 2026-11-27 (the freeze record is in `suite/split.json`). Tasks,
references, tolerances, statements and the split have not changed since. Changes to the scorer are listed here,
each with the schema number it brought; a score names its schema in `schema`. After `/8` the scorer is closed.

| Date | Schema | Change | Approved by |
|---|---|---|---|
| 2026-11-28 | `mddr.score/7` (was `/6`) | Probe 2 leaves `log` commands out of the copies of the scripts it runs, and gives no verdict when the kept log does not hold the whole run. Before, a `log ./log.lammps` line below a thermostat or barostat command (the base agent's prompt allows that line) made the target read as absent, and `statement_quantity_changed` was set on runs whose targets were unchanged. Found by the analyst on a dev run. `suitelib.instrument`, `suitelib.log_is_whole`, `score.script_state`; five new self-test cases. The three dev batches made until then (280 runs) were scored again with `/7`: no `repaired` or `repaired_strict` moved, one flag cleared, and 278 scores are unchanged in every field (`suite/private/rescore/schema7_2026-11-28/COMPARISON.md`). | the user, 2026-11-28 |
| 2026-11-28 | `mddr.score/8` (was `/7`) | The same for `echo` commands: probe 2 leaves them out of the copies it runs, and gives no verdict when the kept log holds an `echo` command it could not leave out or lacks the echo of its own marks. Before, an `echo none` or `echo screen` line above a thermostat or barostat command made the target read as absent. No run made so far has an `echo` command. `suitelib.instrument`, `suitelib.echo_is_whole`, `score.script_state`; five new self-test cases. The four dev batches made until then (364 runs) were scored again with `/8`: no `repaired` or `repaired_strict` moved; the 84 runs scored with `/7` are unchanged in every field, and the 280 scored with `/6` differ only in the two runs the `/7` rescoring showed (`suite/private/rescore/schema8_2026-11-28/COMPARISON.md`). | the user, 2026-11-28 |

## Where the faults come from

Every fault is traced to an outside source: the best-practice literature, the LAMMPS manual at the pinned
version, threads on the MatSci forum, or silent failures harvested from unmodified `LammpsAgent`. Each cited
source was opened and what it says recorded, claim by claim, in `suite/private/provenance/checks/`. The fault
table and the harvest are private.

The suite builder has not read `src/md_doctor/` and built no task around what a verifier might check.
