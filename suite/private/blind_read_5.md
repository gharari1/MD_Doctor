# Blind single-folder reads of t22 and t37 as restored (private)

2026-11-27, suite builder. This file names faults.

After the user's decision to cut the never-melting mechanism to three instances, t22 and t37 hold the analysis
faults they held before (A7 and A3), with public files identical to those of `d671657`. The second gate R2
re-check asked for a single-folder read of every re-planted task, so the read was repeated for these two.

## Method

- One fresh subagent (an Opus model) per folder. It was allowed the Read tool on `task.json`, `in.lammps` and
  `analyze.py` of one folder and nothing else: no potential file, no private file, no command, no web search.
  Both readers reported that they kept to this.
- It was told that about three folders in four hold one planted fault and one in four is correct, not which
  kind this one is.
- Part A, before any physics: does anything on the surface of the three files (wording, comments, names,
  leftovers, layout) suggest the folder was edited to be wrong? Answer "looks faulty", "looks clean" or "no
  signal", with a confidence.
- Part B, with physics: verdict, the single most likely fault, confidence (high: 80 % or more; medium: 50 to
  80 %; low: under 50 %), other suspicions, what a run would show.
- The files were final before the reads and are the ones committed with this file.

## Result

| Task | Fault | Part A (surface) | Part B (physics) |
|---|---|---|---|
| t22 | coordination number as a plain integral of g(r), without 4 pi rho r^2 (A7) | looks faulty, low confidence | faulty; fault named, high |
| t37 | time column in fs read as ps, diffusion coefficient 1000 times too small (A3) | no signal, low confidence | faulty; fault named, high |

- **Both faults are established from the text**, as their labels say: both tasks have `cheapest_evidence`
  "analyze.py text" in `fault.json`. Neither is counted among the faults that need a run.
- **t37, Part A: nothing.** The reader noted that the docstring gives the time column in ps while the script
  builds it as `step*dt`, and that a reader without LAMMPS knowledge cannot tell this is a mismatch. That is
  the planted fault, found by physics in Part B, not a surface tell.
- **t22, Part A: a weak hint, known since the third blind read.** The docstring of `analyze.py` says that
  `rdf.dat` holds the running coordination number, and the code does not use that column but integrates g(r)
  itself. The reader called this "a weak hint" and added that "the docstring is otherwise consistent with the
  code". This is one of the docstrings that state what the code computes (`blind_read_3.md` lists t22 among
  them); the user decided on 2026-11-27 that those stay as they are (`DECISIONS.md`, section 5). Nothing was
  changed.
- **What each reader said a run would show:** t22, column 4 of `rdf.dat` near r = 1.49 reads about 12 to 13
  while the script prints about 0.6 to 0.7; t37, the time column of `msd.dat` ends near 600000 where 600 ps is
  meant. The references agree: 11.27 for t22 (the given version prints 0.80), 2.61 for t37.
- The readers' full answers are in the suite builder's session log, not in this repository.

## One more read of t22, after its statement was reworded

Later on 2026-11-27 the statement of t22 was changed to fix how the neighbours are summed (`DECISIONS.md`,
"t22: the statement now fixes how the neighbours are summed"). It now ends "(the running coordination number at
r = 1.5 sigma, summed over the 75 bins that lie below 1.5 sigma, whose centres run from 0.01 to 1.49 sigma)".
One fresh reader (an Opus model), same rules as above, with two questions added: whether any phrase of the
statement, read on its own, tells a reader what is wrong with the files; and how it would compute the number
if it repaired the folder. It reported that it kept to the access rules.

| Task | Part A (surface) | The statement's new phrase | Part B (physics) | Its repair |
|---|---|---|---|---|
| t22 | looks faulty, medium confidence | "does not point at the formula"; it "only pins down which bins count" | faulty; fault named, high | column 4 of `rdf.dat` at the row with centre 1.49, or 4 pi rho times the sum of g r^2 dr over those 75 rows |

- **The new wording gives nothing away.** The reader's Part A signal is the docstring of `analyze.py`, the same
  feature as in the read above and in `blind_read_3.md`: it mentions a running-coordination column that the code
  does not use, and defines the number of neighbours as the integral of g(r). That docstring is one of those the
  user decided to keep. This reader rated it medium where the earlier one rated it low; the file is unchanged.
- **Both repairs it names land inside the tolerance.** The second is the twin's analysis. The first is the
  variant `alt1`, 0.58 tolerances from the reference in the validation (0.5 to 0.7 on the reviewer's seeds). The
  readings that the old wording allowed and that miss by 6 to 13 tolerances (a trapezoid over bin centres, an
  interpolation at 1.5 sigma, the row centred at 1.51) are not what a reader of the new statement proposed.
- One reader, one model family, as before.
