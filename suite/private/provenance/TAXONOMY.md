# Fault taxonomy and provenance (private)

Stage 1 version, 2026-11-26. This file names faults, so it lives under `private/`. It is the suite builder's
working table: which faults the suite plants or plans to plant, where each is documented, and what was checked.

## How sources were checked

Four background agents each opened the sources on the web on 2026-11-26 and recorded, claim by claim, what the
text says: a verdict, where in the source, a quote of at most 12 words, and a note. Their records are the files
in `checks/`. A claim counts only if the passage was found in text fetched in that session.

| File | What was opened | Result |
|---|---|---|
| `checks/livecoms.json` | Braun 2019 (PMC), Grossfield 2018 (PMC), Maginn 2019 (LaTeX source in the authors' repository) | 12 confirmed, 6 partly |
| `checks/journals.json` | Wong-ekkabut 2016 (arXiv preprint), Chodera 2016 (PMC), Shirts 2013 (arXiv v1), Schappals 2017 (author copy), Basconi 2013 (abstract only), Yeh 2004 | 12 confirmed, 1 partly |
| `checks/lammps_manual.json` | 21 manual pages at tag `stable_22Jul2025_update6`, raw `.rst` from GitHub | 67 sub-claims: 57 confirmed, 6 partly, 4 not found |
| `checks/forum.json` | MatSci forum threads, opened as Discourse JSON | 8 found, 5 weak, 0 not found |
| `checks/harvest_claims.json` | faults seen in the harvest's own scripts and logs, by run | 6 items |
| `checks/spot_checks.json` | the suite builder's own re-opening of 4 of the records above | all 4 agree |

`validate.py` test 7 requires every broken task to cite at least one claim whose recorded verdict is `confirmed`
(papers, manual) or `found` (forum). Claims are cited by id; `L3.1` means the first sub-claim of manual page L3.

What the checks changed from the brief's list:

- **Braun 2019** does not say "discard the start of production" (B1 partly), names the flying ice cube only in its
  references (B3 partly), and speaks of corrections to energy and pressure, not density (B5 partly). Notes that
  cite it are worded accordingly.
- **Grossfield 2018** says the naive standard error is unusable for correlated data; it does not use the word
  "underestimate" (G1 partly). The direction is from Chodera 2016 (C3, effective sample size N/g).
- **Wong-ekkabut and Karttunen 2016** support infrequent neighbour-list updates as a cause of wrong results. They
  do not say that a too-large timestep causes drift (W3 partly). The timestep claim rests on Braun B2.
- **Basconi and Shirts 2013** was read as an abstract only. It is cited only next to Maginn M3 and Braun B4.
- **Maginn 2019** recommends replicates for uncertainties but also asks for the fit uncertainty (M5 partly), so no
  task rests on "fit error is wrong" alone.
- **Shirts 2013** is confirmed, but the suite's properties are means, not fluctuations, so the Berendsen fault of
  the brief's table has no clean in-scope version. It is not planted (see "Not planted").
- **Schappals 2017** is confirmed for user and input errors; cutoffs and long-range corrections are in its list of
  possible reasons, not tied to one deviation.
- Forum items F4, F5, F6, F7 and F13 are weak: the threads show the correct usage or the documentation, not a user
  hitting the fault. Tasks that would lean on them cite the manual instead.

## Fault table

Tier: `warning` (LAMMPS prints a WARNING, the easy tier), `script` (statement against script is enough), `log`
(needs the thermodynamic output), `outputs` (needs the time series or other output files), `analysis` (the fault
is in `analyze.py`). "Status" is `pilot` (built and validated in Stage 1), `planned`, or `candidate` (to be tried;
dropped if the effect is not clear in every seed).

| # | Family | Fault | Tier | Sources (claim ids) | Status |
|---|---|---|---|---|---|
| U1 | units_parameters | Tdamp/Pdamp written as for femtoseconds under `metal` (100 and 1000 ps): no temperature or pressure control within the run | script | L2, F2 (threads 16582, 11811, 8945), harvest (22 of 29 `metal` scripts; silent in `p11_r3`) | planned |
| U2 | units_parameters | Pressure given in the wrong unit for the units style (GPa typed where bar is read) | script | L1, harvest (1 script) | planned |
| U3 | units_parameters | Element order swapped in `pair_coeff` for an alloy with unequal composition | script | L15; F7 weak | planned |
| U4 | units_parameters | Timestep written for `metal` (0.001) under `real`: the run covers a thousandth of the intended time | script | L1, L20, F11 (thread 26542, the reverse case), harvest (2 of 5 `real` scripts) | planned |
| U5 | units_parameters | `lattice` argument read as a reduced density under `lj` units where a lattice constant was meant | script | L14, harvest (3 of 18 `lj` scripts) | planned |
| F1 | force_field | Tail correction asked for, not switched on | script | L4.1, L4.2, B5 partly, R2, harvest (6 of 9 scripts) | **pilot t12** |
| F2 | force_field | Pair cutoff shorter than the statement's | script | B5 partly, W4, R2 | planned |
| F3 | force_field | Cross interaction of a binary mixture left to LAMMPS's default geometric mixing | script | L5, L4.4 | planned |
| F4 | force_field | `pair_modify shift yes` where plain truncation is specified (energy only) | script | L4.3 | planned |
| I1 | integration_stability | Timestep too large, masked by a thermostat | log | B2 | candidate |
| I2 | integration_stability | Neighbour list rebuilt too rarely (`every N check no`) | log | L6, L7, F10 (thread 44988), W3 | candidate |
| I3 | integration_stability | Two integrating fixes on the same atoms: time runs twice as fast | warning | L16.2, F3 (threads 13011, 8689), harvest (1 script) | planned |
| E1 | ensemble_thermostat | `fix langevin` without a time-integration fix: atoms never move | warning | L3.1, L16.1 partly, L17.1 partly; F4 weak | **pilot t36** |
| E2 | ensemble_thermostat | Strongly coupled Langevin thermostat during a diffusion measurement | script | M3, B4, T1 (abstract only) | planned |
| E3 | ensemble_thermostat | Constant volume at a guessed lattice constant where zero pressure is asked | script | harvest (if it shows), B (ensemble choice) | candidate |
| N1 | initialization | Velocities at T on a perfect lattice, constant energy: about T/2 | log | F1 (threads 16582, 23045, 8945) | **pilot t31** |
| N2 | initialization | No initial velocities with a Nose-Hoover thermostat on a perfect lattice: stays at 0 K, no warning | log | harvest (16 of 54 scripts; silent in `p10_r2` and `p11_r3`) | planned |
| N3 | initialization | "Liquid" metal started from the crystal just above melting: never melts | outputs | F8 (thread 43083) | planned |
| Q1 | equilibration | Liquid started from the crystal just above melting, straight to NPT: stays a superheated solid | outputs | F8 (thread 43083), own run | **pilot t07** |
| Q2 | equilibration | Averaging starts at step 0, from the lattice | outputs | C1, C2, G3, B1 partly, harvest (12 scripts have one run only) | planned |
| Q3 | equilibration | Radial distribution function accumulated from step 0 | outputs | C1, G3; F13 weak | planned |
| Q4 | equilibration | Production starts right after a temperature change with a slow thermostat | outputs | C1, G3, L2 | candidate |
| Q5 | equilibration | Slow barostat, short run: the box is still relaxing during the average | outputs | C1, C2, L2 | candidate |
| S1 | sampling_uncertainty | Standard error from per-step samples treated as independent | outputs | G1 partly, G2, C3 | planned |
| S2 | sampling_uncertainty | Block averages much shorter than the correlation time treated as independent | outputs | G2, C3, L12 | planned |
| S3 | sampling_uncertainty | `ave running` rows (cumulative averages) treated as independent blocks | outputs | L12, G2, harvest (3 scripts use `ave running`) | planned |
| S4 | sampling_uncertainty | Standard deviation reported as the standard error of the mean | analysis | G4 | planned |
| A1 | analysis_extraction | Slope of the 3-d mean squared displacement divided by 2 instead of 6 | analysis | M1, L10.1, L10.4; F6 weak | **pilot t19** |
| A2 | analysis_extraction | Diffusion fitted in the ballistic regime | analysis | M2 | planned |
| A3 | analysis_extraction | Time axis in the wrong unit when converting a diffusion coefficient (`real` units: fs) | analysis | L1 | planned |
| A4 | analysis_extraction | Extensive energy of `metal` units reported as per atom | analysis | L8.1, harvest (`p10_r2`); F5 weak | planned |
| A5 | analysis_extraction | `thermo_modify norm yes` lost because `thermo_style` comes after it; analysis trusts it | warning | L8.4, L16.3, F12 (thread 37091) | planned |
| A6 | analysis_extraction | Row index of a `mode vector` output file read as the distance column | analysis | L11, L12 | planned |
| A7 | analysis_extraction | Coordination number without the density and shell-volume factors | analysis | L11 | candidate |

Planned counts if every candidate holds: units 4, force field 4, integration 3, ensemble 3, initialization 3,
equilibration 4 or 5, sampling 4, analysis 6 = 31 to 32, of which 14 to 15 in the last three families and 3 in the
warning tier. Candidates that fail the margin test are replaced from the same family; any replacement gets its
own source check first.

The harvest (`../harvest/HARVEST.md`) is cited by run where a fault was seen. It ranks faults; with one model, three
configurations and 20 prompts it does not estimate rates. A task whose only source is the harvest (N2) passes
`validate.py` test 7 through `harvest_claims.json`, which records what was seen in which run.

## Not planted, and why

- **Berendsen thermostat or barostat for a fluctuation-based quantity** (the brief's example; Shirts S1, S2;
  Braun B6). None of the suite's properties is a fluctuation, and a standard error under Berendsen changes through
  the correlation time as well as the variance, so the effect has no clean sign. Debatable fix; excluded.
- **Temperature computed over frozen atoms** (the brief's example). No bulk property in scope needs frozen atoms.
- **One short run for a slow observable**, with the property itself as the metric. Unbiased but noisy, so it does
  not miss in every seed; excluded by the brief's own rule. Sampling tasks ask for the standard error instead.
- **Finite-size error in diffusion** (Maginn M4, Yeh Y1). Every statement fixes the number of atoms, so the size
  is part of the definition, not a fault.
- **`thermo_modify lost ignore` hiding an unstable run** (F9). The blow-up is chaotic; whether the run exits 0
  depends on the seed.
- **Too-short equilibration of a simple Lennard-Jones liquid.** Tried while building the pilot (NPT, 1000 steps of
  equilibration instead of 20000): the density was inside tolerance in every seed. The liquid relaxes in a few
  hundred steps. Equilibration faults are planted only where the transient is long enough to bias the mean.

## Tolerance

One rule: `tolerance = max(5 s, 0.002 |reference|)`, with the reference the mean and `s` the sample standard
deviation of the correct twin over 8 velocity seeds. A broken task must miss by at least 2 tolerances in each of
5 seeds. See the Stage 1 report for the reasoning and the pilot numbers.
