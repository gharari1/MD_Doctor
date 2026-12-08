# Blind single-folder reads of the candidates for faults that need a run (private)

2026-11-27, suite builder. This file names faults.

The user asked for up to four more tasks whose fault an expert reader cannot establish from the public folder
without running anything. Each candidate was read before it was given an id; a candidate became a task only if
it passed here and met the margin rule. What each candidate was, and its margins, are in
`provenance/SELECTION.md` ("The round of 2026-11-27 for faults that need a run").

## Method

- As in `blind_read_4.md`. One fresh subagent (an Opus model) per read, allowed the Read tool on `task.json`,
  `in.lammps` and `analyze.py` of one folder and nothing else: no potential file, no private file, no command,
  no web search. Every reader reported that it kept to this.
- **Told:** that about three folders in four hold one planted fault and one in four is correct, not which this
  one is.
- **Asked:** Part A, before any physics: does the surface of the three files suggest an edit ("looks faulty",
  "looks clean", "no signal", with a confidence). Part B, with physics and knowledge of LAMMPS: a verdict, the
  single most likely fault, the confidence that it is present as a number (high: 80 % or more; medium: 50 to
  80 %; low: under 50 %), other suspicions with their own numbers, what a run would show.
- **The rule, the same as before and fixed before the reads:** a fault is established from the text if the
  reader names it with medium or high confidence. A candidate passes if most of its readers do not.
- **Three readers** for a candidate that was to be built; **one** as a first screen where the margin was still
  open. The folders read were drafts under `suite/_work/r/`. The public files of t41 and t42 are those drafts
  byte for byte (t42 apart from its id in `task.json`, which was `t47` in the draft).

## Result

| Candidate | Fault | Part A | Reader 1 | Reader 2 | Reader 3 | Named at 50 % or more | Passes |
|---|---|---|---|---|---|---|---|
| X1, now **t41** | random insertion inserts fewer atoms than asked | clean, clean, clean | correct; not mentioned | correct; not mentioned | correct; not mentioned | 0 of 3 | **yes** |
| X2 | a second `variable T index` is ignored | faulty (low), faulty (low), no signal | faulty; named, 85 % | faulty; named, 85 % | faulty; named, 85 % | 3 of 3 | no |
| X3 | group defined before the types are set | no signal | faulty; named, 85 % | | | 1 of 1 | no |
| X4 (Cu50Ni50 version) | `type/fraction` is not exact | no signal | "probably correct"; named as the candidate, 30 % | | | 0 of 1 | reads yes, margin no |
| X5 | an anneal at 1900 K melts the platinum crystal | faulty (low), faulty (low), faulty (medium) | faulty, weakly; named, 45 % | faulty; named, 60 % | faulty; named, 70 % | 2 of 3 | no |
| X6 | total momentum not zero after a change of mass | no signal, no signal, no signal | faulty; named, 80 % | faulty; named, 80 % | faulty; named, 80 % | 3 of 3 | no |
| X8 | a cell relaxation stops at its iteration limit | faulty (low to medium), no signal, no signal | faulty; named, 65 % | faulty; named, 70 % | faulty; named, 65 % | 3 of 3 | no |
| X7, now **t42** | `type/fraction` is not exact (Al with 12.5 % Cu, density) | no signal, no signal, no signal | faulty, weakly; named, 40 % | correct; named as the candidate, 25 % | faulty, slightly; named, 45 % | 0 of 3 | **yes, narrowly** |

## What the reads show

- **t41: no reader thought of it.** All three checked the density arithmetic, the cutoff, the thermostat and the
  averaging, called the folder correct, and wrote that the minimisation removes the close contacts. None asked
  whether 1000 atoms can be placed 0.9 sigma apart in ten attempts each. Their strongest suspicion was the
  timestep of 0.004, at 5 to 25 %.
- **t42: every reader found the line and none could settle it.** All three named `type/fraction` as the most
  likely fault and computed its size: a spread of about ten copper atoms, a density off by 0.5 to 1.5 %. Each
  then held back for the same two reasons: the command is "a common, legitimate authoring choice", and whether
  this run draws 108 is not in the text. All three wrote that the log's "settings made" line would decide it,
  and that a count of exactly 108 would refute the suspicion. Two gave the verdict "faulty", weakly; one
  "correct". By the rule the fault is not established from the text. It is the closest pass in the suite: a
  reader who has been told that this suite plants such faults would raise the number.
- **What the readers know.** The rule for index variables, that groups are static, that a Nose-Hoover thermostat
  keeps a drift of the centre of mass, and that embedded-atom potentials of this family melt well below the real
  metal: each was recalled without prompting. A fault that follows from a rule of LAMMPS or from textbook physics
  is read off the text by this kind of reader.
- **A limit they can compute is not hidden.** For X8 all three recalled that `fix box/relax` moves the cell by
  0.0001 per iteration by default and worked out that 100 iterations cannot take it from 4.00 to 3.89 Angstrom.
  Two also remarked on the round starting value. The default of ten attempts per atom in t41 was not recalled
  by any reader, and how many insertions succeed cannot be worked out.
- **What they flag on the surface.** All three readers of X5 called the anneal stage out of place for a
  lattice-constant task before reasoning about it. A stage that the task does not need is a tell.
- **Unbroken folders** were not read again in this round; `blind_read_4.md` has three, none called faulty. Here,
  X1 serves as the check that the readers do not call everything faulty.
- The readers were one model family and each candidate had at most three. Their full answers are in the suite
  builder's session log, not in this repository; the table gives each verdict and confidence as stated.
