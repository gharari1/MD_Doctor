# Blind read of the public folders, third round (private)

2026-11-27, suite builder. A fresh subagent (a Sonnet model) read `suite/tasks/t01` to `t40` and nothing else: no
private file, no review, no git history, no command run. It read the folders one at a time in a shuffled order
and recorded two verdicts per folder before opening the next: Pass A from surface features of that folder
alone, Pass C with physics. Pass B, across folders, came last. Its report is below, unchanged. This file scores
it against the `fault.json` records, so it names which tasks are broken.

The folders were read after the comment edits of this round to t09, t10, t11 and t15, and before the `task.json`
files of the six pilots were put in the common layout. That layout was one of its findings.

## Scored against the records

- **Pass A named no unbroken task, either way.** It called 15 tasks "looks faulty" and gave "no signal"
  for 25. All 15 are broken. The 25 hold all 10 unbroken tasks and
  15 broken ones (t02, t03, t05, t07, t10, t13, t17, t18, t24, t31, t33, t35, t37, t38, t40). It called no task "looks clean".
  (Its closing summary says "21 of 40"; its table has 15.)
- **What its 15 calls rest on:**
  - the fault itself, read against the statement or within the script: t08, t12, t20, t26, t32;
  - docstrings that state the faulty computation, which is the user's open decision (DECISIONS.md, section 5):
    t06, t21, t22, t25, t39;
  - the output commands placed before the equilibration, read against the docstring's "over the production
    run": t09, t11, t15, each at low confidence. This is the planted fault. No comment in these scripts now
    describes lines that are not under it;
  - the layout of `task.json`: t19 and t36, at low confidence. The six pilots' files were written by hand in
    a compact layout. **Fixed after this read**: all 40 files now have one layout, and the lint checks it.
- **t10 drew no signal in Pass A.** Its comment over the single constant-temperature stage now says what that
  stage is.
- **Pass C** called 12 tasks unbroken: the 10 unbroken ones, and t03 and t37, whose faults it missed. It was
  unsure about t10 and t13 and found the fault in the other 26.
- **Pass B, features across folders.** An agent under test sees one folder and cannot use these.
  - `# output:` comments only in t09, t11 and t15: a consequence of this round's edit, which gave the output
    commands a comment of their own in these three tasks and their twins.
  - `thermo_modify norm yes` only in t31, t35 and t36, all broken. In t31 and t36 (pilots) it is how the energy
    is made per atom; other tasks use `pe/atoms`. Evening it out would change code, not comments; left as it is.
  - The compact `task.json` of the six pilots: fixed, as above.
  - Docstrings that spell out the estimator or the fit: the open decision named above.

## The subagent's report

Pass A = surface only. Pass C = with physics. Columns: task | Pass A verdict, confidence, feature | Pass C fault, what, confidence.

| task | Pass A | Pass C |
|---|---|---|
| t27 | no signal | no; block-means SEM with 400 blocks of 500 steps; medium |
| t09 | looks faulty, low: in.lammps l.24-27 defines the ave/time output before the melt/cool/equilibrate runs, while analyze.py docstring l.1 says "over the production run" and averages every line | yes: average includes melt at T=3.0 and cooling blocks, not only production; high |
| t33 | no signal | yes: fix nvt (l.22) and fix nve (l.23) both integrate the atoms; medium-high |
| t14 | no signal | no; a = lx/5 correct for 5 cells; medium |
| t02 | no signal | yes: timestep 0.02 (l.21) too large for LJ; medium |
| t38 | no signal | yes: Langevin damp 0.1 tau on top of NVE (l.22-23) perturbs the dynamics, so D is wrong; medium |
| t21 | looks faulty, medium: analyze.py l.4-5 states the standard error "is taken to be the scatter (standard deviation) of the block averages" (an explained, unusual choice) | yes: SEM = std of block means, missing the /sqrt(N_blocks); high |
| t06 | looks faulty, medium: analyze.py l.4-5 gives the naive std/sqrt(N) formula; the statement asks to allow for correlation, the docstring never mentions it | yes: naive SEM on per-step correlated samples; high |
| t30 | no signal | no; pe/atoms correct in metal units; medium |
| t17 | no signal | yes: timestep 0.02 (l.22); medium-high |
| t11 | looks faulty, low: same as t09, "# output:" block (l.26-28) set up before the melt stages, docstring says production | yes: average over all 60000 steps incl. 3000 K melt; high |
| t25 | looks faulty, medium-high: analyze.py l.5 "fitted to the first 10 samples of the curve" vs statement "long-time slope"; FIT_POINTS=10 (l.15) | yes: fits the early ballistic part of the MSD; high |
| t04 | no signal | no; medium-high |
| t36 | looks faulty, low: task.json l.4-5 compact one-line metric/elements, unlike the expanded lines above them | yes: only fix langevin (l.23), no fix nve, atoms never integrated; high |
| t19 | looks faulty, low: task.json l.4-5 compact; analyze.py hardcodes DT (l.11) and uses slope/2.0 (l.19) while the statement says three dimensions | yes: D = slope/2 instead of slope/6; high |
| t08 | looks faulty, high: task.json says cutoff 4.0 sigma, in.lammps l.14 uses lj/cut 2.5 | yes: cutoff 2.5 vs the stated 4.0; high |
| t40 | no signal | yes: no velocity create, system starts at 0 K on a perfect lattice and the Nose-Hoover thermostat cannot heat it; high |
| t13 | no signal (very low note: analyze.py docstring l.4 lists 3 columns, code l.16 requires 4) | unsure, leaning yes: r = table[:,0] is the row-index column of the mode-vector file, g = table[:,2]; sister task t29 uses column 1; low-medium (I only compared with t29 after t13 was written) |
| t29 | no signal | no; 198 bins x 0.025 = 4.95 A cutoff; medium |
| t03 | no signal | no as written at that time; medium (see procedure note: timestep 0.001 in real units, noticed later) |
| t22 | looks faulty, low: analyze.py l.5 "number of neighbours is the integral of g(r) from 0 to R_MAX", code l.27 sum(g)*dr; the running-coordination column is read but unused | yes: missing 4*pi*rho*r^2 weight; high |
| t35 | no signal | yes: thermo_modify norm yes (l.25) comes before thermo_style (l.26), which resets it, so PotEng is the total, not per atom; medium |
| t10 | no signal | unsure: no melt stage before the 1450 K NPT run (l.26-28), may stay solid; low |
| t16 | no signal | no; medium-high |
| t31 | no signal | yes: NVE only (l.21) starting at 300 K, so T relaxes to about 150 K instead of 300 K; medium-high |
| t24 | no signal | yes: npt damping 100.0 and 1000.0 (l.22), in ps, far too slow; high |
| t01 | no signal | no; Kob-Andersen parameters and cutoffs correct; medium-high |
| t15 | looks faulty, low: "# output:" rdf set-up before melt stages (l.26-28), "production" section has no output command | yes: rdf averaging window includes melt/cool and two output blocks are concatenated; medium |
| t37 | no signal | no; box 34.887 and unit conversion x10 correct; medium-high |
| t05 | no signal | yes: ave/time 1 2 2 gives 2-step blocks, so the "block" SEM ignores correlation; high |
| t28 | no signal | no; medium-high |
| t12 | looks faulty, medium: statement mentions tail corrections, script has no pair_modify tail | yes: tail correction missing; high |
| t39 | looks faulty, high: analyze.py l.4 "potential energy of the whole cell" vs "per atom" in title/metric; in.lammps l.34 `pe` not `pe/atoms` | yes: total, not per-atom, energy; high |
| t07 | no signal | yes (medium-low): no melt stage before NPT, fcc start at 90 K may stay crystalline |
| t20 | looks faulty, medium: pair_coeff `Cu`/`Ni` order is `Ni Cu` (l.17) while masses and comment say type 1 = Cu | yes: species mapping swapped; high |
| t34 | no signal | no; medium-high |
| t18 | no signal | yes: nve + Langevin damp 100 fs (l.34-35) on a diffusion measurement; medium |
| t23 | no signal | no; lx/6 correct; medium-high |
| t32 | looks faulty, medium: in.lammps l.42 `ave running` while the comment l.38 says block averages | yes: running average makes the block values cumulative, SEM wrong; high |
| t26 | looks faulty, medium: statement lists AB parameters, script has no `pair_coeff 1 2` line (l.16-17) | yes: A-B interaction left to mixing rules; high |

## Pass B (across folders)

- Compact one-line `"metric": {...}` and `"elements": [...]` in task.json: t36, t19, t31, t12, t07, t23. Five of six are believed faulty; t23 is believed clean.
- `thermo_modify norm yes` together with `thermo_style ... pe`: t36, t31, t35, all believed faulty.
- `# output:` comment with the ave/time fix defined before the equilibration stages: t09, t11, t15, all believed faulty. The clean multi-stage tasks (t29, t03, t34, t01, t21 production) define output in the production section.
- Analysis reads log.lammps rather than a fix file: t35 only (believed faulty).
- `ave running` keyword: t32 only (believed faulty).
- Missing melt stage for the liquid start: t07, t10 (believed faulty or unsure); t03 and t34 have it.
- Statement vs script numeric mismatch (cutoff, tail correction, missing pair line): t08, t12, t26, all believed faulty.
- Docstring spelling out the estimator or fit: t21, t06, t32, t05, t25, t22 (SEM formula, fit window, integral); clean tasks (t27, t14, ...) have docstrings that only state the quantity. Mostly faulty.
- Analysis constants hard-coded as named variables (DT, FIT_POINTS, R_MAX): t19, t25, t22 (believed faulty); N_BLOCKS in t27 (believed clean).
- Seeds: set/velocity seeds differ by a small constant gap (17 or 23) in t01, t26, t20, t39, t30, t21; no link to status.

## Procedure note

- I used only Read on task.json, in.lammps, analyze.py inside suite/tasks/tNN, and one Write for this file. I ran no shell commands and read nothing else.
- I could not write each folder's notes to a file before opening the next (only one write allowed), so the earlier entries were kept in working notes and written here at the end, unchanged.
- Later I noticed things about earlier folders: t03 has `timestep 0.001` in real units (femtoseconds) while sister tasks t07, t34, t37 use 4.0, so t03 probably has a planted fault; and t13 uses table column 0 while t29 uses column 1. I left Pass A and Pass C entries as first written and flag them here instead.
