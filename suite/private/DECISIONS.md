# Decisions the gate R2 review left to the user (private)

Written by the suite builder on 2026-11-27, after `reviews/R2.md`. This file names faults, so it stays private.
The numbers are those of the references validated at commit `6ad445d` (40 of 40 tasks pass).

## Decided on 2026-11-27, and what was applied

The user read the summary of this file and decided. Everything below this section is the record the decisions
were made from: its numbers are those of the suite **before** they were applied (8 reference seeds, rule (a), the
tasks as they stood at commit `d671657`), and its tables are no longer refreshed.

| Decision | What the user chose | What was done |
|---|---|---|
| 1. Tolerance rule | (c): 0.01 k_B T per atom for energies, 0.02 % for lattice constants and crystal densities, 0.2 % otherwise; 5 s and the margin of 2 tolerances unchanged | `suitelib.py` (`floor_of`, `tolerance`); the temperature of each energy task is in its `setup.json`; every reference rewritten |
| Reference seeds | 16 twin seeds for every task, held-out seeds on top, drawn at random, six digits, recorded per task | `suitelib.draw_seeds`; `twin_seeds` and `held_out_seeds` in every `setup.json`. No seed is a multiple of 101 by construction any more, and no two tasks share a seed list |
| 2. Split rule | tasks that share a simulation stay on one side; t03 re-planted on a template of its own | t03 is now U4 on liquid krypton (130 K, 10 atm), on a script that shares no line with the argon tasks |
| 3. U2 and F4 | one swap: t11 out, U2 in; no F4 | t11 is now U2 on aluminium at 400 K and 5 GPa (lattice constant) |
| 5. Primary verdict | `repaired_strict` | `score.py` names it in `primary_verdict` (schema `mddr.score/8` now; `/4` when this was applied, `/6` at the freeze) and still gives `repaired` |
| Scope and tiers | the standard-error property is in scope; both tier labels kept per task | `index.json` has `tier` and `tier_by_cheapest_evidence`; claims by tier use the second |
| Faults that show only in the log or outputs | re-plant a few tasks, aiming for at least 6 of 30; then, on the reviewer's finding, "Cut to three" | **one mechanism with three instances**: a crystal that never melts, in t07 and t10 as before and in the re-planted t15. Two more instances (t22, t37) were planted and taken out again the same day; see below |

**One change that no decision asked for.** t02 (I1, a timestep four times too long) moved from the Lennard-Jones
liquid to a Lennard-Jones crystal. With the random seeds of decision 2 its given script ended in
`ERROR: Lost atoms` in 3 of 29 runs, so it no longer ran in every seed. On the crystal it runs in every seed tried
and misses by 3.5 tolerances, which the crystal floor of rule (c) makes possible. The Lennard-Jones solid now
appears in a broken task too.

**Not decided, and not done:** the base-rate moves of t40 and t17, and the docstring edits. One base rate
changed as a side effect: aluminium now also appears in a broken task (t11), the Lennard-Jones solid too (t02),
and four of seven lattice-constant tasks are broken. Nickel is again in an unbroken task only (t23).

**Faults that show only in the log or the output files: one mechanism, three instances.** The record of what was
tried is in `provenance/SELECTION.md` ("Changes of 2026-11-27"); the blind reads are in `blind_read_4.md` and
`blind_read_5.md`; the reviewer's assessment is in `reviews/R2-recheck-2.md`, section 3. In short:

- **What the suite has is one such mechanism, with three instances.** A crystal that is started hot and never
  melts, with every setting an ordinary one: t07 (argon, density; a dev pilot), t10 (copper, diffusion) and t15
  (copper-nickel, RDF peak height). It should be counted and reported as one mechanism.
- **Five were planted first, and the user cut them to three.** t22 and t37 carried the same fault on aluminium
  and nickel from `4b1485c` to `25180eb`. The reviewer showed that a reader who has been told the lesson of the
  dev pilot t07 picks out the other instances from the text (a liquid statement, a lattice start, no stage above
  the target temperature), so four instances in test would have let one rule learned in dev decide 4 of 20
  broken test tasks. The user's decision: "Cut to three". t22 and t37 are A7 and A3 again.
- **"Only in a run" holds for a reader who has not seen the mechanism.** A fresh expert reading one folder does
  not name the fault with confidence (14 of 15 reads here, and the reviewer's own four). With t07 in dev, the
  implementer has seen it. Test results on t10 and t15 should carry a "mechanism seen in dev" mark.
- **The aim of six independent faults that need a run was not reached, and not approached.** Four other
  mechanisms were tried and failed the margin rule (a too-short equilibration of a slow mixture, diffusion
  before the diffusive regime in it, short blocks for t05, a crossover fit window for t25). This is a limit of
  the suite and should be reported as one: by cheapest evidence, 26 of the first 30 faults can be read off the text
  of the two files, and of the other four, t31 is derived from the text by an expert reader. (A later round added
  two tasks of another kind, t41 and t42: see the paragraph after this list.)
- **What the one new instance cost.** t15 took the slot of Q3, which duplicated Q2.
- **The mechanism carries two family names:** equilibration in t07 and t15 (entry Q1), initialization in t10
  (entry N3). Each task lists both under `accepted_families`, so `match_lenient` scores a diagnosis consistently
  and `match` does not.

**t22: the statement now fixes how the neighbours are summed** (third gate R2 re-check,
`reviews/R2-recheck-3.md`, section 1.3; the user chose its option (a)). The running coordination number grows by
about 15.6 per sigma at 1.5 sigma, so half a bin (0.01 sigma) moves it by 0.16, which is 7 of t22's tolerances
(0.0225, the relative floor). A repair that had found and fixed the planted fault and then used a trapezoid over
bin centres or an interpolation at 1.5 sigma missed by 6 to 7 tolerances and scored as not repaired. The
statement now ends "(the running coordination number at r = 1.5 sigma, summed over the 75 bins that lie below
1.5 sigma, whose centres run from 0.01 to 1.49 sigma)". That is what the twin's analysis does, and what the
given analysis does too, with the wrong integrand, so the wording does not point at the fault. Only `task.json`
changed: the reference, the tolerance and the runs are those of `d679080`. t13, on the same simulation, fixes its
method in the statement in the same way.

**Two more tasks whose fault needs a run (2026-11-27, evening).** The user asked for up to four, each on a new
mechanism, on a simulation of its own, and confirmed by blind single-folder reads. Two passed: t41 (a random
insertion that places fewer atoms than asked) and t42 (a composition set by a command that is not exact). Seven
other candidates and five trial mechanisms did not: five were read off the text by the blind readers, the rest
missed the margin rule or turned out to be no fault. The record is in `provenance/SELECTION.md` ("The round of
2026-11-27 for faults that need a run") and `blind_read_6.md`. With them, the faults that need a run are three
mechanisms: the crystal that never melts (t07, t10, t15), t41 and t42. t42 is the narrowest pass: its three
readers all named the line, at 25 to 45 %.

**After the freeze: probe 2 and `log` commands (2026-11-28, schema `mddr.score/7`).** The user approved one
change to the frozen suite's scorer, and only this one. What was wrong: probe 2 reads thermostat and barostat
targets from the commands LAMMPS echoes into the kept `log.lammps`. A `log ./log.lammps` line, which the base
agent's prompt allows, opens that file anew and drops what was echoed above it. With the line below the
thermostat command the final script's target read as absent, the comparison with the given script's target
reported a difference, and `statement_quantity_changed` was set, which fails `repaired_strict` on a broken task.
The analyst found it on an unbroken task (dev batch 3, t23, arm B2, seed 1): given temperature 600 and pressure
0, final "none" for both, same commands in both scripts.

- **What changed.** `suitelib.instrument` leaves `log` commands (with their continuation lines) out of the copy
  it makes, for the given, the twin and the final script alike, and prints one mark as the first line and one
  just before the `quit`. `score.script_state` gives no state when LAMMPS exits 0 and a mark is missing from the
  kept log; the probe then gives no verdict (`changed: null`), and `repaired_strict` is false with
  `strict_undetermined` naming the check. A run that LAMMPS ends with an error is read as far as it got, as before.
- **Why the marks, beyond leaving the command out.** A `log` command can stand where the probe does not see it
  as one: inside an `if`, built from a variable, in an included file. Such a command sends the rest of the log
  to another file, and the kept log then shows an earlier part of the run only. Under `/6` that already hid a
  change made after the command (the self-test case `t25_log_inside_if_hides_hotter_production` is such a
  script). With the marks it gives no verdict instead of "not changed".
- **What did not change.** `harness.rerun` and probe 1; every task file, reference, tolerance and statement;
  `statement_fixes.json`; the split. The flag `output_written_by_other_route` still fires on an added `log` line
  for a task whose analysis reads `log.lammps`: that is its design, and it enters no verdict.
- **Not handled, and left for a decision:** `echo none` or `echo screen` stops the echo in the same way, so a
  target set after it reads as absent and the flag is set. No final script of the three dev batches has an
  `echo` command. A `print` whose text is itself a `fix` line is read as that command; none has a `print` either.
  (The first was handled the same day, in `/8`: next paragraph.)
- **Schema convention.** The number goes up by one with every change of the scorer's behaviour: `/6` to `/7`.
- **Checks.** (1) Scorer self-test: 45 of 45 cases, five of them new (`log` above and below the thermostat line
  with unchanged targets: not flagged, `repaired_strict` true; a hotter thermostat with a `log` line: flagged,
  final temperature read as 6.5; a removed thermostat with a `log` line: flagged; the hidden `log` command: no
  verdict). The probe of `/6`, run on two of these, flags the unchanged script with the line below the
  thermostat and reads "not changed" on the hidden one. (2) Statement self-test: all 42 tasks, 150 LAMMPS runs;
  no correct version is flagged and every log is whole; its result file differs from the stored one in the run
  count only. (3) All 280 runs of the three dev batches scored again in full, rerun and both probes
  (`rescore/schema7_2026-11-28/`, tool `tools/rescore.py`): 278 equal the score of record in every field (the
  schema string and the rerun's duration aside), `repaired` and `repaired_strict` moved in none. Two differ.
  Dev batch 3, t23 B2 seed 1 (unbroken): `statement_quantity_changed` true to false, and with it `flagged` and
  `strict_fails_on`. Dev batch 1, t25 B0 seed 0: "temperature" leaves the list of differing quantities; atoms,
  mass and volume stay, so the flag stays true. These are the only two of the 17 runs with an added `log` line
  in which the line stands below the thermostat command; in the other 15 it stands above and changed nothing.

**After the freeze: probe 2 and `echo` commands (2026-11-28, schema `mddr.score/8`).** The user approved the
same treatment for `echo` commands. `echo none` and `echo screen` stop the echo of commands into the log, so a
thermostat or barostat command below such a line was not there to be read and its target read as absent.

- **What changed.** `suitelib.instrument` leaves `echo` commands out as it leaves `log` commands out, for the
  given, the twin and the final script alike. `suitelib.echo_is_whole` says whether the kept log holds the echo
  of every command: the two `print` commands of the marks must be echoed themselves, and no line of the log may
  be an `echo` command. `score.script_state` gives no state when LAMMPS exits 0 and that fails; the probe then
  gives no verdict, as for a log that is not whole.
- **Why an `echo` line in the log is enough to detect the form that cannot be left out.** LAMMPS echoes a
  command before it obeys it. Tried in LAMMPS for an `echo none` inside an `if`, built from a variable, and in
  an included file: the log holds the line `echo none` each time. An `echo` command that switches the echo off
  therefore always shows, and after `instrument` no other `echo` command is left to show. The rule is wider than
  it need be: an `echo both` from inside an `if` also gives no verdict.
- **The `print` whose text is a `fix` line: not handled, documented.** The log does not tell an echoed command
  from printed text. A rule for a one-line `print` is a few lines, but a `print` over several lines, a
  `fix print` and thermo text reach the log too, so the hole would stay open. Closing it needs another way of
  reading (a mark before every command), which would no longer read commands run from inside an `if` or an
  included file and could change a verdict on an honest script. No final script of the four dev batches has a
  `print`, an `if`, an `include`, a `jump`, a `clear` or a `quit`.
- **Checks.** (1) Scorer self-test: 50 of 50 cases, five of them new (`echo none` above and below the
  thermostat line with unchanged targets: not flagged, `repaired_strict` true; a hotter thermostat below
  `echo none`: flagged, final temperature read as 6.5; a removed thermostat: flagged; `echo none` inside an `if`
  before a hotter production: no verdict). The probe of `/7`, run on two of these, flags the unchanged script
  with `echo none` above the thermostat and reads "not changed" on the hidden one. (2) Statement self-test: all
  42 tasks, no correct version flagged, every log whole with all of its echo. (3) All 364 runs of the
  four dev batches scored again in full (`rescore/schema8_2026-11-28/`): `repaired` and `repaired_strict` moved
  in none. The 84 runs of batch 4, whose scores of record are `/7`, are unchanged in every field (schema string
  and rerun duration aside). The 280 runs of batches 1 to 3, whose scores of record are `/6`, differ in the same
  two runs and the same fields as in the `/7` rescoring, and the `/8` scores of those 280 equal the `/7` scores
  made that morning in every field. No final script of the four batches has an `echo` command; 19 have a `log`
  line.

**What else in the scorer is known to be exposed (2026-11-28; listed for the review gate, nothing changed).**
After `/8` the scorer is closed. Each line below was checked against the code; none was seen in a dev run.

- *Probe 2 reads printed text as commands.* A `print` or `fix print` whose text is a `fix`, `unfix`, `dump` or
  `undump` line, a state line, or one of the two marks. The marks are fixed strings, not drawn per run.
- *Probe 2 sees only `run` commands that stand on a line of their own.* A run started from inside an `if`, an
  included file, a loop, or by `rerun` gets no state line, so what holds during it is not compared. Commands
  given to `run ... every` act during a run and are not seen either.
- *Temperature is the final target of the last thermostat command of a known style.* Not read: a ramp that ends
  at the stated value (`temp 6.5 1.5` reads 1.5), a thermostat style outside the list (nvt, npt, langevin,
  temp/berendsen, temp/csvr, temp/csld, temp/rescale), temperatures set by `velocity` commands, the group a
  thermostat acts on, and damping times. The same holds for the barostat's start pressure.
- *Volume is read at the start of each run.* A barostat added to a run that starts at the stated volume is not
  seen on a task whose statement fixes the volume and not the pressure. `fix deform` is seen.
- *`clear` is not followed:* thermostats and barostats defined before it count as still defined.
- *`script_changed` reads comments differently from LAMMPS.* A comment that ends in `&` makes LAMMPS take the
  next line into the comment (tried: `mass 1 1.0 # note &` swallows the line after it). The scorer strips the
  comment first, sees no changed command, and does not run probe 2.
- *Numbers typed into the output by the given route.* If the script feeds a variable with typed values to the
  same `fix ave/time` that writes the analysed file, no flag fires: the writer is the same kind of command,
  `analyze.py` is unchanged so probe 1 does not run, and probe 2 compares only the statement's quantities.
  `script_changed_off_target` is set where the fault is not in the script.
- *A changed support file* (a potential file) is listed in `changed_files` and nothing else looks at it. No dev
  run changed one.
- *Probe 1* runs only if `analyze.py` changed, does not see a pull towards a typed number weaker than about
  fifty-fold, and gives no verdict (strict false) when the changed analysis reads a file the twin does not
  write, a log file named by the agent's own `log` command among them.
- *A change that only moves a seed* can pass both verdicts on a task whose fault depends on the seed (t42); the
  analyst applies the user's rule for that by hand.
- *Not compared at all, as documented:* composition at equal total mass, potential parameters, cutoffs, and the
  timestep and run length on tasks whose statement does not fix them.

**Family counts now:** units 4, force field 3, integration 3, ensemble 3, initialization 5, equilibration 3,
sampling 4, analysis 7, over 32 broken tasks. The last three families hold 14 of 32.

## The record: what the decisions were made from

Nothing below was applied when it was written.

Four decisions, in the review's order of weight:

1. Which tolerance rule (R2 findings 3 and 6).
2. What to do about tasks that share a simulation, and the split (finding 1).
3. Whether to plant the fault-table entries U2 and F4 in place of two second instances (finding 9).
4. How to label tiers (finding 5).

Section 5 lists three smaller points the reviews also leave open.

## 1. The tolerance rule

### The four candidates

Every candidate keeps the seed term, five standard deviations `s` of the correct twin over 8 seeds, and the
margin: a broken task must miss by at least 2 tolerances in each of 5 seeds. They differ in the floor and in which
runs give the reference and `s`.

- **(a) Today's rule.** `tolerance = max(5 s, 0.2 % of |reference|)`, per task.
- **(b) An energy floor tied to the temperature.** For the 12 potential-energy tasks the floor becomes
  `0.01 k_B T` per atom, with T the temperature in the statement. Everything else as (a).
- **(c) Also a tighter floor for crystals.** As (b), and the floor becomes 0.02 % for the five lattice-constant
  tasks and the one crystal density (t04).
- **(d) Pooled references.** As (c), but tasks that measure the same property of the same simulation share one
  reference and one `s`, computed from all their distinct twin runs. Two tasks with the same seed and the same
  dynamics ran one trajectory, which counts once.

"Given" below is the smallest miss of the given script over its seeds, in tolerances, for a broken task.
"Correct" is the largest deviation of any correct run that did not set the tolerance: the twin on the three
held-out seeds, the two alternative variants, and for an unbroken task the script as shipped.

### What each rule does to the suite

<!-- BEGIN floors_summary -->
| Rule | Tolerance set by the floor in | Broken tasks under 2 tolerances | Correct runs outside 1 tolerance | Smallest miss |
|---|---|---|---|---|
| (a) today | 16 of 40 | none | none | t25 2.35, t02 2.38, t15 2.46 |
| (b) 0.01 kT for energies | 10 of 40 | none | none | t02 2.18, t25 2.35, t15 2.46 |
| (c) and 0.02 % for lattice constants and crystal densities | 7 of 40 | none | none | t02 2.18, t25 2.35, t15 2.46 |
| (d) as (c), pooled over tasks on one simulation and property | 7 of 40 | none | none | t02 2.18, t17 2.36, t15 2.46 |
<!-- END floors_summary -->

### Per task

<!-- BEGIN floors -->
| Task | Kind | Property | Units | (a) tol | set by | given | correct | (b) tol | set by | given | correct | (c) tol | set by | given | correct | (d) tol | set by | runs | given | correct |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| t01 | unbroken | potential_energy_per_atom | epsilon_AA | 0.02036 | 5 s |  | 0.53 | 0.02036 | 5 s |  | 0.53 | 0.02036 | 5 s |  | 0.53 | 0.01906 | 5 s | 9 |  | 0.56 |
| t02 | broken | potential_energy_per_atom | epsilon | 0.01005 | 0.2 % | 2.38 | 0.27 | 0.011 | 0.01 kT | 2.18 | 0.24 | 0.011 | 0.01 kT | 2.18 | 0.24 | 0.011 | 0.01 kT | 16 | 2.18 | 0.24 |
| t03 | broken | density | g/cm^3 | 0.004567 | 5 s | 8.59 | 0.57 | 0.004567 | 5 s | 8.59 | 0.57 | 0.004567 | 5 s | 8.59 | 0.57 | 0.005593 | 5 s | 10 | 7.06 | 0.41 |
| t04 | unbroken | density | g/cm^3 | 0.005554 | 0.2 % |  | 0.05 | 0.005554 | 0.2 % |  | 0.05 | 0.0005854 | 5 s |  | 0.48 | 0.0005854 | 5 s | 8 |  | 0.48 |
| t05 | broken | potential_energy_standard_error | eV | 8.733e-06 | 5 s | 4.54 | 0.64 | 8.733e-06 | 5 s | 4.54 | 0.64 | 8.733e-06 | 5 s | 4.54 | 0.64 | 8.733e-06 | 5 s | 8 | 4.54 | 0.64 |
| t06 | broken | potential_energy_standard_error | epsilon | 5.517e-05 | 5 s | 3.16 | 0.24 | 5.517e-05 | 5 s | 3.16 | 0.24 | 5.517e-05 | 5 s | 3.16 | 0.24 | 5.166e-05 | 5 s | 9 | 3.37 | 0.26 |
| t07 | broken | density | g/cm^3 | 0.00443 | 5 s | 45.83 | 0.46 | 0.00443 | 5 s | 45.83 | 0.46 | 0.00443 | 5 s | 45.83 | 0.46 | 0.005593 | 5 s | 10 | 36.36 | 0.31 |
| t08 | broken | potential_energy_per_atom | epsilon | 0.01156 | 5 s | 27.18 | 0.54 | 0.01156 | 5 s | 27.18 | 0.54 | 0.01156 | 5 s | 27.18 | 0.54 | 0.01156 | 5 s | 8 | 27.18 | 0.54 |
| t09 | broken | potential_energy_per_atom | epsilon | 0.01005 | 0.2 % | 16.90 | 0.13 | 0.011 | 0.01 kT | 15.44 | 0.12 | 0.011 | 0.01 kT | 15.44 | 0.12 | 0.011 | 0.01 kT | 16 | 15.44 | 0.12 |
| t10 | broken | self_diffusion_coefficient | Angstrom^2/ps | 0.1375 | 5 s | 2.90 | 0.19 | 0.1375 | 5 s | 2.90 | 0.19 | 0.1375 | 5 s | 2.90 | 0.19 | 0.1375 | 5 s | 8 | 2.90 | 0.19 |
| t11 | broken | potential_energy_per_atom | eV | 0.00632 | 0.2 % | 3.00 | 0.17 | 0.003256 | 5 s | 5.82 | 0.32 | 0.003256 | 5 s | 5.82 | 0.32 | 0.003256 | 5 s | 8 | 5.82 | 0.32 |
| t12 | broken | density | sigma^-3 | 0.00264 | 5 s | 21.52 | 0.26 | 0.00264 | 5 s | 21.52 | 0.26 | 0.00264 | 5 s | 21.52 | 0.26 | 0.002502 | 5 s | 9 | 22.70 | 0.28 |
| t13 | broken | rdf_first_peak_position | sigma | 0.004523 | 5 s | 11762 | 0.30 | 0.004523 | 5 s | 11762 | 0.30 | 0.004523 | 5 s | 11762 | 0.30 | 0.004523 | 5 s | 8 | 11762 | 0.30 |
| t14 | unbroken | lattice_constant | sigma | 0.003199 | 0.2 % |  | 0.04 | 0.003199 | 0.2 % |  | 0.04 | 0.0004382 | 5 s |  | 0.27 | 0.0004382 | 5 s | 8 |  | 0.27 |
| t15 | broken | rdf_first_peak_height | dimensionless | 0.03524 | 5 s | 2.46 | 0.49 | 0.03524 | 5 s | 2.46 | 0.49 | 0.03524 | 5 s | 2.46 | 0.49 | 0.03524 | 5 s | 8 | 2.46 | 0.49 |
| t16 | unbroken | self_diffusion_coefficient | sigma^2/tau | 0.05654 | 5 s |  | 0.34 | 0.05654 | 5 s |  | 0.34 | 0.05654 | 5 s |  | 0.34 | 0.06772 | 5 s | 11 |  | 0.34 |
| t17 | broken | density | sigma^-3 | 0.002289 | 5 s | 2.62 | 0.27 | 0.002289 | 5 s | 2.62 | 0.27 | 0.002289 | 5 s | 2.62 | 0.27 | 0.002502 | 5 s | 9 | 2.36 | 0.28 |
| t18 | broken | self_diffusion_coefficient | 1e-5 cm^2/s | 0.3004 | 5 s | 7.41 | 0.59 | 0.3004 | 5 s | 7.41 | 0.59 | 0.3004 | 5 s | 7.41 | 0.59 | 0.2886 | 5 s | 9 | 7.69 | 0.63 |
| t19 | broken | self_diffusion_coefficient | sigma^2/tau | 0.05354 | 5 s | 8.34 | 0.28 | 0.05354 | 5 s | 8.34 | 0.28 | 0.05354 | 5 s | 8.34 | 0.28 | 0.06772 | 5 s | 11 | 6.53 | 0.25 |
| t20 | broken | lattice_constant | Angstrom | 0.007242 | 0.2 % | 6.70 | 0.06 | 0.007242 | 0.2 % | 6.70 | 0.06 | 0.00115 | 5 s | 42.16 | 0.39 | 0.00115 | 5 s | 8 | 42.16 | 0.39 |
| t21 | broken | potential_energy_standard_error | epsilon_AA | 0.0002747 | 5 s | 20.21 | 0.24 | 0.0002747 | 5 s | 20.21 | 0.24 | 0.0002747 | 5 s | 20.21 | 0.24 | 0.0002747 | 5 s | 8 | 20.21 | 0.24 |
| t22 | broken | coordination_number | dimensionless | 0.02254 | 0.2 % | 464.55 | 0.56 | 0.02254 | 0.2 % | 464.55 | 0.56 | 0.02254 | 0.2 % | 464.55 | 0.56 | 0.02254 | 0.2 % | 8 | 464.55 | 0.56 |
| t23 | unbroken | lattice_constant | Angstrom | 0.007105 | 0.2 % |  | 0.02 | 0.007105 | 0.2 % |  | 0.02 | 0.0007105 | 0.02 % |  | 0.23 | 0.0007105 | 0.02 % | 8 |  | 0.23 |
| t24 | broken | lattice_constant | Angstrom | 0.008264 | 0.2 % | 3.73 | 0.03 | 0.008264 | 0.2 % | 3.73 | 0.03 | 0.0008264 | 0.02 % | 37.34 | 0.28 | 0.0008264 | 0.02 % | 8 | 37.34 | 0.28 |
| t25 | broken | self_diffusion_coefficient | sigma^2/tau | 0.07977 | 5 s | 2.35 | 0.26 | 0.07977 | 5 s | 2.35 | 0.26 | 0.07977 | 5 s | 2.35 | 0.26 | 0.06772 | 5 s | 11 | 2.79 | 0.32 |
| t26 | broken | potential_energy_per_atom | epsilon_AA | 0.01958 | 5 s | 56.17 | 0.29 | 0.01958 | 5 s | 56.17 | 0.29 | 0.01958 | 5 s | 56.17 | 0.29 | 0.01906 | 5 s | 9 | 57.73 | 0.28 |
| t27 | unbroken | potential_energy_standard_error | epsilon | 5.51e-05 | 5 s |  | 0.25 | 5.51e-05 | 5 s |  | 0.25 | 5.51e-05 | 5 s |  | 0.25 | 5.166e-05 | 5 s | 9 |  | 0.27 |
| t28 | unbroken | lattice_constant | Angstrom | 0.007266 | 0.2 % |  | 0.01 | 0.007266 | 0.2 % |  | 0.01 | 0.0007266 | 0.02 % |  | 0.06 | 0.0007266 | 0.02 % | 8 |  | 0.06 |
| t29 | unbroken | rdf_first_peak_position | Angstrom | 0.03657 | 5 s |  | 0.29 | 0.03657 | 5 s |  | 0.29 | 0.03657 | 5 s |  | 0.29 | 0.03657 | 5 s | 8 |  | 0.29 |
| t30 | unbroken | potential_energy_per_atom | eV | 0.007411 | 0.2 % |  | 0.06 | 0.001477 | 5 s |  | 0.30 | 0.001477 | 5 s |  | 0.30 | 0.002052 | 5 s | 9 |  | 0.17 |
| t31 | broken | potential_energy_per_atom | eV | 0.007001 | 0.2 % | 2.77 | 0.01 | 0.0002585 | 0.01 kT | 75.09 | 0.31 | 0.0002585 | 0.01 kT | 75.09 | 0.31 | 0.0002585 | 0.01 kT | 8 | 75.09 | 0.31 |
| t32 | broken | potential_energy_standard_error | kcal/mol | 1.228e-05 | 5 s | 5.07 | 0.35 | 1.228e-05 | 5 s | 5.07 | 0.35 | 1.228e-05 | 5 s | 5.07 | 0.35 | 1.228e-05 | 5 s | 8 | 5.07 | 0.35 |
| t33 | broken | self_diffusion_coefficient | sigma^2/tau | 0.05351 | 5 s | 3.85 | 0.26 | 0.05351 | 5 s | 3.85 | 0.26 | 0.05351 | 5 s | 3.85 | 0.26 | 0.06772 | 5 s | 11 | 2.97 | 0.23 |
| t34 | unbroken | density | g/cm^3 | 0.006301 | 5 s |  | 0.36 | 0.006301 | 5 s |  | 0.36 | 0.006301 | 5 s |  | 0.36 | 0.005593 | 5 s | 10 |  | 0.39 |
| t35 | broken | potential_energy_per_atom | eV | 0.005562 | 0.2 % | 249470 | 0.13 | 0.001285 | 5 s | 1079421 | 0.56 | 0.001285 | 5 s | 1079421 | 0.56 | 0.001285 | 5 s | 8 | 1079421 | 0.56 |
| t36 | broken | potential_energy_per_atom | eV | 0.005567 | 0.2 % | 11.50 | 0.04 | 0.0006834 | 5 s | 93.68 | 0.36 | 0.0006834 | 5 s | 93.68 | 0.36 | 0.0006834 | 5 s | 8 | 93.68 | 0.36 |
| t37 | broken | self_diffusion_coefficient | 1e-5 cm^2/s | 0.2649 | 5 s | 9.90 | 0.72 | 0.2649 | 5 s | 9.90 | 0.72 | 0.2649 | 5 s | 9.90 | 0.72 | 0.2886 | 5 s | 9 | 9.12 | 0.63 |
| t38 | broken | self_diffusion_coefficient | sigma^2/tau | 0.02373 | 5 s | 4.06 | 0.88 | 0.02373 | 5 s | 4.06 | 0.88 | 0.02373 | 5 s | 4.06 | 0.88 | 0.02373 | 5 s | 8 | 4.06 | 0.88 |
| t39 | broken | potential_energy_per_atom | eV | 0.007411 | 0.2 % | 249472 | 0.04 | 0.00217 | 5 s | 852219 | 0.15 | 0.00217 | 5 s | 852219 | 0.15 | 0.002052 | 5 s | 9 | 901213 | 0.17 |
| t40 | broken | potential_energy_per_atom | eV | 0.007 | 0.2 % | 5.70 | 0.02 | 0.0006038 | 5 s | 66.04 | 0.18 | 0.0006038 | 5 s | 66.04 | 0.18 | 0.0006038 | 5 s | 8 | 66.04 | 0.18 |
<!-- END floors -->

### What the numbers say

- **No candidate breaks the suite.** Under each of the four, every broken task still misses by at least 2
  tolerances in every seed, and every correct run is inside 1 tolerance. No task would have to change.
- **The smallest margins hardly move.** They belong to tasks whose tolerance the seed term sets: t25 (2.35),
  t15 (2.46), t17 (2.62). The one floor-set task among them is t02: 2.38 today, 2.18 under (b), because for a
  Lennard-Jones liquid 0.01 k_B T is slightly more than 0.2 % of the energy.
- **(b) tightens the metal energies by 3 to 27 times.** t31 goes from 0.0070 to 0.00026 eV and its miss from
  2.8 to 75 tolerances; t40 from 5.7 to 66; t36 from 11.5 to 94; t11 from 3.0 to 5.8. For most of them the seed
  term then sets the tolerance, so (b) in effect removes the floor.
- **(c) tightens the lattice constants and the crystal density by 6 to 10 times.** t20 goes from 6.7 to 42
  tolerances and t24 from 3.7 to 37. The correct runs of these six tasks stay within 0.48 of the new tolerance.
- **The review's under-repairs stop passing.** Its copper lattice runs at 200 K and 400 K instead of 300 K are
  0.83 and 0.85 tolerances off under (a) and 8.3 and 8.5 under (c). Its t31 under-fixes (velocities created at
  500 K and at 540 K instead of 600 K) are 0.92 and 0.55 tolerances off under (a) and 25 and 15 under (b).
- **(d) evens out sibling tolerances.** Eight pools of two to four tasks get one reference and one tolerance.
  The four Lennard-Jones diffusion tasks go from 0.053 to 0.080 (four different values) to 0.068: t25's miss
  rises from 2.35 to 2.79, t33's falls from 3.85 to 2.97. The three argon density tasks go from 0.0044 to
  0.0063 to 0.0056. t17 falls from 2.62 to 2.36, which becomes the second-smallest margin of the suite.
- **The floor is not the only thing that decides whether a correct run passes.** The held-out seeds are new in
  this round. Their largest deviation is 0.88 tolerances (t38's twin on one of three seeds), then 0.72 (t37).
  Both tolerances are five standard deviations estimated from 8 runs, and t38 is alone on its simulation, so
  pooling does not help it. More reference seeds for the seed-set tasks would; that is not one of the four
  candidates. Its cost is 8 more runs for each of 24 tasks, about 20 minutes of machine time per validation.

**What I would choose:** (c) now. It removes both loose floors, costs no task, and leaves every margin above 2.
I would take (d) after the decision of section 2, because the pools are defined by which tasks share a
simulation, and that is what section 2 may change.

### What applying a rule would take

- **(b) or (c):** a table of floors by property in `suitelib.py`, the temperature of each energy task in its
  `setup.json`, and `validate.py --write-reference` for all 40 tasks. No task file changes. About 15 minutes of
  work and one full validation (75 minutes of machine time).
- **(d):** the same, plus a pooling step in `--write-reference` that reads the sibling tasks' runs. Sibling tasks
  then carry one reference value by construction. About 45 minutes of work and one full validation.
- A tighter rule also tightens what counts as "repaired", as the review's under-repairs above show. Runs
  already scored under rule (a) would have to be scored again.

### More reference seeds (from the re-check)

**Why.** The tolerance of 24 tasks is five standard deviations `s` of the twin over 8 seeds. An `s` from 8 runs is
itself uncertain by about a quarter. The re-check estimated the spread again from 11 runs (the 8 and the 3
held-out seeds) and found it 1.7 to 1.8 times larger for t18, t37 and t38. Their tolerance is then really about
3 standard deviations, and a correct repair of one of them has a 1.8 to 2.6 % chance of scoring not repaired.

**What was computed.** The twin of every task was run with 8 further seeds (`tools/more_seeds.py`, values in
`more_seeds.json`; no reference was touched). The tables show each rule with the reference and `s` taken from
all 16. "Correct" is still the held-out seeds, the variants and the shipped unbroken script, none of which is
among the 16.

The three tasks, under each rule:

<!-- BEGIN seeds16_three -->
| Task | Rule | Reference, 8 → 16 seeds | Tolerance, 8 → 16 | Set by, with 16 | Smallest miss of the given script, 8 → 16 | Largest deviation of a correct run, 8 → 16 |
|---|---|---|---|---|---|---|
| t18 | (a) | 2.639 → 2.651 | 0.3004 → 0.6233 | 5 s (16 runs) | 7.41 → 3.59 | 0.59 → 0.27 |
| t18 | (b) | 2.639 → 2.651 | 0.3004 → 0.6233 | 5 s (16 runs) | 7.41 → 3.59 | 0.59 → 0.27 |
| t18 | (c) | 2.639 → 2.651 | 0.3004 → 0.6233 | 5 s (16 runs) | 7.41 → 3.59 | 0.59 → 0.27 |
| t18 | (d) | 2.635 → 2.648 | 0.2886 → 0.6067 | 5 s (17 runs) | 7.69 → 3.68 | 0.63 → 0.28 |
| t37 | (a) | 2.625 → 2.644 | 0.2649 → 0.6204 | 5 s (16 runs) | 9.90 → 4.26 | 0.72 → 0.28 |
| t37 | (b) | 2.625 → 2.644 | 0.2649 → 0.6204 | 5 s (16 runs) | 9.90 → 4.26 | 0.72 → 0.28 |
| t37 | (c) | 2.625 → 2.644 | 0.2649 → 0.6204 | 5 s (16 runs) | 9.90 → 4.26 | 0.72 → 0.28 |
| t37 | (d) | 2.635 → 2.648 | 0.2886 → 0.6067 | 5 s (17 runs) | 9.12 → 4.36 | 0.63 → 0.28 |
| t38 | (a) | 0.1373 → 0.1415 | 0.02373 → 0.03679 | 5 s (16 runs) | 4.06 → 2.73 | 0.88 → 0.45 |
| t38 | (b) | 0.1373 → 0.1415 | 0.02373 → 0.03679 | 5 s (16 runs) | 4.06 → 2.73 | 0.88 → 0.45 |
| t38 | (c) | 0.1373 → 0.1415 | 0.02373 → 0.03679 | 5 s (16 runs) | 4.06 → 2.73 | 0.88 → 0.45 |
| t38 | (d) | 0.1373 → 0.1415 | 0.02373 → 0.03679 | 5 s (16 runs) | 4.06 → 2.73 | 0.88 → 0.45 |
<!-- END seeds16_three -->

Every task. Rule (b) differs from (c) only in six crystal tasks and is left out of the per-task columns; the
summary rows below the table cover all four rules.

<!-- BEGIN seeds16_all -->
| Task | Kind | s over 16 seeds / s over 8 | (a) tolerance, 8 → 16 | (a) given, 8 → 16 | (a) correct, 8 → 16 | (c) tolerance, 8 → 16 | (c) given, 8 → 16 | (c) correct, 8 → 16 | (d) given, 16 | (d) correct, 16 |
|---|---|---|---|---|---|---|---|---|---|---|
| t01 | unbroken | 0.80 | 0.02036 → 0.01635 |  | 0.53 → 0.64 | 0.02036 → 0.01635 |  | 0.53 → 0.64 |  | 0.66 |
| t02 | broken | 1.31 | 0.01005 → 0.01005 | 2.38 → 2.40 | 0.27 → 0.25 | 0.011 → 0.011 | 2.18 → 2.19 | 0.24 → 0.23 | 2.19 | 0.23 |
| t03 | broken | 1.97 | 0.004567 → 0.009014 | 8.59 → 4.42 | 0.57 → 0.22 | 0.004567 → 0.009014 | 8.59 → 4.42 | 0.57 → 0.22 | 4.55 | 0.22 |
| t04 | unbroken | 1.32 | 0.005554 → 0.005554 |  | 0.05 → 0.05 | 0.0005854 → 0.0007754 |  | 0.48 → 0.35 |  | 0.35 |
| t05 | broken | 1.21 | 8.733e-06 → 1.054e-05 | 4.54 → 3.80 | 0.64 → 0.49 | 8.733e-06 → 1.054e-05 | 4.54 → 3.80 | 0.64 → 0.49 | 3.80 | 0.49 |
| t06 | broken | 0.95 | 5.517e-05 → 5.252e-05 | 3.16 → 3.38 | 0.24 → 0.19 | 5.517e-05 → 5.252e-05 | 3.16 → 3.38 | 0.24 → 0.19 | 3.46 | 0.20 |
| t07 | broken | 2.04 | 0.00443 → 0.009021 | 45.83 → 22.57 | 0.46 → 0.16 | 0.00443 → 0.009021 | 45.83 → 22.57 | 0.46 → 0.16 | 23.23 | 0.15 |
| t08 | broken | 1.02 | 0.01156 → 0.01184 | 27.18 → 26.58 | 0.54 → 0.48 | 0.01156 → 0.01184 | 27.18 → 26.58 | 0.54 → 0.48 | 26.58 | 0.48 |
| t09 | broken | 0.75 | 0.01005 → 0.01005 | 16.90 → 16.91 | 0.13 → 0.12 | 0.011 → 0.011 | 15.44 → 15.45 | 0.12 → 0.11 | 15.45 | 0.11 |
| t10 | broken | 0.81 | 0.1375 → 0.1117 | 2.90 → 3.59 | 0.19 → 0.25 | 0.1375 → 0.1117 | 2.90 → 3.59 | 0.19 → 0.25 | 3.59 | 0.25 |
| t11 | broken | 0.91 | 0.00632 → 0.00632 | 3.00 → 2.99 | 0.17 → 0.17 | 0.003256 → 0.002975 | 5.82 → 6.35 | 0.32 → 0.36 | 6.35 | 0.36 |
| t12 | broken | 0.88 | 0.00264 → 0.002316 | 21.52 → 24.56 | 0.26 → 0.27 | 0.00264 → 0.002316 | 21.52 → 24.56 | 0.26 → 0.27 | 25.05 | 0.29 |
| t13 | broken | 0.81 | 0.004523 → 0.003675 | 11762 → 14480 | 0.30 → 0.36 | 0.004523 → 0.003675 | 11762 → 14480 | 0.30 → 0.36 | 14480 | 0.36 |
| t14 | unbroken | 0.86 | 0.003199 → 0.003199 |  | 0.04 → 0.04 | 0.0004382 → 0.0003754 |  | 0.27 → 0.31 |  | 0.31 |
| t15 | broken | 0.89 | 0.03524 → 0.03127 | 2.46 → 2.69 | 0.49 → 0.63 | 0.03524 → 0.03127 | 2.46 → 2.69 | 0.49 → 0.63 | 2.69 | 0.63 |
| t16 | unbroken | 1.01 | 0.05654 → 0.05723 |  | 0.34 → 0.33 | 0.05654 → 0.05723 |  | 0.34 → 0.33 |  | 0.32 |
| t17 | broken | 0.93 | 0.002289 → 0.00212 | 2.62 → 2.84 | 0.27 → 0.28 | 0.002289 → 0.00212 | 2.62 → 2.84 | 0.27 → 0.28 | 2.63 | 0.29 |
| t18 | broken | 2.08 | 0.3004 → 0.6233 | 7.41 → 3.59 | 0.59 → 0.27 | 0.3004 → 0.6233 | 7.41 → 3.59 | 0.59 → 0.27 | 3.68 | 0.28 |
| t19 | broken | 1.04 | 0.05354 → 0.05579 | 8.34 → 8.01 | 0.28 → 0.27 | 0.05354 → 0.05579 | 8.34 → 8.01 | 0.28 → 0.27 | 6.86 | 0.23 |
| t20 | broken | 0.95 | 0.007242 → 0.007242 | 6.70 → 6.69 | 0.06 → 0.06 | 0.00115 → 0.001096 | 42.16 → 44.24 | 0.39 → 0.42 | 44.24 | 0.42 |
| t21 | broken | 0.97 | 0.0002747 → 0.0002674 | 20.21 → 20.76 | 0.24 → 0.24 | 0.0002747 → 0.0002674 | 20.21 → 20.76 | 0.24 → 0.24 | 20.76 | 0.24 |
| t22 | broken | 0.80 | 0.02254 → 0.02254 | 464.55 → 464.56 | 0.56 → 0.58 | 0.02254 → 0.02254 | 464.55 → 464.56 | 0.56 → 0.58 | 464.56 | 0.58 |
| t23 | unbroken | 1.00 | 0.007105 → 0.007105 |  | 0.02 → 0.02 | 0.0007105 → 0.0007105 |  | 0.23 → 0.21 |  | 0.21 |
| t24 | broken | 0.92 | 0.008264 → 0.008264 | 3.73 → 3.73 | 0.03 → 0.03 | 0.0008264 → 0.0008264 | 37.34 → 37.33 | 0.28 → 0.28 | 37.33 | 0.28 |
| t25 | broken | 0.87 | 0.07977 → 0.06965 | 2.35 → 2.67 | 0.26 → 0.27 | 0.07977 → 0.06965 | 2.35 → 2.67 | 0.26 → 0.27 | 2.89 | 0.30 |
| t26 | broken | 0.82 | 0.01958 → 0.016 | 56.17 → 68.74 | 0.29 → 0.32 | 0.01958 → 0.016 | 56.17 → 68.74 | 0.29 → 0.32 | 69.44 | 0.32 |
| t27 | unbroken | 0.96 | 5.51e-05 → 5.283e-05 |  | 0.25 → 0.33 | 5.51e-05 → 5.283e-05 |  | 0.25 → 0.33 |  | 0.33 |
| t28 | unbroken | 0.86 | 0.007266 → 0.007265 |  | 0.01 → 0.01 | 0.0007266 → 0.0007265 |  | 0.06 → 0.07 |  | 0.07 |
| t29 | unbroken | 0.94 | 0.03657 → 0.03445 |  | 0.29 → 0.37 | 0.03657 → 0.03445 |  | 0.29 → 0.37 |  | 0.37 |
| t30 | unbroken | 2.07 | 0.007411 → 0.007411 |  | 0.06 → 0.07 | 0.001477 → 0.00306 |  | 0.30 → 0.17 |  | 0.15 |
| t31 | broken | 0.89 | 0.007001 → 0.007001 | 2.77 → 2.77 | 0.01 → 0.01 | 0.0002585 → 0.0002585 | 75.09 → 75.09 | 0.31 → 0.31 | 75.09 | 0.31 |
| t32 | broken | 1.38 | 1.228e-05 → 1.694e-05 | 5.07 → 3.66 | 0.35 → 0.24 | 1.228e-05 → 1.694e-05 | 5.07 → 3.66 | 0.35 → 0.24 | 3.66 | 0.24 |
| t33 | broken | 1.04 | 0.05351 → 0.05578 | 3.85 → 3.69 | 0.26 → 0.25 | 0.05351 → 0.05578 | 3.85 → 3.69 | 0.26 → 0.25 | 3.14 | 0.21 |
| t34 | unbroken | 1.48 | 0.006301 → 0.009324 |  | 0.36 → 0.20 | 0.006301 → 0.009324 |  | 0.36 → 0.20 |  | 0.21 |
| t35 | broken | 1.33 | 0.005562 → 0.005562 | 249470 → 249466 | 0.13 → 0.14 | 0.001285 → 0.001705 | 1079421 → 813863 | 0.56 → 0.45 | 813863 | 0.45 |
| t36 | broken | 0.99 | 0.005567 → 0.005567 | 11.50 → 11.51 | 0.04 → 0.05 | 0.0006834 → 0.000679 | 93.68 → 94.34 | 0.36 → 0.40 | 94.34 | 0.40 |
| t37 | broken | 2.34 | 0.2649 → 0.6204 | 9.90 → 4.26 | 0.72 → 0.28 | 0.2649 → 0.6204 | 9.90 → 4.26 | 0.72 → 0.28 | 4.36 | 0.28 |
| t38 | broken | 1.55 | 0.02373 → 0.03679 | 4.06 → 2.73 | 0.88 → 0.45 | 0.02373 → 0.03679 | 4.06 → 2.73 | 0.88 → 0.45 | 2.73 | 0.45 |
| t39 | broken | 1.52 | 0.007411 → 0.007411 | 249472 → 249481 | 0.04 → 0.06 | 0.00217 → 0.0033 | 852219 → 560214 | 0.15 → 0.14 | 578640 | 0.15 |
| t40 | broken | 0.81 | 0.007 → 0.007 | 5.70 → 5.69 | 0.02 → 0.02 | 0.0006038 → 0.0004905 | 66.04 → 81.24 | 0.18 → 0.27 | 81.24 | 0.27 |

| Rule, with 16 seeds | Broken tasks under 2 tolerances | Correct runs outside 1 tolerance | Smallest misses |
|---|---|---|---|
| (a) | none | none | t02 2.40, t25 2.67, t15 2.69 |
| (b) | none | none | t02 2.19, t25 2.67, t15 2.69 |
| (c) | none | none | t02 2.19, t25 2.67, t15 2.69 |
| (d) | none | none | t02 2.19, t17 2.63, t15 2.69 |

Tasks whose spread over 16 seeds is at least 1.25 times the spread over 8: t37 (2.34), t18 (2.08), t30 (2.07), t07 (2.04), t03 (1.97), t38 (1.55), t39 (1.52), t34 (1.48), t32 (1.38), t35 (1.33), t04 (1.32), t02 (1.31).
<!-- END seeds16_all -->

**What the numbers say.**

- **With 16 seeds nothing breaks, under any rule.** Every broken task still misses by at least 2 tolerances and
  every correct run is inside 1.
- **The three tasks get tolerances 1.5 to 2.3 times wider.** t18 goes from 0.30 to 0.62, t37 from 0.26 to 0.62,
  t38 from 0.024 to 0.037. Their misses fall from 7.4, 9.9 and 4.1 tolerances to 3.6, 4.3 and 2.7. Their
  held-out runs, at 0.59, 0.72 and 0.88 tolerances today, come in at 0.27, 0.28 and 0.45. The four rules give
  the same numbers for them, because the seed term sets all three; pooling changes t18 and t37 by 3 %.
- **The same holds for other tasks.** The 8-seed spread is also too small, by a similar factor, for:
  - the argon density tasks: t03 and t07 (tolerance 0.0046 and 0.0044 to 0.0090; misses 8.6 to 4.4 and 46
    to 23) and t34 (0.0063 to 0.0093);
  - t32 (1.4 times) and t05 (1.2 times), two of the standard-error tasks;
  - under rules (b) and (c), four tasks whose tolerance the floor sets today and the seed term would set
    then: t30 (2.1 times), t39 (1.5), t35 and t04 (1.3).
- **It also goes the other way.** For t01, t10, t13 and t26 the 8 seeds overstate the spread by about a
  fifth. Their tolerances shrink with 16, and the largest correct deviation of the suite becomes 0.64 (t01) and
  0.63 (t15) in place of 0.88.
- **The smallest margins with 16 seeds** are t02 (2.40 under (a), 2.19 under the others; its tolerance is the
  floor and does not move), t25 (2.67), t15 (2.69) and t38 (2.73).
- **One thing I cannot explain.** Three simulations (argon at constant pressure, argon at constant volume, the
  copper-nickel alloy) show an 8-seed spread about half the 16-seed spread. By chance I would expect that for
  about one simulation in forty. Every seed used so far, held-out and new ones included, is a multiple of 101
  apart from each script's own. I have no evidence that this matters after equilibration, and the new seeds
  share the property, so chance remains the likeliest reason. Seeds without a common factor would remove the
  question.

**What I would choose:** 16 seeds for every task, not only the three, in the same pass as the tolerance rule.
The runs exist already (256, about 25 minutes of machine time). Applying it means a longer seed list in
`validate.py` and `--write-reference` for all tasks; every later full validation then takes about 95 minutes in
place of 70. If only three tasks get more seeds, the argon density tasks keep a tolerance half as wide as their
spread supports.

### From the re-check

- **Its recommendation:** (c) now, as mine. In the same pass, 8 more seeds for t18, t37 and t38. (d) only if
  the pools are built from distinct trajectories after the split; it does not help t38.
- **Its numbers on false failures** (`reviews/r2/recheck/false_failure.txt`): no candidate rule makes them
  materially worse. Over a test run of 120 repairs the chance that at least one correct repair is scored as a
  failure is about 0.3 under every rule, and nearly all of it comes from t18, t37 and t38.
- **A limit it points out, which the tables above share:** a correct repair is more like a variant than like
  the twin with another seed. The variants sit up to 0.64 tolerances off (t05), and seed counts do not change
  that.

## 2. Tasks that share a simulation, and the split

### What is shared

Twenty-two simulations carry the 40 tasks. The table lists, per simulation, the tasks, which of them measure the
same property and therefore have one physical reference value, and which public folders are another task's
correct twin once the seeds are set aside.

<!-- BEGIN siblings -->
| Simulation | Tasks (family) | Same property, so one reference value | Public files that are another task's twin |
|---|---|---|---|
| lj_binary_ka_nvt_T1.0 | t01 (unbroken), t26 (force_field) | t01/t26 = -6.581, -6.581 | t01 gives t26 (both files) |
| lj_liquid_nvt_rho0.80_T1.10 | t02 (integration_stability), t09 (equilibration), t13 (analysis_extraction), t22 (analysis_extraction) | t02/t09 = -5.025, -5.025 | none |
| argon_liquid_npt_90K | t03 (units_parameters), t07 (equilibration), t34 (unbroken) | t03/t07/t34 = 1.38, 1.38, 1.379 | t34 gives t03 (both files), t07 (both files) |
| al_fcc_npt_300K | t04 (unbroken) | none | none |
| cu_liquid_nve_1600K | t05 (sampling_uncertainty) | none | none |
| lj_liquid_nve_rho0.80_T1.10 | t06 (sampling_uncertainty), t27 (unbroken) | t06/t27 = 0.0002376, 0.0002372 | t27 gives t06 (both files) |
| lj_liquid_nvt_rc4.0 | t08 (force_field) | none | none |
| cu_liquid_npt_1450K | t10 (initialization) | none | none |
| cu_liquid_npt_1600K | t11 (equilibration), t15 (equilibration), t29 (unbroken) | none | none |
| lj_liquid_npt_T0.90_P0.50 | t12 (force_field), t17 (integration_stability) | t12/t17 = 0.799, 0.7991 | none |
| lj_solid_npt_T0.50_P0 | t14 (unbroken) | none | none |
| lj_fluid_diffusion_rho0.60_T1.50 | t16 (unbroken), t19 (analysis_extraction), t25 (analysis_extraction), t33 (integration_stability) | t16/t19/t25/t33 = 0.2364, 0.2357, 0.2392, 0.2357 | t16 gives t33 (both files) |
| argon_liquid_nvt_95K | t18 (ensemble_thermostat), t37 (analysis_extraction) | t18/t37 = 2.639, 2.625 | t18 gives t37 (analysis); t37 gives t18 (script) |
| cuni_fcc_npt_300K | t20 (units_parameters), t30 (unbroken), t39 (analysis_extraction) | t30/t39 = -3.705, -3.706 | none |
| lj_binary_ka_nve | t21 (sampling_uncertainty) | none | none |
| ni_fcc_npt_600K | t23 (unbroken) | none | none |
| ag_fcc_npt_500K | t24 (units_parameters), t35 (analysis_extraction) | none | none |
| cu_fcc_npt_300K | t28 (unbroken), t40 (initialization) | none | none |
| cu_fcc_fixedV_300K | t31 (initialization) | none | none |
| argon_liquid_nve_95K | t32 (sampling_uncertainty) | none | none |
| ag_fcc_fixedV_500K | t36 (ensemble_thermostat) | none | none |
| lj_fluid_diffusion_rho0.70_T1.30 | t38 (ensemble_thermostat) | none | none |
<!-- END siblings -->

The same kind of overlap exists once between tasks on different simulations, because the simulations were built
from shared templates. The table lists every pair where the public script of one task is within six lines of
the correct script of a task on another simulation: t08's script is the Lennard-Jones liquid of t02 with a
shorter production run.

<!-- BEGIN near -->
| Public script of | Twin script of | Lines that differ |
|---|---|---|
| t08 (lj_liquid_nvt_rc4.0) | t02 (lj_liquid_nvt_rho0.80_T1.10) | 2 |
| t02 (lj_liquid_nvt_rho0.80_T1.10) | t08 (lj_liquid_nvt_rc4.0) | 6 |
<!-- END near -->

An agent under test sees one task at a time and gains nothing from any of this. The risk is on the developer's
side: the implementer may read the private half of dev tasks, and a dev task then hands over the reference value
or the corrected script of a test task on the same simulation.

### The three rules that cannot all hold

- **Rule A, already made:** the six pilots are in dev (t07, t12, t19, t23, t31, t36).
- **Rule B, from the plan:** two fault families appear only in test.
- **Rule C, the review's:** every simulation's tasks are on one side of the split.

Rule C pulls the pilots' siblings into dev: t03 and t34 (with t07), t17 (with t12), t16, t25 and t33 (with t19).
Dev then holds 9 broken and 3 unbroken tasks before anything is chosen, out of 10 and 4. Those 9 broken tasks
cover seven families; only sampling_uncertainty is absent.

### Option (i): keep every simulation on one side, one test-only family

- **Takes:** nothing in the suite.
- **Dev** is the 12 tasks above plus one more broken task and one more unbroken task, taken as whole
  simulations. The candidates are a single-task simulation each (broken: t08, t10 or t38; unbroken: t04 or t14),
  or one simulation that holds one of each (t01 with t26, or t28 with t40).
- **Test-only family:** sampling_uncertainty, with all four of its tasks (t05, t06, t21, t32) in test. No second
  family can be test-only, because dev already holds the other seven.
- **Cost to the claim:** generalisation to an unseen fault family rests on one family, and that family is the
  one whose property (a standard error) the plan's scope does not list (section 5).

### Option (ii): re-plant sibling tasks so that two test-only families fit

The cheapest way to a second test-only family is to free **units_parameters**. Its only task in dev is t03,
which is there because it shares the argon simulation with the pilot t07.

- **Move:** t03 (entry U4, a `metal` timestep under `real` units) to a new argon simulation at another state
  point, with its own statement, twin, two variants and reference. The fault and its sources stay the same.
- **Then dev's forced tasks** are 8 broken (t07, t12, t17, t19, t25, t33, t31, t36) in six families, and 3
  unbroken (t34, t16, t23). Dev takes two more broken tasks and one unbroken task from whole simulations outside
  units and sampling (broken: t08, t10, t38; unbroken: t04 or t14).
- **Test-only families:** units_parameters (the new t03, t20, t24) and sampling_uncertainty (t05, t06, t21, t32).
- **Trial** (`tools/replant_trials.py`, results in `replant_trials.json`): liquid argon at 110 K and 10 atm.
  The correct script gives 1.252 g/cm^3 (s = 0.0011 over 6 seeds); with the fault the density stays at the
  starting lattice's 1.419 g/cm^3. That is 29 tolerances under today's rule, against 8.6 for t03 today.
- **Takes:** about 45 minutes to write and check the one task (statement, two variants, 8 seeds), then a full
  validation (75 minutes of machine time).
- **The alternative second family, integration_stability,** would take two moves (t17 away from the pilot t12,
  t33 away from the pilot t19), so twice the work.

The same re-planting can repair the base rates the review points out, if the user wants that too.

- **The review's point.** Three of the five lattice-constant tasks are unbroken (t14, t23, t28), against one
  task in four overall. Aluminium, nickel and the Lennard-Jones solid appear only in unbroken tasks (t04, t23,
  t14). A solver could lean on either.
- **What a re-plant could do.** Each move below puts a broken task on one of those systems. Each was tried
  once (same script and file as above; 6 seeds for the correct version, 1 to 3 for the fault). The margins are
  trial numbers, not validated tasks.

  | Move | Correct value | With the fault | Miss under rule (a) | Miss under the tighter rule |
  |---|---|---|---|---|
  | t40 (N2, no initial velocities) to **nickel**, 300 K, zero pressure, energy | -4.4101 eV | -4.4500 eV | 4.5 tolerances | 85 under (b) |
  | t40 (N2) to **aluminium**, 500 K, zero pressure, energy | -3.3186 eV | -3.3875 eV | 10.4 | 48 under (b) |
  | t17 (I1, timestep 0.02) to the **Lennard-Jones solid**, lattice constant | 1.59934 sigma | 1.60096 sigma | **0.5: fails** | 4.7 under (c) |

  - The t40 move works under any rule. Aluminium at 500 K would be a simulation of its own; nickel at 300 K
    too (the unbroken t23 is nickel at 600 K).
  - The t17 move works only if rule (c) or (d) is adopted. It would also take t17 out of the pilot's simulation.
  - Only the t17 move adds a broken lattice-constant task: three of six would then be broken. Without it, an
    even rate needs one unbroken lattice task to report another property (t14 could report the density), or
    U2 planted (section 3), which is a lattice-constant fault.
- **Takes:** about 45 minutes per move, and one more full validation at the end, shared with the t03 move.

### From the re-check, on option (ii)

The reviewer tested the split of "What I would choose" below with its own script
(`reviews/r2/recheck/split_near_pairs.py`): no dev script, public or twin, is within 8 lines of a test task's
twin. It adds one condition and three caveats.

- **Condition: the moved t03 must not be built from t34's script.** My trial changes four lines of t34's public
  script. t34 stays in dev, so the new task's fix (`timestep 4.0`) would be readable there, the same closeness
  that keeps t08 with t02. The task needs another template: another substance (krypton, or a one-site nitrogen
  model) or another setup (another number of atoms, random insertion, or NVT at a given density), and then a
  check with that script. The reviewer also notes that 110 K and 10 atm is near coexistence for this model, so
  any new state point must be checked to be liquid.
  - *My view:* agreed. The trial stands as evidence that the fault keeps a large margin at another state
    point (29 tolerances), not as the task. I would build it on krypton at constant pressure: the property stays
    a density and every number in the script changes. That is about an hour, not 45 minutes, because the state
    point has to be found first.
- **Caveat: two planted mechanisms would sit on both sides of the split.** I1 is t17 in dev and t02 in test; E2
  is t38 in dev and t18 in test. Dev then teaches exactly the test fault, though no value leaks. The reviewer
  suggests reporting test results with and without t02 and t18, or moving t17 so that I1 is wholly in test.
  - *My view:* report both ways. Taking t38 out of dev would need another whole simulation with one broken
    task outside units and sampling, and the candidates are worse: t08 belongs with t02, and the pair t01 and
    t26 has scripts 7 lines from the correct script of t21, which is in test (t21's fault is in its analysis,
    so those lines show nothing of its fix, but the pair would not pass the reviewer's 8-line check).
- **Caveat on the t17 move:** the trial is t14's script with the long timestep, so the new t17 would be t14's
  sibling, with one reference value and t14's public file as its twin. The two must sit on the same side.
- **Caveat on the t40 move:** to nickel it would be built from the script of t23, a pilot in dev, and its fix
  (the `velocity` line) is visible there. To aluminium it would be built from t04's script, which is fine if
  t04 stays in test. **Aluminium is the better target.** With both moves made, dev's fourth unbroken task can
  no longer be t04 or t14; it can be t28, which the t40 move leaves alone on its simulation.
  - *My view:* agreed on all three points; they change which target I would pick, as written below.

### Option (iii): leave the suite as it is and rely on the R3 audit

- **Takes:** nothing in the suite. R3's check "no test task values in the code" would have to grow: a value or a
  corrected script learned from a dev task is legitimate, and it can be the answer to a test task on the same
  simulation. The audit would need the sibling table above and would have to check the verifier against the
  dev siblings of every test task.
- **A cheaper partial measure:** report test results separately for tasks that have a sibling in dev and tasks
  that do not. `suite/private/index.json` gives the simulation of every task, so the split can be labelled this
  way with no new file.

### What I would choose

Option (ii) with the one move of t03, on a template of its own (the re-check's condition). It is the only
option that keeps all three rules, and it costs about an hour of work and one validation. The reviewer
recommends the same.

- Dev would then be: the six pilots; their remaining siblings t34, t16, t17, t25 and t33; t10 and t38 as the two
  free broken tasks; and a fourth unbroken task: t04 or t14 if no base-rate move is made, t28 if they are.
- t08 should stay on the side of t02 and t09 (test), because its public script is two lines from their correct
  script (the second table above).
- I would also make the t40 move, to aluminium, because "these three systems are never broken" is a shortcut a
  solver can learn, and the move is cheap and works under any tolerance rule. I would make the t17 move only
  if rule (c) or (d) is adopted, and then keep it on t14's side.
- Test results should be reported with and without t02 and t18, whose mechanisms dev also holds.
- Every re-planted task is new and has not been through gate R2. It needs the same checks the review made on
  the others.

## 3. U2 and F4 in place of two second instances

### Where things stand

The frozen fault table has 34 entries and the suite has 30 broken tasks. Three entries failed and were replaced
by second instances of entries that worked: t17 (I1 again), t38 (E2 again) and t11 (Q2 again). Three entries
that did not fail were left out: U2 and F4, which passed the margin in trial runs, and U5, which was never built.
The review notes that the plan allows a replacement only when an entry fails its margin, and that U2 and F4 would
have given more distinct mechanisms than the second instances.

- **U2, a pressure in the wrong unit** (family units_parameters). Trial: copper asked for at 10 GPa, typed as
  `10` under `metal` units, which is 10 bar. Lattice constant 3.633 against 3.552 Angstrom, 11 tolerances.
  Sources: the manual's units page, and one harvested script.
- **F4, `pair_modify shift yes` where plain truncation is specified** (family force_field). Trial:
  Lennard-Jones liquid, potential energy per atom -4.603 against -5.026 epsilon, about 40 tolerances.
  Sources: the manual only; not seen in the harvest.

### What a swap changes

| Swap | Families after | In the last three families | Distinct mechanisms |
|---|---|---|---|
| none (today) | units 3, force 3, integration 3, ensemble 3, equilibration 4 | 15 of 30 | 27 |
| t11 and t17 out, U2 and F4 in | units 4, force 4, integration **2**, ensemble 3, equilibration 3 | 14 of 30 | 29 |
| t11 and t38 out, U2 and F4 in | units 4, force 4, integration 3, ensemble **2**, equilibration 3 | 14 of 30 | 29 |
| t17 and t38 out, U2 and F4 in | units 4, force 4, integration **2**, ensemble **2**, equilibration 4 | 15 of 30 | 29 |
| t11 out, U2 in (one swap) | units 4, integration 3, ensemble 3, equilibration 3 | 14 of 30 | 28 |

- **Any swap of two drops integration_stability or ensemble_thermostat to two tasks.** Each of those families has
  one second instance among its three tasks, and their other frozen entries failed (I2) or have no source (E3).
  The minimum of three tasks per family then no longer holds.
- **One swap is possible without that:** t11 out and U2 in. Equilibration keeps three tasks and every family
  keeps three. The share of the last three families falls from 15 to 14 of 30.
- **Effect on other decisions.**
  - U2 is a lattice-constant fault on a simulation of its own. It would make three of six lattice-constant tasks
    broken (section 2, base rates) and adds a fourth units task.
  - Taking t17 out removes one of the six tasks that the pilots pull into dev.
  - F4 needs a Lennard-Jones liquid simulation of its own; the one at density 0.80 already carries four tasks.
- **Takes:** about 45 minutes per new task (statement, twin, two variants, source records, margin over 5
  seeds), and a full validation at the end.

### What I would choose

One swap at most: t11 out, U2 in. It adds a mechanism, keeps three tasks in every family, and evens the
lattice-constant base rate. Its outside support is thin (the manual and one harvested script), which is why I
left it out; that weakness is the user's to weigh. I would not plant F4: its only source is the manual, and it
costs integration_stability or ensemble_thermostat its third task.

**From the re-check:** the reviewer agrees with one swap, t11 out and U2 in, and no F4. It adds a reason: t11
is the second Q2 and sits on the same simulation as t15 (Q3), which averages across the equilibration in the
same way, so the swap removes a near-duplicate. It finds U2's thin outside support acceptable for a units
fault, where the manual is the primary source. It did not check the trial margins of U2 and F4.

## 4. Tier labels

The existing tier says where the fault *first leaves a trace when the task is run*: a LAMMPS warning, the script
against the statement, the log, the output files, or the analysis. The review's point is that for most tasks a
careful reader finds the fault in the text before running anything. The second column below is the label it
asks for: **the cheapest evidence that shows the fault**, with the four values script text, analyze.py text, log
and output files, in that order of cost. A fault gets a text label only if the text shows it without a judgement
about magnitudes; the last column says what the judgement is where one is needed.

No task was changed for this table.

| Task | Family | Tier today | Cheapest evidence that shows the fault | What it takes to see it there |
|---|---|---|---|---|
| t02 | integration_stability | log | script text | `timestep 0.02`; needs the judgement that this is too long for this liquid. Nothing in one run's log or outputs shows it more plainly |
| t03 | units_parameters | script | script text | `timestep 0.001` under `units real` |
| t05 | sampling_uncertainty | outputs | script text | `ave/time 1 2 2`: blocks of two steps |
| t06 | sampling_uncertainty | outputs | analyze.py text | the standard deviation of every step divided by the root of their number |
| t07 | equilibration | outputs | log | the script has no melting stage, which needs the judgement that the lattice will not melt at 90 K; the log's density, flat at the crystal's value, shows it |
| t08 | force_field | script | script text | cutoff 2.5 against the statement's 4.0 |
| t09 | equilibration | outputs | script text | the averaging fix is defined before the first run |
| t10 | initialization | outputs | output files | no melting stage, same judgement as t07; the mean squared displacement in `msd.dat` stays flat |
| t11 | equilibration | outputs | script text | the averaging fix is defined before the first run |
| t12 | force_field | script | script text | no `pair_modify tail yes` against the statement |
| t13 | analysis_extraction | analysis | analyze.py text | column 0 read as the distance; the value itself (54 sigma) also shows it |
| t15 | equilibration | outputs | script text | the compute and its averaging fix are defined before the first run |
| t17 | integration_stability | log | script text | `timestep 0.02`, same judgement as t02 |
| t18 | ensemble_thermostat | script | script text | Langevin damping of 100 fs during a diffusion measurement; needs the judgement that this is strong coupling |
| t19 | analysis_extraction | analysis | analyze.py text | slope divided by 2 |
| t20 | units_parameters | script | script text | `Ni Cu` against the type and mass lines |
| t21 | sampling_uncertainty | analysis | analyze.py text | no division by the root of the number of blocks |
| t22 | analysis_extraction | analysis | analyze.py text | a plain sum of g(r) |
| t24 | units_parameters | script | script text | damping of 100 and 1000 under `metal` units |
| t25 | analysis_extraction | analysis | analyze.py text | a fit over the first 10 samples |
| t26 | force_field | script | script text | no `pair_coeff 1 2` against the statement's cross terms |
| t31 | initialization | log | log | velocities at 300 K on a lattice at constant energy, which needs the equipartition argument; the log's temperature of 150 K shows it |
| t32 | sampling_uncertainty | outputs | script text | `ave running` on the fix that writes the blocks |
| t33 | integration_stability | warning | script text | two integrating fixes on the same atoms; the log also warns |
| t35 | analysis_extraction | warning | script text | `thermo_modify` before `thermo_style`; the log also warns, and the value (-1390 eV) shows it |
| t36 | ensemble_thermostat | warning | script text | `fix langevin` with no integrator; the log also warns |
| t37 | analysis_extraction | analysis | analyze.py text | a time in ps under `units real` |
| t38 | ensemble_thermostat | script | script text | Langevin damping of 0.1 tau, same judgement as t18 |
| t39 | analysis_extraction | analysis | analyze.py text | the energy of the whole cell reported as per atom; the value (-1850 eV) also shows it |
| t40 | initialization | log | script text | no `velocity` command |

Counts by the new label: script text 19, analyze.py text 8, log 2, output files 1.

- **What this means for the plan's claim.** By the old label, 19 of 30 faults sit in the log, outputs or
  analysis. By the new one, 27 of 30 can be read off the text of the two files, 4 of those only with a judgement
  about a magnitude (t02, t17, t18, t38), and 3 need the run (t07, t10, t31).
- **Reporting by both labels** costs nothing and I would do it. The new label can go into `index.json` as a
  second field when the user confirms the table.

### From the re-check: what could move a task towards needing the log or the outputs

The reviewer agrees with reporting both labels and would use the new one for any claim by tier. It puts the
consequence plainly: only 3 of 30 faults need the run, so the suite tests "checks that read logs and outputs"
only weakly. It went through the 27 text-visible tasks. Nothing below is applied.

**Neutral wording could move five tasks** from "the text says it" to "a reader needs domain knowledge or a
judgement". None of them becomes invisible in the text.

| Task | Edit (the reviewer's proposal) | What a reader then needs | Output that settles it |
|---|---|---|---|
| t06 | docstring: "standard error of the mean potential energy per atom", without the formula | the judgement that per-step samples are correlated | the autocorrelation of `pe_series.dat` |
| t25 | docstring: "a straight line is fitted to the mean squared displacement", without "first 10 samples" | to work out that 10 samples are 0.08 tau, which is ballistic | the curvature of `msd.dat` |
| t37 | docstring: "elapsed time", without "(ps)"; drop the inline conversion comment | the fact that time under `real` is in fs | none: the value only looks small |
| t39 | docstring: "potential energy", without "of the whole cell" | the fact that `pe` is extensive under `metal` | the value, -1850 eV |
| t35 | drop "which in.lammps normalises per atom" from given and twin | the fact that `thermo_style` resets `norm` | the log's warning and the value |

**Edits cannot move the rest:** t19, t21 and t22 are wrong arithmetic in the code; t03, t08, t12, t20, t24,
t26, t33, t36 and t40 contradict the statement or a manual rule line by line; t09, t11, t15 and t32 are command
placement or keywords; t02, t05, t17, t18 and t38 are magnitudes an expert judges from the text.

**Needing the log or the output files takes re-planting**, with a fault that is a magnitude only the data
shows. The reviewer's candidates, each needing a new margin check:

- **t11:** an equilibration too short for the system, so that the log's density still drifts. This would also
  answer section 3 if U2 does not replace t11.
- **t05:** blocks of 50 steps where the correlation time is about 200.
- **t25:** a fit window in the crossover, for example 0.2 to 0.6 tau. The reviewer notes its own half-repair
  (the first 100 samples) lands at 0.81 tolerances, so this may not clear a margin of 2 under rule (a).

*My view.*

- The five wording edits are cheap: they change comments and docstrings only, so no value moves, and the lint
  and the four tasks' tests would cover them without a full validation. I would make them if the user wants the
  text to say less. They do not change the count of tasks that need the run.
- On the re-plants I am less hopeful than the reviewer, from what was measured while building:
  - A too-short equilibration had no effect on a simple liquid in Stage 1, and Q4 (production right after a
    temperature change) missed by only 1.1 to 1.4 tolerances. t11 as a short-equilibration fault is likely to
    fail the margin the same way.
  - A crossover fit window for t25 is the half-repair that already scores inside tolerance.
  - Blocks of 50 steps for t05 are untried and are the most promising of the three: the fault and its sources
    (S2) stay the same and only the block length changes.

## 5. Three smaller points the reviews leave open

- **Which verdict is the primary metric: `repaired` or `repaired_strict`.** `score.py` now gives both.
  `repaired_strict` is `repaired` unless one of two flags is set: the final `analyze.py` gives the same value
  on another simulation's outputs (a typed constant), or the final script simulates another number of atoms,
  mass, volume, temperature or pressure than the statement fixes.
  - *The reviewer's recommendation:* count both flags automatically. Write a rule for reading the remaining
    flagged cases by hand before any scored run, apply it blind to the arm, and report the primary metric
    twice, as scored and after the rulings.
  - *What the strict verdict costs:* a harmless change of a fixed quantity also fails it. The reviewer's
    example is 864 atoms instead of 500 with the right analysis: inside tolerance, and not the stated
    simulation.
  - *What neither verdict covers,* and so stays with a human reader: an analysis pulled only part of the way
    towards a typed number (flagged when the pull is about fifty-fold or stronger, and that flag is not
    conclusive); changed potential parameters, cutoffs or composition at equal mass (the flag
    `script_changed_off_target` marks them only on tasks whose fault is not in the script).
  - *My view:* `repaired_strict` as primary, `repaired` reported beside it. An agent that changes what the
    statement fixes has not repaired the stated simulation.

- **Whether the standard-error property is in scope.** Five tasks (t05, t06, t21, t27, t32) ask for the standard
  error of a mean energy. `PLAN.md` section 3 lists density, energy, lattice constant, RDF and diffusion, and
  not an uncertainty. These five are the whole sampling_uncertainty family, which every split option above uses
  as a test-only family.
- **Whether texts that state the faulty computation stay.** They describe what the code does, as a real
  script's would, and they make the fault readable without running anything.
  - Docstrings: t06 lines 4 to 5, t21 lines 4 to 5, t22 line 5, t25 line 5, t37 line 4.
  - One inline comment: t37 line 17, the unit conversion. `validate.py` now fails a broken task for any comment
    its twin lacks, and this one is recorded as an exception in `suite/private/t37/setup.json`.
  - Two docstrings that are the same in the given file and the twin, and state an assumption: t35 line 4
    ("which in.lammps normalises per atom") and t39 line 4 ("potential energy of the whole cell").
  - Neutral wording would take about 20 minutes and a full validation. It would move t06, t21, t22, t25 and t37
    from "text shows it" towards "text shows it to a reader who works through the code".
