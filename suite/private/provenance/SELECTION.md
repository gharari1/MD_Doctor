# What was planted from the frozen fault table (private)

**Changed on 2026-11-27 by the user's decisions after gate R2.** The entry table below is the suite as it stands
now; the section "Changes of 2026-11-27" at the end says what was replaced and why. `TAXONOMY.md` is unchanged.

Stage 2, 2026-11-27. `TAXONOMY.md` as committed in `9a5201e` is the frozen list of faults to plant. It has 34
entries and the suite has 30 broken tasks, so four entries could not be used even if every one had worked. This
file records, entry by entry, what was planted, what was not, and the three replacements. Each planted task
carries its entry in `fault.json` (`table_entry`). Nothing here was decided from anything seen of the
implementer's work.

## Rule used to choose

1. An entry is planted only if the given script misses the reference by at least 2 tolerances in every one of
   5 seeds, exits 0 with no `ERROR`, and has a source whose recorded check is `confirmed` or `found`.
2. Every family gets at least 3 tasks, and 15 of the 30 are in the last three families (equilibration,
   sampling_uncertainty, analysis_extraction), as the brief asks.
3. An entry that fails rule 1 is replaced from its own family. Where the family then had no other entry left,
   the replacement is a second instance of an entry that did pass, on another system and property, because its
   source check already exists; no new mechanism was invented to fill a slot.
4. Where a family had more passing entries than slots, the ones kept are those with the most outside support:
   the brief's own examples first, then the harvest count.

## Entry by entry

| Entry | Planted as | Note |
|---|---|---|
| U1 damping in fs values under `metal` | t24 | lattice constant of Ag, NPT |
| U2 pressure in the wrong unit | t11 (since 2026-11-27) | The user's one swap: t11, a second instance of Q2, went out. Planted on aluminium at 400 K and 5 GPa, lattice constant: `iso 5.0 5.0` where 5 GPa is 50000 bar. Sources: manual L1.7, and harvested run p19_r2 (H8) |
| U3 element order swapped | t20 | lattice constant of Cu75Ni25 |
| U4 `metal` timestep under `real` | t03 | Since 2026-11-27 on liquid krypton at 130 K and 10 atm (density), on a script of its own: the argon version shared its simulation with the pilot t07 and the unbroken t34, whose public files were its correct twin. On argon diffusion, where it was first tried, the ballistic slope happens to give 2.28 against a correct 2.65 (1e-5 cm^2/s): inside tolerance by coincidence |
| U5 lattice constant given under `lj` | not planted | Not built. Left out under rule 4: three harvested scripts, manual only |
| F1 tail correction missing | t12 (pilot) | |
| F2 cutoff shorter than stated | t08 | |
| F3 cross term left to default mixing | t26 | Kob-Andersen mixture, 500 atoms |
| F4 `shift yes` where plain truncation is specified | not planted | Passes rule 1 (-4.603 against -5.026 epsilon). Left out under rule 4: manual only, not in the harvest |
| I1 timestep too large, masked by a thermostat | t02, and t17 | t02: since 2026-11-27 on a Lennard-Jones crystal (864 atoms, T* = 0.40, zero pressure, lattice constant). Before, it was on the Lennard-Jones liquid (NVT, potential energy). There, with seeds drawn at random, the given script ended in `ERROR: Lost atoms` in 3 of 29 runs, so it no longer met "exits 0 in every seed". On the crystal it ran in 29 of 29 and misses by 3.5 to 3.7 tolerances; under the old 0.2 % floor that miss would have been 0.4. On fcc Cu at 20 fs the shift was 0.6 tolerances under the old floor, so the metal version was not used |
| I2 neighbour list rebuilt too rarely | **replaced** by t17 | Fails rule 1. Lennard-Jones liquid, skin 0.3: `every 20, 40, 60, 80 check no` shift the energy by 0.1 to 0.5 tolerances; `every 100` and `every 200` end in `ERROR: Lost atoms` in some or all seeds. A purely repulsive fluid (cutoff 1.122) behaves the same: no effect at 20, lost atoms at 40. There is no setting between "no effect" and "crash" that holds in every seed. Replacement: a second instance of I1 (source B2), on the density of the Lennard-Jones liquid under NPT |
| I3 two integrating fixes | t33 | warning tier |
| E1 `fix langevin` without an integrator | t36 (pilot) | warning tier |
| E2 strongly coupled Langevin during diffusion | t18, and t38 | liquid argon, damping 100 fs |
| E3 constant volume where zero pressure is asked | **replaced** by t38 | Passes the margin (Au at 900 K: density 19.26 against 18.55 g/cm^3) but has no source. The harvest shows it in 0 of 38 scripts written for prompts that name a pressure, and a second check of Braun 2019 (`checks/livecoms_stage2.json`, claims B8 and B9) found the point only implied ("partly"). Also tried and rejected for this slot: damping times far shorter than a timestep, which the harvest does show; under `real` units they end in `ERROR: Non-numeric atom coords` or change nothing. Replacement: a second instance of E2 (sources M3, B4), on a Lennard-Jones fluid at another state point |
| N1 velocities at T on a lattice, constant energy | t31 (pilot) | |
| N2 no initial velocities | t40 | Cu, NPT. With a short thermostat time the log's temperature does not stay at zero for the whole run as it did in the harvested runs: after some thousands of steps the thermostat amplifies rounding noise into collective motion and the temperature column reads 300 K, while the atoms are still on their lattice sites and the potential energy is the 0 K value |
| N3 "liquid" metal that never melts | t10 | Cu at 1450 K, diffusion coefficient. At 1600 K the lattice does melt within the run, so the task sits at 1450 K, where it stayed solid in every seed tried (1400, 1450 and 1500 K) |
| Q1 liquid started from the crystal just above melting | t07 (pilot), and t15 (since 2026-11-27) | t15: the copper-nickel liquid at 1550 K. The same mechanism as N3; it is recorded under Q1 because the slot it took was an equilibration task's |
| Q2 averaging starts at step 0 | t09 (t11 was a second instance until 2026-11-27) | The averaging fix is defined before a melt-and-cool protocol. Without a hot stage the transient of a simple liquid is too short to bias a long average (seen in Stage 1) |
| Q3 radial distribution function accumulated from step 0 | not planted since 2026-11-27 | Was t15 (liquid Cu, first-peak height). Same mechanism as Q2, which stays as t09; its slot went to a fault that shows only in the output files |
| Q4 production right after a temperature change, slow thermostat | not planted (its replacement, t11, went out on 2026-11-27) | Fails rule 1. Liquid Cu melted at 3000 K, thermostat switched to 1600 K with a 2 ps damping time, 40 ps of production at once: the density misses by 1.13 to 1.39 tolerances over five seeds. The slow thermostat that makes the transient long also makes the correct run noisy, so the tolerance grows with the effect; a potential-energy version has the same ratio. Replacement: a second instance of Q2 (sources C1, C2, G3), the averaging fix defined before a melt-and-cool protocol, on the potential energy of liquid Cu |
| Q5 slow barostat, short run | not planted | Fails rule 1. Pt at 300 K started 2 % off its lattice constant, barostat times of 10 and 20 ps, 20 ps of production: the average lattice constant is within 0.05 tolerances. The driving pressure is so large that the box relaxes anyway |
| S1 per-step samples treated as independent | t06 | |
| S2 block averages shorter than the correlation time | t05 | |
| S3 `ave running` rows treated as blocks | t32 | |
| S4 standard deviation reported as standard error | t21 | |
| A1 slope divided by 2 instead of 6 | t19 (pilot) | |
| A2 diffusion fitted in the ballistic regime | t25 | Planted on the low-density Lennard-Jones fluid. In dense liquid Cu a fit over the first 0.4 ps is only 20 % off, because the ballistic regime ends within about 0.02 ps |
| A3 time axis in the wrong unit | t37 | Out from `4b1485c` to `25180eb` on 2026-11-27, when its slot held a third instance of N3; restored the same day, files as at `d671657` |
| A4 extensive energy reported as per atom | t39 | |
| A5 `thermo_modify` lost to a later `thermo_style` | t35 | warning tier |
| A6 row index read as the distance column | t13 | |
| A7 coordination number without density and shell volume | t22 | Out from `4b1485c` to `25180eb` on 2026-11-27, when its slot held a second instance of N3; restored the same day, files as at `d671657` |

Counts in the final state of 2026-11-27: units_parameters 4, force_field 3, integration_stability 3,
ensemble_thermostat 3, initialization 3, equilibration 3, sampling_uncertainty 4, analysis_extraction 7. Fourteen
in the last three families (15 before that day). Three in the warning tier (t33, t35, t36). Twenty-seven distinct
entries are planted, three of them twice: I1 (t02, t17), E2 (t18, t38) and Q1 (t07, t15). N3 (t10) and Q1 are
one mechanism under two entries, so that mechanism has three instances.

## How the standard-error tasks are defined

The four sampling tasks and one unbroken task ask for the standard error of the mean potential energy per atom.
A standard error depends on things a mean does not: the length of the run, and how fast the observable
decorrelates. Under a thermostat part of the energy fluctuation relaxes on the thermostat's own time scale, so
the answer would depend on a damping parameter that the statement cannot sensibly fix. These statements therefore
fix the production run exactly (200000 steps of a stated timestep) and make it a constant-energy (NVE) run, where
the correlation is the liquid's own. The alternative correct variants (another thermostat setting in the
equilibration, another block length) test that the reference does not depend on the remaining choices.

## Not used: fault source 4

The user's own experience (the brief's fourth source) was not collected in time. No task rests on it.

## Changes of 2026-11-27

The user decided six points after gate R2 (`suite/private/DECISIONS.md`). Three of them change what is planted.

**1. The split keeps tasks on one simulation together, so t03 moved.** U4 is now on krypton, on a script written
for it. Entry and sources are unchanged.

**2. One swap: t11 out, U2 in.** t11 was the second instance of Q2.

**3. t02 moved to a crystal.** See the I1 row above. This was not one of the user's decisions: the random seeds
that decision 2 brought in showed that the liquid version crashes in about one run in ten.

**4. More faults whose evidence is only in the log or the output files.** Before, 27 of 30 faults could be read
off the text of `in.lammps` and `analyze.py`. The aim was at least 6 that cannot. What was tried:

| Candidate | Outcome |
|---|---|
| A crystal that never melts, on aluminium (RDF peak height), nickel (energy) and the copper-nickel alloy (RDF peak height) | Planted as t22, t37 and t15 in `4b1485c`. **Only t15 stays**: the user cut the mechanism to three instances the same day, and t22 and t37 went back to A7 and A3 (see "The cut" below). Entries N3 and Q1, source F8. In trial runs the crystal stayed solid in every seed and the miss is 30 to 100 tolerances |
| The same on gold and palladium | Not planted. With these potentials the crystal started hot melts at a temperature below or near the real melting point (gold: solid at 1300 K, molten at 1450 K, real melting point 1337 K; palladium: molten at 1950 K), so no statement temperature is both believable and safe |
| Equilibration too short for a slow system: the Kob-Andersen mixture quenched to T = 0.6 or 0.5, potential energy | Not planted. At 0.6 the transient is over in about 50 tau and biases a 160 tau average by 0.007 epsilon, a quarter of the tolerance. At 0.5 the energy still drifts after 1600 tau, so no correct twin exists at a cost the suite can pay. The slow system is also the noisy one, as with Q4 |
| Diffusion measured before the diffusive regime in the same mixture at T = 0.5 (entry A2) | Not planted. A 20 tau run overestimates D by 2 to 6 times, but the correct value itself spreads by 22 % over seeds and falls by a quarter when the equilibration is doubled; the miss is 1.2 to 4.6 tolerances, not 2 in every seed |
| t05 with blocks of 50 steps (the re-check's proposal) | Not planted. The energy of liquid copper decorrelates in about 10 steps, so blocks of 50 are nearly right: 1.0 of the 8-seed tolerance. Blocks of 20 miss by 1.6, of 10 by 2.5, of 5 by 3.5. Only blocks as short as today's clear the margin |
| t25 with a fit window in the crossover (the re-check's proposal) | Not planted. The reviewer's own version (the first 100 samples) lands 0.8 tolerances off |

**Which task gave up its slot.** In the final state only t15 changed mechanism: Q3 (the RDF accumulated from
step 0), which duplicates Q2, made way for the copper-nickel instance of the never-melting crystal.

**The cut.** The second gate R2 re-check (`reviews/R2-recheck-2.md`, section 3) found that the five instances were
one mechanism, that a reader who knows the dev pilot t07 picks the others out from the text, and that four of
them would have been 4 of the 20 broken tasks in test. The user decided to cut to three: t07 (pilot), t10 and
t15 stay; t22 and t37 are A7 and A3 again, with public and twin files identical to those of `d671657` and new
references under rule (c). Under that rule t22 misses by 465 tolerances and t37 by 5.4. The aim of six faults
that need a run is not met: the suite has one such mechanism, with three instances.

**Whether the faults can be read off the text** was tested, not assumed: `suite/private/blind_read_4.md` (the
five instances as they stood; its rows for t22 and t37 describe tasks that are no longer in the suite) and
`suite/private/blind_read_5.md` (t22 and t37 as restored).


## The round of 2026-11-27 for faults that need a run (t41, t42)

The user asked for up to four more broken tasks whose fault is found in the log or the output files of a run and
not in the text of the two files, each on a mechanism no other task carries, on a simulation of its own, and
confirmed by blind single-folder reads. Two candidates passed and are t41 and t42. Their fault-table entries are
new (X1, X7); `TAXONOMY.md` stays the frozen list of the first forty. The definitions of every candidate, passed or
not, are in `tools/build_stage3.py`; the trial values are in `stage3_trials.json`; the reads are in
`blind_read_6.md`.

**What passed.**

| Entry | Task | Simulation | What goes wrong | Reference | Tolerance | Given misses by (5 seeds) | Readers who named it at 50 % or more |
|---|---|---|---|---|---|---|---|
| X1 random insertion that falls short | t41 | Lennard-Jones fluid, 1000 atoms placed at random in a box of edge 10.5567 sigma (density 0.85), T* = 1.50, NVT; potential energy per atom | `create_atoms ... random 1000 ... overlap 0.9` inserts 972 to 986 atoms in the default 10 attempts each and prints one warning; the fluid is 1.4 to 2.8 % less dense | -4.8905 epsilon | 0.0150 (energy floor) | 2.7 to 5.8 tolerances | 0 of 3 (none mentioned it) |
| X7 a composition set by `type/fraction` | t42 | fcc Al with 12.5 at.% Cu, 864 atoms, 300 K, zero pressure; mass density | `set ... type/fraction 2 0.125` changes 84 to 112 atoms, not 108 (91 for the script as given); each atom moves the density by 0.18 % | 3.2338 g/cm^3 | 0.0024 (seed spread) | 2.3 to 41 tolerances | 0 of 3 (all three named it as the likeliest candidate, at 25, 40 and 45 %) |

- **Both are found in the log.** t41: the warning and "Created 972 atoms". t42: "91 settings made for
  type/fraction". Neither number can be worked out from the text: the first is the outcome of a random insertion
  with a limited number of attempts, the second of a random draw.
- **t42 is the weaker of the two, on two counts.** The readers do see the line; they do not think it likely to be
  the fault, because the command is common in correct scripts and they cannot know the count. And the miss
  depends on the seed: one of the five validation seeds draws 107 copper atoms and misses by 2.3 tolerances; a
  seed that drew exactly 108 would be a correct script. The script as given draws 91 and misses by 41.
- **The two share a lesson** (compare the counts the log prints with the statement) though not a command or a
  quantity: the number of atoms in one, the composition in the other. Neither is in dev.
- **The pair measure:** the nearest existing twin is 14 lines from each (t08 and t09 for t41, t04 for t42), so
  each is a group of its own (`SPLIT_TABLE.md`).

**What did not pass, and why.**

| Candidate | What it was | Margin (given script, tolerances) | Blind reads | Outcome |
|---|---|---|---|---|
| X2 a second `variable T index` is ignored | liquid silver, melted at 2200 K, "cooled" to 1400 K through a variable that keeps its first value; density | 58 to 59 | 3 of 3 named it, each at 85 % | **Out: read off the text.** The readers know the rule |
| X3 a group defined before the types are set | binary Lennard-Jones mixture of large and small atoms; diffusion of the large ones, measured over all atoms | 0.5 to 1.0 (the two species diffuse too alike, and the coefficient of 500 atoms is noisy) | 1 of 1 named it, at 85 % | **Out on both counts** |
| X4 `type/fraction`, first version | liquid Cu50Zr50 at 1500 K, potential energy; and fcc Cu50Ni50 at 500 K, potential energy | CuZr: 0.04, 1.3, 1.4, 6.3, 10.6 (the script's own seed drew exactly 250). CuNi: 1.5, 1.9, 3.2, 5.7, 8.8 | 1 of 1 did not name it with confidence (30 %) | **Out: margin.** The energy is too noisy for a deviation of a few atoms. Planted again as X7 on a property that one atom moves |
| X5 an anneal that melts the crystal | fcc platinum at 1300 K, annealed at 1900 K (below the metal's 2041 K, above what the potential holds); lattice constant | not measured in full; the 864-atom crystal melted in 4 of 4 runs at 1900 K within 40 ps, in 1 of 4 at 1850 K | 2 of 3 named it (70 %, 60 %, 45 %); all three called the anneal stage out of place | **Out: read off the text.** Also, the source for the potential's low melting point could be checked in its abstract only, which says "reasonable agreement" |
| X6 total momentum left non-zero | Lennard-Jones liquid, half the atoms given a mass of 10 after melting, velocities kept; diffusion from a mean squared displacement in the box frame | 8 to 49 (256 atoms; 1.4 to 6.6 with 864) | 3 of 3 named it, each at 80 % | **Out: read off the text** |
| X8 a cell relaxation that stops at its iteration limit | fcc palladium, the cell relaxed at 0 K by `fix box/relax` and `minimize ... 100 1000` from 4.00 Angstrom, then 300 K at fixed volume; potential energy. The minimiser stops at 3.96 Angstrom with "max iterations"; the potential's value is 3.89 | 41 on each of five seeds (reference -3.8711 eV, tolerance 0.00058) | 3 of 3 named it, at 65, 65 and 70 % | **Out: read off the text.** The readers know the default step of 0.0001 per iteration and did the arithmetic |
| A melt stage hot enough to boil | gold at zero pressure, melt stage at 3500 to 6500 K | none: the density drops to 3.3 g/cm^3 at 6500 K and is back at the liquid's value within 8 ps of cooling | not read | **Out: no fault to plant** |
| A liquid started too dilute at zero pressure | Lennard-Jones liquid at T* = 0.85 and 1.00, started at densities 0.30 to 0.80 | none: every start reaches the liquid density within 8000 steps | not read | **Out: no fault to plant** |
| A thermostat that acts only outside a window | Lennard-Jones liquid, `fix temp/rescale` with windows of 0.05, 0.10 and 0.20 around T* = 1.50 | the temperature ends 0.03 below to 0.12 above the target, with either sign: 0.1 to 4.5 | not read | **Out: margin** (not the same sign in every seed) |
| A crystal started far too dilute | Lennard-Jones fcc crystal at T* = 0.30 and zero pressure, started at densities 0.65 to 0.95 | none: the barostat brings every start back to the same lattice constant (1.5638 to 1.5641 sigma in 12 runs) | not read | **Out: no fault to plant** |
| A barostat that still rings in a cold crystal | Lennard-Jones fcc crystal at T* = 0.05 and 0.20, zero pressure, started at densities 0.90 to 1.06 (the frozen table's Q5 under other conditions) | none: the lattice constant of every production block is the same for every start, to 0.0001 sigma | not read | **Out: no fault to plant** |
| A mixture started as two slabs | symmetric Lennard-Jones mixture, lower half of the box one species, T* = 2.0 | the slabs mix within the equilibration; the energy that remains off comes from the region taking 7 of 12 planes (504 atoms, not 432) | not read | **Out:** the count is a third fault of the kind of t41 and t42, and the mixing is no fault |

- **What the readers catch.** They know LAMMPS's rules (a variable of style index is not redefined, a group is
  fixed when it is defined) and they reason about physics (momentum after a change of mass, a crystal held above
  its potential's melting point). They flag a stage that the task does not need.
- **What they do not establish** is the outcome of a command that works by chance: how many atoms a random
  insertion places, how many a random draw changes. Both new tasks are of that kind, and I found no third kind
  that is also robust across seeds. A limit that can be worked out is not enough: the readers computed that 100
  iterations cannot move the cell of X8 far enough.
- **The cut-off for new candidates was moved from 04:00 to 08:00 after the first report.** X8 and the barostat
  probe were tried after that. The search ended there for want of a further mechanism, not of time.
- **The four mechanisms of the earlier attempt** (a too-short equilibration of a slow mixture, diffusion before
  the diffusive regime in it, short blocks, a crossover fit window) were not tried again: their margins failed
  on noise, and nothing found tonight changes that.
- **So the suite's faults that need a run are three mechanisms:** the crystal that never melts (t07, t10, t15),
  the insertion that falls short (t41) and the composition that is not exact (t42). t31 carries the label "log"
  and is derived from the text by an expert reader.

Counts with the two new tasks: units_parameters 4, force_field 3, integration_stability 3, ensemble_thermostat 3,
initialization 5, equilibration 3, sampling_uncertainty 4, analysis_extraction 7; 32 broken and 10 unbroken tasks on
28 simulations.
