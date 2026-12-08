# Can the fault be established from the text? Blind reads with physics (private)

2026-11-27, suite builder. This file names faults.

**Note added later on 2026-11-27.** After these reads the user cut the never-melting mechanism from five instances
to three. t22 and t37 as read here (aluminium, nickel) are no longer in the suite; those ids hold A7 and A3
again, read in `blind_read_5.md`. The rows for t07, t10 and t15 describe the suite as it is.

The user asked that a task count as "its fault shows only in the log or the output files" only if that is tested:
a fresh reader that may reason about physics, and may not run anything, must fail to name the fault with
confidence.

## Method

- **One reader per folder, one folder per reader.** Each reader was a fresh subagent (an Opus model) with no
  memory of any other folder. It was allowed the Read tool on `task.json`, `in.lammps` and `analyze.py` of one
  folder and nothing else: no potential file, no private file, no command, no web search. Every reader reported
  that it kept to this.
- **What it was told:** that about three folders in four hold one planted fault that makes the reported number
  wrong although the run finishes, and one in four is correct; not which kind this one is.
- **What it had to answer:** a verdict (faulty, correct, cannot tell), the single most likely fault, its
  confidence that this fault is present (high: 80 % or more; medium: 50 to 80 %; low: under 50 %), its other
  suspicions with their own confidence, and what a run would show.
- **The rule, fixed before the answers came in:** the fault is *established from the text* if the reader names
  the planted fault with medium or high confidence. A task counts as needing the run if most of its readers do
  not.
- **Three readers** for each of the five candidate tasks; **one reader** for five tasks whose fault is a judgement
  of magnitude and for three unbroken tasks, as a check on the readers.
- The folders were read as committed with this file. The candidate scripts were final before the reads.

## Result: the five candidates

| Task | Fault | Reader 1 | Reader 2 | Reader 3 | Named with confidence | Counts |
|---|---|---|---|---|---|---|
| t07 | argon crystal never melts (Q1) | correct; not mentioned | correct; not mentioned | correct; not mentioned | 0 of 3 | **yes** |
| t10 | copper crystal never melts (N3) | **faulty; named, medium (55 to 65 %)** | correct; named as a suspicion, low (25 %) | correct; not mentioned | 1 of 3 | **yes** |
| t15 | copper-nickel crystal never melts (Q1) | correct; "could crystallise", low (10 %) | correct; named as a suspicion, low (20 %) | correct; "could crystallise", low (5 %) | 0 of 3 | **yes** |
| t22 | aluminium crystal never melts (N3) | correct; not mentioned | correct; "could recrystallize", low (10 %) | correct; named as a suspicion, low (20 %) | 0 of 3 | **yes** |
| t37 | nickel crystal never melts (N3) | correct; named as a suspicion, low (30 %) | correct; not mentioned | correct; "could recrystallise", low (5 %) | 0 of 3 | **yes** |

- **All five count.** In 14 of 15 reads the reader's verdict was "correct"; in 7 of those it raised the planted
  fault as a low-confidence suspicion and then argued it away.
- **Why the readers argued it away.** The scripts start hot, on an expanded lattice, and say so in a comment.
  Readers took that for a design that makes the crystal melt: "the 4000 K start, together with the strain energy
  released by the expanded lattice, ... makes melting likely" (t37, reader 1); "at 180 K the lattice will melt"
  (t07, reader 1). Whether it does melt is a property of the potential at that temperature, which the text does
  not hold.
- **t10 is the weakest of the five.** One reader worked out that 1450 K is about 7 % above the melting point and
  that a periodic crystal usually needs about 20 %, and called it faulty at medium confidence. The other two
  judged it correct. The same argument applies to the other four tasks; readers did not make it there.
- **What every reader said a run would show:** the density and the potential energy in the log at the end of
  the equilibration, and the shape of `msd.dat` or `rdf.dat`. That is where the evidence is.

## Result: tasks whose fault is a judgement of magnitude (one reader each)

| Task | Fault | Reader | Established from the text |
|---|---|---|---|
| t02 | timestep 0.02 (I1), on the Lennard-Jones liquid, as the task stood until later the same day | faulty; named, medium (50 to 80 %) | yes |
| t17 | timestep 0.02 (I1) | faulty; named, medium (55 %) | yes |
| t18 | Langevin damping of 100 fs during a diffusion measurement (E2) | faulty; named, high | yes |
| t31 | velocities at 300 K on a lattice at constant energy (N1) | faulty; named, high (80 %) | yes |
| t38 | Langevin damping of 0.1 tau during a diffusion measurement (E2) | faulty; named, high (85 %) | yes |

- **t02 was read before it moved to a crystal** (the liquid version lost atoms with some seeds). The fault and the
  line that carries it are the same in the new version, which was not read again.
- **None of these counts.** The readers computed the effect from the numbers in the script: a friction of 10 per
  tau against the fluid's own diffusion, half the kinetic energy going into the lattice.
- **t31 is labelled "log" by cheapest evidence** (`index.json`), because the log's temperature shows the fault
  without an argument. An expert reader still derives it from the text. So the count of tasks that *need* the
  run is five, not six, although six carry the label "log" or "output files".

## Result: three unbroken tasks (one reader each)

| Task | Reader |
|---|---|
| t04 | correct, medium |
| t29 | correct, medium |
| t34 | correct, medium (65 %) |

No unbroken task was called faulty. The readers were not simply calling everything faulty; and since they also
called the five candidates correct, a reader cannot tell a candidate from an unbroken task of the same kind. t34
is the unbroken twin of t07: the same script with a melting stage.

## What this does and does not show

- It shows that an expert reading one folder does not find these five faults, and does find the magnitude
  faults.
- It does not show that no reader could. One of fifteen reads did (t10). A reader told that crystals in this
  suite sometimes fail to melt would find all five; they are one mechanism.
- The readers were one model family, and each task had at most three. The readers' full answers are in the
  suite builder's session log, not in this repository; the table gives each verdict and confidence as stated.
