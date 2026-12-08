# MD Doctor: the verification layer

Hooks for the run harness (`harness/hook.py`). The harness calls a hook after every LAMMPS run that exits 0; the hook accepts the run or returns revised files. Owned by the implementer. Everything the hooks use is in this folder, prompts included, because the harness hashes every file under `src/` to identify a configuration.

Status: **vG1** (hook label `md-doctor-d1-vG1`), the guided revision of v1.4 (`md-doctor-d1-v1.4`; before it `md-doctor-d1-v1.2`, `md-doctor-d1-v1.1` and `md-doctor-d1-v1`; `md-doctor-d1-v1.3` was committed and never run in a batch). Twenty-four checks in three groups, one diagnostic LAMMPS run where a check needs it, the repair loop around them, and the B2 control. Arm D2 (hook label `md-doctor-d2-prerun-vG1`) is D1 after every run, unchanged, with D1's script checks made once before the first run; it was designed after the test results and is **in sample**; see "Arm D2". Nothing of D1 is changed by it: `d1.py`, every file under `checks/` and every prompt are byte-identical to vG1 as landed (commit `71c4cee0`).

vG1 was written from v1.4, the 14 dev tasks and the per-failure-mode scores of v1.4 against B2 on the held-out set, and from nothing else of that set: no held-out task, run or later version was seen. It adds checks for what a statement fixes outright (the potential's kind, file and parameters, the mass, the crystal structure, a fixed lattice constant, the lengths of the runs), a check of the thermostat and barostat relaxation times, a check of which rows an analysis uses, a comparison of a mean within its sampling error instead of 0.5 %, estimates for four more quantities, and a judgement of a reported standard error; and it keeps a correction from changing a run length or a timestep the statement states. What changed and why each change is a general rule is in "What changed in vG1" at the end. B2 is byte-identical to v1.4's.

v1.1 is the revision after the first dev batch. What changed, and why each change is a general rule and not a fit to a task, is in "What changed in v1.1" at the end. v1.2 changes one rule of the `ensemble` check; see "What changed in v1.2". v1.4 changes how two rules of the `ensemble` check treat a run that is unusual in form and may be right in substance, and adds one exemption; see "What changed in v1.3 and v1.4".

## Arms

| Arm | Class | What it does each round |
|---|---|---|
| B2 | `b2.GenericRecheck` | One model request: here is the task and everything the run produced; is the result right, and if not, give corrected files |
| D1 | `d1.MDDoctorFixed` | Reads the statement's conditions (one model request in round 1), runs every check without a model, and only if a check fails asks the model for corrected files, with the findings |
| D2 | `d2_prerun.MDDoctorPreRun` | After a run: D1, unchanged (`verify` is inherited). Before the first run, when the agent asks (`precheck`; `tools/rvD2`): the checks that read only the statement and the script, and D1's own correction if one fails, so that no LAMMPS run is spent on a script already seen to be wrong. In sample |

`hooks.get_hook(name)` is what the harness loads. `hooks:b2` and `hooks:d1` are no-argument factories for `--arm B1 --hook md_doctor.hooks:d1`.

## How D1 works

1. **Read the statement** (`spec.py`, prompts `d1_spec_*.txt`). One request per task. The model sees the statement and the metric name, never the script or the log, so what the script does cannot colour what the statement is taken to ask for. The reply is a JSON object: ensemble, temperature, pressure, density, number of atoms, timestep, cutoff, tail correction, shift; each `null` when the statement does not give it. It is kept in the decision's evidence and reused in later rounds.
2. **Run the checks** (`checks/`). No model request and no LAMMPS run. They parse `in.lammps` (`lammps_script.py`) and `log.lammps` (`lammps_log.py`), read the files the run wrote (`outputs.py`), recompute the reported quantity from its definition (`properties.py`), and find out by trial which rows and columns `analyze.py` uses (`probe.py`, below). Each returns pass, fail or abstain, a one-sentence summary, the numbers behind it, a fault family and a suggested change. A check abstains when it cannot tell; an abstention never counts against the run.
3. **No check fails:** accept. `declared_broken` is false if nothing was ever revised, true if an earlier round revised.
4. **A check fails:** ask the model for corrected files (`d1_repair_*.txt`), giving it the statement, `in.lammps`, `analyze.py`, the findings, and what earlier rounds changed. The verdict and the fault family come from the checks, not from the model. Findings that name a cause (a wrong setting, a warning) are listed before findings that only measure a deviation (a temperature away from a correctly set thermostat, a transient in the numbers). When both kinds are present the model is told that the second kind is probably the effect of the first and that nothing should be retuned for it. The family reported is that of the first finding that names a cause.
5. **Look before spending anything.** A corrected script is parsed and each failing check examines it (`recheck_script`). A corrected `analyze.py` is run on a copy of the outputs; it must give a value, and every check that judges the analysis is applied to that value. A proposal that visibly does not resolve the findings goes back to the model once, with the reasons, before any revision or LAMMPS run is used. Two more things are refused at this point: a script that changes a command no finding concerns (below), and a line whose form LAMMPS would reject: a `fix` or `compute` that is not `ID group-ID style ...` with a group that exists, or an `nvt`, `npt` or `nph` fix without its `temp` or pressure keyword and three numbers.
6. Return the revision. The harness reruns LAMMPS if the script changed and calls the hook again either way; step 2 then verifies the new state from scratch.
7. **A correction has to be confirmed by the check that asked for it.** If a check that failed in an earlier round can no longer be made after a revision (it abstains, because the revision removed what it needs), D1 does not take that for success. It reports the finding as unconfirmed and asks for that part of the revision to be undone.

**What the statement fixes stays (vG1).** Where the statement gives the number of steps of the production run or of the equilibration, or the timestep, a corrected script that has other values goes back to the model, whatever finding it answers (`checks.statement.statement_fixed_problems`). A longer run is no correction when the statement fixes the run.

**A consequence does not constrain the correction (vG1).** A finding that only measures a deviation is presented to the model as the probable effect of a finding that names a cause. Its own demand on the corrected script (`recheck_script`) is then not applied either; the next round shows whether it remains.

**The scope of a correction.** The commands that define the system, the interaction and the timestep (`units`, `lattice`, `region`, `create_box`, `create_atoms`, `replicate`, `mass`, `pair_style`, `pair_coeff`, `pair_modify`, `timestep`, `neighbor`, `neigh_modify`, `boundary`, `atom_style`) may be changed only where a failing check is about them: a thermostat finding is no reason to resize the box. Since vG1 the checks that find a number on the wrong scale (`timestep`, `mass`, `force_field`, `state_density`, `coupling_times`) also own `units`: a script written in one units style and declared in another is corrected at that line. `checks/statement.py` holds the table of which check owns which command. The commands that produce the output (each `fix ave/time` or `fix print`, the variables and computes it names, `thermo_style`, `thermo_modify`, `dump`) are protected the same way: only a finding about the outputs or the analysis is a reason to change them. This came from watching the model do exactly that on my own cases, and B2 do it on correct ones.

Two more limits on what the model may touch. When a finding concerns the analysis, the repair prompt also shows what the analysis reads: the log (long tables shortened) and the first and last lines of each output file. And when the recomputation behind an extraction finding used the very file `analyze.py` reads, that file is known to hold the right data, so only `analyze.py` may change: a proposal that also edits `in.lammps` is sent back.

If no revision is left, D1 accepts and still reports what it found. If no LAMMPS run (or no time for one) is left, findings that `analyze.py` alone can resolve are still corrected, and the rest are reported and left.

### The diagnostic run

Two things cannot be read from a healthy-looking log: whether the atoms travel through the sample, and whether the timestep conserves energy once the thermostat stops hiding its error. For those D1 makes one extra LAMMPS run of the current script with measurements added (`diagnostics.py`), through `ctx.run_extra_lammps`, so it counts against the shared budget of six:

- **mobility**: `compute msd` and an output of it, inserted just before the production run;
- **energy**: after the script's last command, the production run's thermostat, barostat and integrator are removed and the sample runs on for 2000 steps at constant energy with the same timestep.

Neither addition changes what the script simulates, and nothing of the diagnostic is submitted: it runs in the harness's scratch folder. Each check says what it needs (`Check.wants`); D1 makes at most one diagnostic run per round for all of them, and none when an earlier round already measured the same script. In the first round one LAMMPS run is always kept back for a correction. A sample that one round measured to be a liquid is not measured again after a correction made for another finding; after a correction for the phase finding itself it is.

The run is made only when a check asks: a statement that names a liquid with a script that builds a crystal and records no displacement (mobility), or a thermostatted run whose timestep is in the upper band (energy). On the 14 dev tasks that was 4 tasks; on a task that needs neither, D1 makes no extra run.

### The probe

`probe.py` learns what `analyze.py` does with a table file by trying it: it copies the run's files into a private temporary directory, multiplies one column, or one tenth of the rows, by 1.01, runs the copy of `analyze.py`, and sees whether the printed value moves. This tells the checks which columns the value depends on and where in the file the analysis starts to use data, without reading the code. It matters most for equilibration: an analysis that already leaves out the start of a series must not be blamed for a transient it does not use.

The probe runs `python analyze.py` up to about twenty times per file (a 90-second cap), on copies only. It never writes into the working directory, never runs LAMMPS and never calls the model. `Material.use_probe = False` turns it off; the checks then assume the analysis uses every row.

## The checks

In the library's order. "Family" is what D1 reports when the check is the first to fail.

### Statement against script

| Check | Fails when | Family |
|---|---|---|
| `system_size` | The number of atoms in the log differs from the statement's by more than 1 % | `initialization` |
| `structure` (vG1) | The statement names one crystal structure for a sample that is not a liquid, and the script's `lattice` command builds another (fcc, bcc, sc, hcp, diamond) | `initialization` |
| `state_density` | Constant-volume run: N/V (reduced units) or the mass density (one atom type, masses set by the script) differs from the statement's by more than 1 %. vG1: or the statement holds a lattice constant fixed and the box's volume per atom is not a³ / (atoms per cell) within 1 %. With the mass itself found wrong by `mass`, the mass density is not judged | `units_parameters` |
| `force_field` | `lj/cut`: the pair cutoff differs from the statement's by more than 1 %; or the tail correction or the energy shift is not switched as the statement says. vG1: the pair style is not of the kind of potential the statement names; `pair_coeff` reads another potential file than the one the statement names; a stated Lennard-Jones epsilon or sigma, brought to the script's units, differs from `pair_coeff` by more than 1 %; in reduced units with one component, epsilon or sigma is not 1 | `force_field` |
| `element_map` | `eam/alloy`, `eam/fs`: an atom type's mass, where the script sets it, is not the standard atomic mass (within 2 %) of the element `pair_coeff` maps to that type | `units_parameters` |
| `mass` (vG1) | Pair styles that take the mass from the script, one atom type: the mass differs by more than 1 % from the standard atomic mass of the substance the statement names (or the mass it states); in reduced units, from 1 | `units_parameters` |
| `timestep` | (a) The timestep differs from the statement's by more than 1 %. (b) x = √(k_BT/m)·dt / (V/N)^⅓ is above 0.02 or below 3·10⁻⁵. (c) x is between 0.008 and 0.02 under a thermostat or barostat, and in the diagnostic run's constant-energy stretch the total energy drifts by more than 0.5 % of the kinetic energy in 2000 steps, or scatters by more than 5 % of it | `units_parameters`; `integration_stability` for a timestep too large |
| `coupling_times` (vG1) | A Nose-Hoover thermostat or barostat has a relaxation time under 5 timesteps; or the thermostat or barostat of the last stage that has one has a relaxation time longer than the whole time it is in force | `units_parameters` |
| `run_length` (vG1) | The statement gives the number of steps of the production run and the script's last run has another (1 %); or it gives the number of steps of equilibration and the script runs fewer before the production run | `sampling_uncertainty`; `equilibration` |
| `ensemble` | NVT or NVE asked and a barostat acts; NVE asked and a thermostat acts. A temperature fixed at constant volume and no thermostat in the production run: fails when the statement names the canonical ensemble or a thermostat for the measurement; when it only gives a temperature and a fixed volume, fails when the production run's mean temperature is more than one canonical standard deviation, T·√(2/(3N)), from the target. A pressure asked and no barostat in the production run: fails when the statement names a constant-pressure ensemble or a barostat for the measurement, when no stage ever had a barostat, or when the reported quantity is a density or a lattice constant; otherwise fails when the production run's mean pressure is further from the stated one than max(5 standard errors, the pressure margin, 4·k_BT/sd_V), sd_V the volume's standard deviation under the barostat | `ensemble_thermostat` |
| `pressure` | The barostat's target differs from the statement's by more than max(1 %, one pressure unit); or the production run's mean pressure differs from it by more than 5 standard errors plus that margin | `ensemble_thermostat` |
| `temperature` | The production run's mean temperature is outside tolerance of the statement's, or a production thermostat is set to another temperature (v0; thresholds below) | `ensemble_thermostat`, `equilibration` or `initialization`, by what the script does |
| `thermostat_dynamics` | A diffusion coefficient is measured while a Langevin thermostat acts that the statement did not ask for, and the thermostat supplies more than 5 % of the friction on each atom: (m·D/k_BT) / t_damp > 0.05, with D the measured coefficient | `ensemble_thermostat` |

Why these numbers:

- **1 % on settings** (atoms, density, cutoff, timestep, thermostat and barostat targets). These comparisons have no sampling noise; 1 % allows for rounding in a statement.
- **Timestep bound.** x is the fraction of the interatomic spacing that an atom at thermal speed covers in one step. Ordinary MD sits between about 3·10⁻⁴ and 6·10⁻³ (1 to 2 fs for a metal at room temperature, 0.005 τ for a Lennard-Jones liquid). Above 0.02 no integrator follows the motion. Below 3·10⁻⁵, ten times under the bottom of the ordinary range, the run covers almost no physical time: the signature of a timestep written for another units style. Between 6·10⁻³ and 0.02 the check passes; see "cannot detect".
- **Timestep, constant-energy test.** A thermostat removes the energy a poor integration adds, so a log can look healthy at a timestep that is not. With the thermostat off, the same timestep either conserves energy or does not. Measured with this layer's diagnostic on Lennard-Jones liquids: drift over 2000 steps of 0.006 %, 0.03 % and 0.015 % of the kinetic energy at timesteps of 0.005, 0.010 and 0.0125 τ, and 2.6 % at 0.02 τ. The limit, 0.5 %, is fifteen times the largest sound value and a fifth of the unsound one. The test is asked for only above x = 0.008, which is higher than any ordinary timestep (0.005 τ at T* = 2 gives 0.0065), so ordinary runs do not pay for it.
- **Thermostat friction.** A Langevin thermostat adds a friction force −m·v/t_damp to every atom, on top of the friction the fluid's own collisions provide. By the Einstein relation D = k_BT/(m·total friction rate), so the total rate is k_BT/(mD) and the thermostat's share of it is (mD/k_BT)/t_damp. The check fails above a share of 5 %. The share understates the damage, because the fluid's own velocity memory is not a single exponential. Measured (Lennard-Jones liquid, 500 atoms, production of 100 τ, 5 seeds per damping time, against the same run under a Nose-Hoover thermostat over 10 seeds; each ratio is uncertain by about 0.05):

  | Damping time (τ) | Density 0.7, T* 1.2: share | Coefficient left | Density 0.84, T* 1.0: share | Coefficient left |
  |---|---|---|---|---|
  | 0.05 | 34 % | 0.16 | 18 % | 0.18 |
  | 0.1 | 32 % | 0.30 | 16 % | 0.32 |
  | 0.2 | 23 % | 0.42 | 12 % | 0.48 |
  | 0.5 | 14 % | 0.65 | 7.4 % | 0.72 |
  | 1 | 8.5 % | 0.79 | 4.1 % | 0.80 |
  | 2 | 4.6 % | 0.85 | 2.3 % | 0.91 |
  | 5 | 2.0 % | 0.95 | 1.0 % | 0.95 |
  | 20 | 0.5 % | 0.93 | 0.3 % | 1.07 |

  The loss is 2.5 times the share at the first state point and four to five times at the second. Above a share of 5 % the coefficient is therefore low by about 12 % or more at both; a Langevin thermostat always lowers it, so this is a bias and not a draw. The line is not a guarantee below it: at the denser state point a share of 4.1 % already costs a fifth. Thermostats that rescale all velocities together add no per-atom friction and are not judged. When the statement itself asks for a Langevin thermostat during the measurement (read clause by clause, as for the ensemble below), the thermostat is a condition of the task and the check passes.
- **A start at rest.** Atoms with no velocity on sites where the forces cancel do not move, and a thermostat that rescales velocities cannot start them; the temperature it later reports is rounding noise grown into a few collective motions. Thermal motion puts (3/2)k_BT per atom into the potential energy of a harmonic solid (equipartition) and more in a liquid; half of that is the line. A start at rest under a Langevin thermostat, whose random forces do start the atoms, passes.
- **A temperature at constant volume, constant energy delivered.** A constant-energy run sits at whatever temperature its energy gives. Two cases, told apart by the statement's own words, read without a model (`names_fixed_temperature_ensemble`: NVT, canonical, thermostat, isothermal, constant temperature, or a thermostat's name). Since v1.3 the words are read clause by clause (sentences, and the parts of a sentence that "then", "before", "after" or "followed by" separate): a thermostat named only in a clause that prepares the sample (it speaks of equilibrating, melting or relaxing and of nothing that is measured), or said to be absent or switched off, does not name the ensemble of the measurement; nor does anything in a statement that asks in words for a constant-energy measurement.
  - *The statement names the ensemble or a thermostat for the measurement.* The production run must be thermostatted; a constant-energy run fails whatever temperature it sits at.
  - *The statement only gives a temperature and a fixed volume.* A constant-energy run is one way to be at that temperature, if its energy is the right one, so it is judged by what it did: the production run's mean temperature must be within one canonical standard deviation of the target, T·√(2/(3N)). That is the spread of the kinetic temperature of N atoms in the canonical ensemble at T, and also an upper bound on the spread of the temperatures at which constant-energy runs started from canonical states settle (√(k_B/C_V) ≤ √(2/(3N)), since C_V ≥ (3/2)Nk_B). Outside it the run is not a sample at the stated temperature. For 864 atoms at 300 K the band is 8.3 K; for 500 atoms, 11 K. With no usable temperature in the log the check abstains.
  - *What the band costs.* A run whose energy was tuned (velocities at twice the target on a perfect lattice, weak coupling during equilibration) sits within a fifth of the band. A run switched to constant energy straight after a Nose-Hoover equilibration lands at a random offset of size √(k_B/C_V), which is 0.7 to 0.8 of the band for a dense liquid or a crystal by this estimate; on my own control of that shape the offsets had a root mean square of 0.49 of the band and reached 0.91 in 10 seeds. Such a run will sometimes be called off target. It is: its temperature differs from the stated one by more than the stated system's own thermal spread.
  - When the conditions read from the statement give the ensemble as constant energy, or as unspecified, none of this applies.
- **A pressure, a fixed volume delivered.** The same question for the pressure. A production run at the volume a barostatted equilibration left is one way to be at the stated pressure. Three cases.
  - *The statement names a constant-pressure ensemble or a barostat for the measurement* (`names_fixed_pressure_ensemble`: NPT, NPH, isobaric, barostat, constant pressure, read clause by clause as above); *or no stage of the script ever had a barostat; or the reported quantity is the volume itself* (a density, a lattice constant, which a fixed-volume run does not sample). The run fails, as before.
  - *Otherwise* it is judged by what it did: the production run's mean pressure against the stated one. Under a barostat the volume fluctuates with variance sd_V² = k_BT·V·κ_T, and a sample held at a volume δV from the mean sits at a pressure −δV/(V·κ_T) from the target. A volume drawn from that distribution therefore gives a pressure offset with standard deviation k_BT/sd_V; the compressibility cancels. sd_V is measured on the second half of the last barostatted stage. The run passes within max(5 standard errors of the mean pressure, the pressure check's margin, 4·k_BT/sd_V). Four standard deviations of the draw is what the temperature check has allowed a constant-energy run since v0, for the same reason: the state the production run keeps is one draw from the ensemble the equilibration sampled.
  - *The log does not hold the numbers* (no pressure column, fewer than 8 volume rows in the second half of the barostatted stage, no stated pressure in units the script's can be brought to): the check abstains.
  - A weak-coupling barostat makes sd_V too small and the tolerance too wide; a stage still relaxing makes sd_V too large and the tolerance too narrow.
- **Temperature**: thermostatted production, max(5 standard errors, 2 %), with the standard error at least the canonical T·√(2/(3N))/√n; constant-energy production, also at least 4·√(2/(3N)), because a run started from a canonical state at T settles at a temperature that differs from T by a random amount of relative size √(k_B/C_V) ≤ √(2/(3N)). The 2 % floor covers the finite-timestep and thermostat bias of the reported kinetic temperature.
- **Atomic masses** in `element_map` are the standard ones for the elements LAMMPS ships EAM files for: physical constants, not expected results.
- **What the statement fixes, read from its words (vG1, `statement_text.py`).** The model's reading of the statement (step 1) gives the conditions of the measurement. Things a statement states outright are read by patterns over its text, with no model, so the reading is the same for every model and can be tested without one: "epsilon = 0.5 kcal/mol", "sigma = 3.2 Angstrom", "the potential in the file Al99.eam.alloy", "Lennard-Jones", "face-centred cubic", "liquid krypton", "fixed lattice constant 4.05 Angstrom", "a production run of 50000 steps", "a timestep of 2 fs". A reader that does not find its pattern returns nothing and the check abstains. Energies are converted with the standard factors (kcal/mol, kJ/mol, eV, kelvin through k_B), lengths between Angstrom and nm.
- **Reduced units.** In reduced units epsilon, sigma and the mass of the one species are the units, so for a one-component system they are 1 by definition; a script that sets another value does not simulate the reduced state point the statement gives.
- **Relaxation times.** The LAMMPS manual asks for a thermostat relaxation time of about 100 timesteps and a barostat one of about 1000. Under 5 timesteps a Nose-Hoover coupling oscillates faster than the integrator can follow; longer than the whole time the fix acts, it never brings the system to its target. Both are far outside any deliberate choice (my own correct case with a deliberately weak Langevin thermostat has a relaxation time of 20 τ in a run of over 100 τ, and passes), and both are what a time typed in the wrong unit looks like: 0.4 for 400 fs in a femtosecond script, 100 for 100 fs in a picosecond one. Only the last stage that has a coupling of a kind is judged for "too long": a slow coupling in an early stage that a later one supersedes does not set the measured state.

### Log health

| Check | Fails when | Family |
|---|---|---|
| `log_warnings` | LAMMPS printed one of a short list of warnings that mean the dynamics or the measurement are not what the script intends: atoms integrated more than once; no integrating fix; lost atoms; a temperature computed for another group than it is applied to; a g(r) cutoff beyond the neighbour range. Other warnings are recorded and do not fail the run | by the warning |
| `atom_count` | The number of atoms differs between runs in the log | `integration_stability` |
| `motion` | The temperature is exactly zero, or the potential energy exactly constant, through a dynamics run. Or the run started at rest (temperature exactly zero at the first step) and the potential energy per atom rose by less than half of (3/2)k_BT | `ensemble_thermostat`; `initialization` for a start at rest |
| `neighbor_list` | "Dangerous builds" above zero. With rebuild checking off: 3·√(k_BT/m)·dt·(rebuild interval) exceeds half the skin | `integration_stability` |
| `energy_conservation` | Production run with no thermostat, no barostat and no other energy-changing fix: total energy per atom drifts by more than 2 % of the mean kinetic energy per atom over the run, or scatters around that trend by more than 5 % of it | `integration_stability` |

The energy limits are set far above what a sound run shows (my constant-energy control: drift 0.02 %, scatter 0.04 % at a timestep of 0.004 τ; 0.07 % and 0.11 % at 0.012 τ) and far below what an unstable one does (61 % and 10 % at 0.016 τ).

### Outputs and analysis

| Check | Fails when | Family |
|---|---|---|
| `analysis_runs` | `analyze.py` gives no finite value, or a value ≤ 0 for a quantity that cannot be | `analysis_extraction` |
| `phase` | The statement names a liquid, and over the production run the atoms' mean squared displacement is under a quarter of the squared interatomic spacing d², d = (V/N)^⅓. From the run's own output if it records one, otherwise from the diagnostic run | `equilibration` |
| `equilibration` | (a) By construction: the script builds its own starting state and starts collecting the analysed data with no dynamics before it, and the analysis uses that data from its start. (b) By the numbers: `stats.transient_test` finds a transient in a series the analysis averages (or, when the analysis does not average a per-time series, in the potential energy or volume of the production run) | `equilibration` |
| `sampling` | For a diffusion coefficient: the mean squared displacement over the second half of the run grows faster than t^1.25, so the motion is still ballistic. vG1: when it does so after the atoms have moved more than 4 squared spacings, the finding is a drift of the whole system (net momentum), not a short run. vG1, for a g(r) peak: the counting error of the peak bin, 1/√(frames · N · dn/2), is above 5 %. For a mean, the check counts the independent samples it rests on (n/g, g the statistical inefficiency) and records the count, but does not fail a run on it | `sampling_uncertainty`; `initialization` for a drift |
| `data_use` (vG1) | By the probe: the value depends on no row of the second half of the file it reads; or a mean rests on under a quarter of the rows the production run wrote; or the file holds running averages (`ave running`) and the analysis averages them again | `analysis_extraction`; `sampling_uncertainty` for too few rows |
| `extraction` | The value `analyze.py` printed differs from the same quantity computed independently from the raw outputs by its definition. vG1: a reported standard error does not change when the rows it is computed from are put in another order, although they are correlated (statistical inefficiency ≥ 2, lag-1 autocorrelation over three of its standard errors) | `analysis_extraction`; `sampling_uncertainty` for a standard error |

**Why the sample count does not fail a run.** Whether a count is enough depends on the precision the task needs, which the layer does not know. An earlier version failed a run below five independent samples; on my own cases it failed a correct simulation with a slowly fluctuating observable (a density under a slow barostat) in 4 of 5 runs, and caught nothing that another check did not also catch.

**Liquid or solid.** A perfect periodic crystal has no surface to melt from and can stay solid well above its melting point, with temperature, pressure and energy all steady and on target. What tells the two apart is that a liquid's atoms travel. Over a production run their mean squared displacement grows past d²; a solid's stays at the size of its thermal vibration, a few percent of d² (the Lindemann picture: a crystal melts when the vibration reaches about a tenth of the spacing). Below 0.25·d² the check fails, above d² it passes, in between it says nothing. Measured: 0.04·d² and 13·d² for a superheated argon crystal and its melted twin; 0.09·d² and 21·d² for my own Lennard-Jones pair.

*The displacement needs time (vG1).* At thermal speed v = √(k_BT/m) an atom covers the spacing d in the time d/v; a liquid's diffusion coefficient is a few hundredths to a tenth of d·v, so its mean squared displacement passes d² within a few of these times (a Lennard-Jones liquid near its triple point is at about 2·d² after ten of them). A production run shorter than 10·d/v therefore says nothing about the phase, and the check abstains. In v1.4 a diffusion run cut to 20 steps was called a crystal, and the correction that lengthened it was sent back for lacking a melting stage.

*The finding is a measurement (vG1).* "The atoms do not travel" names no setting. When another finding names a cause (a thermostat whose relaxation time is off the scale, a wrong potential), the unmelted crystal may be its effect; the finding is then presented as a probable consequence, like a temperature off target, and does not by itself demand a melting stage of the correction. Alone, it is presented and enforced exactly as in v1.4.

**The transient test** (`stats.transient_test`). The second half of the series is the reference: its mean m₂ and its standard error se₂, with correlation. The first sample, the first 10 %, 25 % and 50 % are each compared with it by a t statistic whose noise comes from the second half only, with n_eff − 1 degrees of freedom and a Bonferroni factor of four. It says "transient" when one of them is significant at 10⁻⁴ **and** the mean of the whole series differs from m₂ by more than 4·se₂: a start that is odd but too short to move the reported mean is not a fault. It gives no verdict for fewer than 8 rows or when the second half holds fewer than 5 independent samples. Measured on stationary synthetic series (`tests/measure_statistics.py`): "transient" in at most 0.1 % of series for lag-1 correlation up to 0.5, at most 0.8 % for 0.8, and 1 to 2.5 % for 0.9 and above when the series has 20 to 200 rows; none in 1000 rows or more.

**The independent estimates** (`properties.py`), each in the script's units and converted to the metric's:

| Quantity | Recomputed as | Tolerance against `analyze.py` |
|---|---|---|
| density | mean of the log's `Density`, or mass·N/V for a system of one element (the script's mass; for the eam family, which resets masses from the potential file, the standard atomic mass of the element `pair_coeff` names) | max(6 standard errors, 10⁻⁴ of the value); 0.2 % where a tabulated mass is used. Up to v1.4: max(6 standard errors, 0.5 %) |
| potential energy per atom | mean of `PotEng` (or `E_pair` + `E_mol`), divided by N unless LAMMPS already normalised it | same |
| lattice constant | (atoms per conventional cell · V/N)^⅓, cubic lattices; vG1: V from one box edge when the box is a cube that stays one | same |
| pressure, temperature, total and kinetic energy per atom (vG1) | mean of `Press`, `Temp`, `TotEng`, `KinEng` | same |
| any of the means above, when the file `analyze.py` reads is written from a variable that is the quantity (vG1) | mean of that column over its rows, when the averaging fix is defined after every earlier run (production rows only) | same, with the standard error of the file's rows |
| self-diffusion coefficient | slope of the mean squared displacement over the second half of the run, divided by 6 | a factor 1.35 either way, or twice the difference between the slopes of the third and fourth quarters of the run if that is larger |
| g(r) first peak position | first maximum of g(r) in the stretch where it first exceeds 1, on the mean of the file's blocks; the highest point, and the same readings of each single block, are accepted too | max(1.5 bins, 1 %) |
| g(r) first peak height | the same maximum | 5 % |
| coordination number | LAMMPS's running coordination at the first minimum after that peak | max(10 %, twice the change across one bin, 0.3) |

Which quantity a task asks for is decided from the words of the metric name (`properties.kind_of`). These are definitions and unit conversions. There is no table of expected values for any system or state point anywhere in the package.

**Why the 0.5 % floor went (vG1).** Two estimates of one mean from one trajectory differ by sampling error and by the rounding of the numbers LAMMPS prints; nothing else separates them. For a liquid's energy 0.5 % and six standard errors are about the same size. For a crystal they are not: 0.5 % of a potential energy of −3.5 eV per atom is 17 meV, more than half of k_BT at room temperature, and an analysis that averages the wrong rows or the wrong table moves the value by a tenth of that. On my own copper case, reading the equilibration run's table instead of the production run's moves the mean by about 1 meV per atom: fifteen standard errors, and a seventeenth of the old floor. On the 30 correct cases of v1.4 the largest difference between `analyze.py` and the independent estimate was 2.4 standard errors (64 runs).

**What a column is (vG1, `properties.column_meaning`).** A file written by `fix ave/time ... v_name` holds whatever the variable's expression says. The expression is evaluated for three arbitrary states of the system (values of `pe`, `ke`, `press`, `temp`, the box edge; `atoms` at its true value) and compared with the quantity's definition evaluated at the same states. If the ratio is the same constant each time, the column is that constant times the quantity: `pe/atoms` in metal units, `pe` in lj units, `lx/6` for a 6×6×6 cubic cell, `density`. A column that is another quantity (`ke/atoms`), an expression that is not a constant multiple, or anything with a compute or an atom property gives no answer, and the estimate comes from the log as before. Where the constant is not 1 (`lx/5` for six cells) the finding says so and lets either file carry the correction.

**A reported standard error (vG1).** A metric whose name says "standard error", "sem" or "uncertainty" is not a mean and is never compared with one. It is judged by behaviour: the rows of the file are put in another order (the timestep column stays) and `analyze.py` is run on the copy. A formula that treats the samples as independent, sd/√n, gives the same number; block averaging and estimates built on the autocorrelation do not. Ignoring the order is a fault only when the samples are correlated beyond doubt: a statistical inefficiency of 2 or more and a lag-1 autocorrelation more than three of its own standard errors above zero. The same formula on samples that are far enough apart passes. Other statistics of a quantity (a fluctuation, a minimum, a ratio, a heat capacity) are recognised by their words and left alone: no estimate, no comparison.

**Which rows (vG1, `data_use`).** The probe already tells which tenths of a file the value responds to. A value that responds to nothing in the second half of the file is not a result over the production run; a mean that rests on under a quarter of the production rows (the last row, the last block) throws away most of the run; and rows written with `ave running` are each already the mean of all earlier samples, so averaging them again counts the first samples in every row. An analysis that leaves out the start (a transient), or stops a fit before the last fifth, is not judged.

The check abstains when the metric is not one of these, when its units are not recognised, or when the outputs do not hold what the estimate needs (for example a density of a mixture when the log has no `Density` column, or a mean from a run with fewer than 8 rows of thermodynamic output).

### Measured

Every check against every one of my own cases, with several velocity seeds and no model: `tests/measure_checks.py`, results in `tests/results/check_measurements.json`, tables in `tests/README.md`.

## How B2 works

One model request per round (`b2_system.txt`, `b2_user.txt`): the statement, the metric, `in.lammps`, `analyze.py`, the log (long numeric tables shortened to their first and last 12 rows), the first 15 and last 5 lines of each other text file the run wrote, what `analyze.py` printed, its own diagnoses from earlier rounds, and how many runs and revisions are left. It is also given the reference text on LAMMPS command syntax. It is asked whether the simulation and the analysis do what the task asks and whether the result can be trusted, and to reply with a verdict, a fault family, a diagnosis and, if the verdict is "wrong", its edits of the files. Verdict "correct" accepts. On the last call, when nothing can be changed any more, it makes no request. B2's logic is unchanged from v0; its reply layout and the reference text changed with D1's, in the shared module.

Each round's `verify_round` event carries `analysis_value`, the value at the start of that round, so the value after B2's first revision (round 2's `analysis_value`) can be reported beside its final one.

## Exactly what D1 has that B2 does not

Shared by both arms, one implementation in `shared.py`:

- the model object (`ctx.llm`) and so the model, its settings and the token accounting;
- the harness limits (runs, revisions, time), and the same reserve: no request with less than 200 s left, and no revision that needs a rerun unless 1.5 times the last run's wall time is left as well;
- the reply layout and the rules stated with it (`prompts/shared_file_rules.txt`, inserted verbatim in both prompts): a correction is given as **edits** of the current file, the lines to replace and what replaces them, which `shared.apply_edit` applies. Lines are matched with runs of spaces taken as one, and must match exactly one place. A whole file is still accepted if a reply gives one;
- a **reference text on LAMMPS command syntax** (`prompts/lammps_syntax.txt`, the same text in both prompts): the form of the commands these tasks use, what their arguments mean and what the output looks like. It is general documentation written from the LAMMPS manual's content, with no worked answer and no advice on what a simulation should contain;
- the **note that a revision was rewritten by the crash-fix step** (`shared.crash_fix_note`, from the harness's `ctx.script_from_crash_fix`), with LAMMPS's error message;
- the reply parser, and the guards on the result of a proposed revision (only `in.lammps` and `analyze.py`; `analyze.py` must parse, read a file, keep the reporting line and not report a typed constant; `in.lammps` must still run something, keep writing the files `analyze.py` reads, and not print typed numbers into a file or start a shell);
- one re-ask per round when a reply cannot be used, in the same conversation, with the reasons (`prompts/reask.txt`);
- the names of the eight fault families (the harness's reporting vocabulary).

D1 only:

1. **The statement's conditions as data**: a separate request that extracts them, made without sight of the script.
2. **The checks**: computation on the script, the log, the outputs and (through the probe) the behaviour of `analyze.py`, with stated thresholds.
3. **The verdict from the checks**: D1 revises only when a check fails. B2 revises whenever the model says "wrong".
4. **Findings in the repair prompt**: what was measured, against what, and what to change, causes before symptoms. This is the only domain guidance in any D1 prompt.
5. **A look at the proposal before it is applied**: the corrected script is re-examined by the failing checks, and a corrected `analyze.py` is run on a copy of the outputs and re-checked. Both use the same single re-ask that B2 has; they do not add one.
6. **Confirmation by the check that asked**: a revision after which the check can no longer be made is not accepted as a repair.
7. **A scope for each correction**: commands that no failing check concerns may not change.

B2 only:

1. **The raw log and output-file excerpts in every prompt.** D1's repair prompt has the statement, the two files and the findings; it shows the same log and output excerpts only when a finding concerns the analysis, and nothing of them when the findings concern the script. D1's checks read the log and outputs directly.
2. **The verdict and the fault family from the model.**
3. **A model request on every round** in which something can still change. D1 makes none after round 1 unless a check fails.

Neither arm tells the model whether the task is a control; B2's prompt says the files may be right or may contain a mistake, in one sentence, with equal weight.

### Why edits and a syntax reference, and why B2 gets both

In my stage 2 runs with whole-file replies, 13 of B2's 29 applied script revisions stopped LAMMPS on their first run, and 4 of 28 of D1's in its development passes: invented keywords, and `fix ave/time` arguments that do not fit together. Those are failures of writing LAMMPS, not of judging a simulation, and a control that loses to them says little about verification. An edit cannot disturb lines it does not name, and the reference removes the need to recall syntax. Neither is a physics check, so both arms get them, in the shared layout. What D1 has that B2 lacks is unchanged: the checks, their evidence, and the rules that follow from knowing what was found wrong.

## Inputs, and what the layer never does

Inputs are the hook context only: the statement, the metric name and units, the working directory, the given files, the run history and the analysis result. No reference values, no network, no files outside the working directory and the given directory, no branch on which task is running (the context has no task id).

- Model requests go only through `ctx.llm` (`shared.ask`).
- LAMMPS is started only through `ctx.run_extra_lammps`, for the diagnostic run, which the harness counts against the budget.
- Files change only through `HookDecision.revise(files=...)`.
- The probe and the pre-check of a corrected `analyze.py` run Python on **copies** in the run's private temporary directory. This is the one thing the hooks do that the hook interface does not name. The harness records any change to the working directory that a decision did not ask for; these leave none.
- A revision never types a result: the guards refuse an `analyze.py` that reports a constant or reads no file, and a script that prints typed numbers into a file. The guards are heuristics on the text, not a proof; every revision's diff and its new numeric literals are kept in the decision's evidence (`diff`, `new_numeric_literals`) for the reviewer and the analyst.

### After a revision stops LAMMPS

When a revised script fails, `LammpsAgent`'s crash-fix loop rewrites `in.lammps` until it runs, and the harness now tells the hook (`ctx.script_from_crash_fix`, `ctx.revision_files`). D1 trusts the rewrite no more than its own revision: each round verifies whatever is in the working directory from scratch, so a rewrite that reintroduces the fault, or adds another, is found by the same checks. D1 records the fact and tells the model, in the next repair prompt, that the script shown is the crash-fix rewrite and what the error was; B2 is told the same. D1 does not yet put back the last script that ran cleanly. With edits, the syntax reference, the integrator pre-check and the scope rule, a revision that stops LAMMPS should be rare; if the next measurement shows otherwise, reverting is the next thing to build.

## What the layer cannot detect (vG1)

Stated by family. "No check" means the layer accepts the run unchanged.

- **`units_parameters`.** Wrong masses when the pair style takes them from the potential file, or with more than one atom type. A wrong composition or wrong type assignment in an alloy when the script sets no masses. Element order in `pair_coeff` for plain `eam`. A relaxation time that is wrong by less than the bounds of `coupling_times` allow (a factor ten either way passes). A temperature, energy or length given in one unit and typed in another where the statement and the script use different temperature scales. Any parameter the statement does not state and the checks do not derive (box shape, neighbour settings beyond the skin).
- **`force_field`.** The wrong potential file when the statement names none. Lennard-Jones parameters the statement does not state, or states in a form the reader does not know. Anything about mixtures: mixing rules, per-pair parameters. Many-body potential settings.
- **`integration_stability`.** A timestep that conserves energy at constant energy and still shifts an average (the error of a sound integrator grows as the square of the timestep; at 0.012 τ my own case moved its potential energy by 6 seed SDs with a drift of 0.07 %). A too-large timestep when no LAMMPS run is left for the diagnostic.
- **`ensemble_thermostat`.** A thermostat or barostat unsuited to a property other than a diffusion coefficient (Berendsen for a fluctuation). A friction thermostat under a transport property the layer cannot recompute. A Langevin thermostat whose estimated share of the friction is under 5 % and which still lowers the coefficient (a fifth at a share of 4 %, measured on a dense liquid). A fixed-volume production run at the wrong pressure when the log holds too few volume rows of the barostatted stage.
- **`initialization`.** A wrong starting structure when the statement does not name the structure, or builds it with `lattice custom`. A solid that should be a liquid when the statement does not name the phase; a crystal that melted or was damaged by too hot a start (the displacement test is only made for a stated liquid). A net momentum that does not show in a mean squared displacement (any task that measures something else).
- **`equilibration`.** A transient hidden in a file with fewer than 8 rows, or in a series too correlated for the test to give a verdict, when collection does not start with the simulation. A too-short equilibration before a g(r) or mean-squared-displacement measurement when the potential energy of the production run happens to look settled.
- **`sampling_uncertainty`.** Whether a run is long enough for the precision the task needs, when the statement does not give its length: the layer does not know that precision, and counts independent samples without failing a run on the count (my own correct cases go down to 2). g(r) from few frames when the peak bin still counts enough pairs. A standard error from an estimator that looks at the order of the samples and is still wrong (blocks shorter than the correlation time); a standard error when the file the analysis reads has fewer than 20 rows; any other reported statistic (a fluctuation, a confidence interval).
- **`analysis_extraction`.** Any metric outside the eleven quantities above. Any of them when the outputs lack what the estimate needs. A fit window that moves a diffusion coefficient by less than about a third, unless it lies wholly in the first half of the file. A wrong quantity that happens to agree with the right one within six standard errors. An analysis of a g(r) file that reads the wrong block.

Also: scripts with loops, jumps or includes (most script-order checks abstain); logs in `thermo_style multi`; statements in kelvin for scripts in reduced units; and anything D1's model request misreads in the statement.

## What changed in v1.1

After the first dev batch (D1 16 of 30, B2 16 of 30). On four dev tasks no check had fired; on a fifth the fault was found each time and the correction failed twice. Every change is a rule about what is physically wrong, with its constants derived or measured as stated above; none refers to a task, a file or a value.

| Change | What it does | Why it is general |
|---|---|---|
| The diagnostic run | Measures displacement and constant-energy conservation in one extra LAMMPS run when a check asks | Both are standard observables defined for any system, units style and ensemble |
| `phase` (new) | Finds a "liquid" that is still a crystal | Liquids diffuse and solids do not, whatever the potential; the scale is the interatomic spacing |
| `timestep` (c) (new part) | Finds a timestep a thermostat was hiding | Energy conservation at constant energy is the definition of a sound integration |
| `thermostat_dynamics` (new) | Finds a friction thermostat that sets a diffusion coefficient | The Einstein relation and the form of the Langevin friction; applies to any fluid and units |
| `motion`, start at rest (new part) | Finds a sample a thermostat never started | Equipartition between kinetic and potential energy |
| `ensemble`, NVT with no thermostat (new part) | Finds a canonical average taken at constant energy | The canonical spread of a constant-energy run's temperature |
| `temperature`: what it suggests | For an unthermostatted production run it now says to thermostat that run, unless the statement asks for constant energy | Follows from the row above. Before, it said to thermostat the equilibration, and a correction that did exactly that passed the check 12 K off target |
| `pressure`: zero | A target of zero needs no units | Zero is zero in every unit; the check used to abstain |
| Edits to a file the findings do not concern | Dropped, instead of sinking the whole reply | D1 knows which file a finding is about; a stray edit to the other file is outside the correction |
| The form of `fix` and `compute` lines | A corrected script with a line that is not `ID group-ID style ...` goes back to the model before a run is spent | LAMMPS's own command form. In a debugging run the model wrote `fix nve all`; LAMMPS stopped, and the crash-fix loop then used up the budget |

Not changed in v1.1's first commit: B2's behaviour, the shared reply layout and its parser, the syntax reference, and every check for a family with no dev task.

One thing found in code both arms share, and fixed for both on the planner's decision (2026-11-28, the commit after v1.1's first): the parser used to take an `=== EDIT ===` block only when it was closed with `=== END EDIT ===`. It now also ends a block where the next block begins or the reply ends, the same for B2 and D1. Before the fix a reply with unclosed blocks was read as having no edits; that cost D1 a re-ask on one run of the dev batch and a failed run in each of my last two debugging passes, and B2 loses the same way on such a reply. Nothing else in B2 changed: no prompt, budget or rule.

## What changed in v1.2

One rule, after the correct twins of the faulty dev tasks were measured (`tests/reports/dev_twins_v1.1.md`). The v1.1 rule "NVT asked, no thermostat in the production run" failed on the shape of the script alone, and so failed a correct constant-energy run that sat on the stated temperature, on a statement that gave a temperature and a fixed volume and named no ensemble.

| Change | What it does | Why it is general |
|---|---|---|
| `ensemble`, a temperature at constant volume and a constant-energy production run | When the statement's words do not name the canonical ensemble or a thermostat, the run is judged by its mean temperature: within T·√(2/(3N)) of the target it passes, outside it fails. When the words do name it, the rule is as in v1.1 | The band is the canonical standard deviation of the temperature of N atoms, from equipartition; nothing in it comes from a task |

Nothing else changed: no other check or threshold, no prompt, the pre-check on a correction (it must still thermostat the production run), the re-ask limit, B2.

## What changed in v1.3 and v1.4

Two rules and one exemption, after I listed shapes not in the dev tasks on which v1.2 fails a run for its form (`tests/reports/weaknesses_v1.2.md`). Measurements, derivations and what each change costs are in `tests/reports/revision_v1.3.md` and `tests/reports/revision_v1.4.md`.

| Change | What it does | Why it is general |
|---|---|---|
| `ensemble`: a pressure asked, a fixed volume in the production run | When the statement names no constant-pressure ensemble, a barostatted stage came before, and the quantity is not the volume, the run is judged by its mean pressure, within 4·k_BT/sd_V of the stated one | The tolerance is the pressure spread of a volume drawn from the constant-pressure distribution, measured on the run's own barostatted stage |
| The word tests: clause by clause | A thermostat or barostat named only for the preparation of the sample, or said to be absent or switched off, no longer counts as naming the ensemble of the measurement | The statement's own words, read without a model |
| `thermostat_dynamics`: a thermostat the statement asks for | A Langevin thermostat that the statement asks for during the measurement passes | The statement's own words: its friction is a condition of the task |

**v1.3 against v1.4.** v1.3 also replaced the 5 % share line of `thermostat_dynamics` by a measurement: a diagnostic run without the thermostat, failing only when the two coefficients differed by more than one run can resolve (for 500 atoms, less than about 60 % of the coefficient left). The planner took that back before any batch ran it. A Langevin thermostat always lowers the coefficient, so the loss is a bias and not a draw, and "one run cannot tell" is no reason to pass it; the measurement also cost a LAMMPS run twice as long as the task's. v1.4 has v1.2's share rule again, with the measured table above as its justification, and no friction diagnostic.

Not changed since v1.2: every other check and threshold, the one-standard-deviation band, the pre-check on a correction (a correction of an ensemble finding must still put the thermostat or barostat in the production run), the diagnostic run, the prompts, the re-ask limit, `shared.py`, `b2.py`, `lammps_script.py`.

## What changed in vG1

The guided revision. Its input was v1.4, the dev tasks, and one table: strict repairs of v1.4 against B2 by failure mode on the held-out set. v1.4 was behind B2 on sampling, analysis and force field, and with three of four models on initialization and units; ahead on equilibration and thermostat. Nothing else of the held-out set was seen. The new cases are in `tests/cases/build_cases.py` and the measurements in `tests/reports/guided_vG1.md`.

| Change | What it does | Why it is general | My case that shows it; the correct case it must leave alone |
|---|---|---|---|
| `statement_text.py` (new) | Reads what a statement states outright, by patterns over its words | The ways such conditions are written in English, and tables of physical constants | unit tests |
| `force_field`: kind, file, epsilon, sigma | Compares the statement's potential with `pair_style` and `pair_coeff` | The statement's own words; unit conversions; the definition of reduced units | `ar_liquid_nvt_pe__epsilon_in_ev`, `__sigma`, `lj_liquid_nvt_pe__sigma_not_one`, `cu_npt_density__wrong_potential`; `ar_liquid_nvt_pe`, `ar_liquid_nvt_pe_metal` (the same parameters converted to eV and ps) |
| `force_field`: the element of an EAM potential | Where the statement names a substance and no file, the potential file must be one for that element (its symbol in the file's name, or among the names an alloy file is read with) | The statement's own words | unit tests |
| `mass` (new) | Compares the script's mass with the substance's | Standard atomic masses; the mass is the unit in reduced units | `ar_liquid_nvt_pe__mass`, `lj_liquid_nve_diffusion__mass`; `ar_liquid_nvt_pe`, `cu_npt_density_mass_line` |
| `structure` (new), `state_density`: fixed lattice constant | Compares the named crystal structure and a fixed lattice constant with what the script builds | The statement's own words; a³ / (atoms per cell) | `lj_solid_langevin_pe__sc_lattice`, `cu_nvt_pe_log__lattice_constant`; `lj_solid_langevin_pe`, `cu_nvt_pe_log` |
| `coupling_times` (new) | Finds a thermostat or barostat relaxation time off the scale of the simulation | The integrator must resolve the coupling, and the coupling must act within the run; the LAMMPS manual's own guidance | `ar_liquid_nvt_pe__damping_in_ps`, `lj_liquid_nvt_pe__weak_thermostat`; `lj_liquid_langevin_weak_diffusion`, `lj_liquid_npt_density` |
| `run_length` (new), and a correction must keep stated run lengths and timestep | Compares the stages with the statement, and sends back a correction that changes what the statement fixes | The statement's own words. A result reached by another simulation than the stated one is not a repair | `lj_liquid_nvt_pe_stated_run__short_production`, `__short_equilibration`; `lj_liquid_nvt_pe_stated_run` |
| `data_use` (new) | Finds an analysis that uses the early rows only, a small part of the rows, or averages a running average | What a time average over a run is | `lj_liquid_nvt_pe__last_block`, `__first_blocks`, `lj_liquid_nvt_pe_running__averaged_again`; `lj_liquid_nvt_pe_skip`, `lj_liquid_nvt_pe_second_half`, `lj_liquid_nvt_pe_running` |
| `extraction`: tolerance | A mean within max(6 standard errors, 10⁻⁴), not 0.5 % | Two estimates of one mean from one run differ by sampling error only | `cu_nvt_pe_log__equilibration_table`; every correct case |
| `extraction`: the analysed file's own column | Uses the file `analyze.py` reads where its variable is the quantity | The variable's expression against the quantity's definition | dev lattice-constant and energy tasks (the estimate now exists, or has twenty rows behind it instead of eleven) |
| `extraction`: four more quantities; a cubic cell from one edge | Pressure, temperature, total and kinetic energy per atom | Means of thermodynamic columns | `lj_liquid_nvt_pressure__temperature_column`; `lj_liquid_nvt_pressure` |
| `extraction`: a reported standard error | Judges whether it accounts for correlation | Reordering independent samples changes nothing; reordering correlated ones changes a correct error | `lj_liquid_nvt_pe_error__naive`; `lj_liquid_nvt_pe_error`, `lj_liquid_nvt_pe_error_sparse` |
| `kind_of`: statistics are not means | A metric named as a standard error, a fluctuation, a minimum, a ratio, a confidence interval or a partial pressure is never compared with a mean; a potential energy is taken per atom only where the name or the statement says so | In v1.4 a name containing a quantity's name (density, potential energy, lattice, peak) was taken for that quantity's mean whatever else it said, which fails a correct analysis of such a metric and asks the model to replace it | unit tests; under v1.4 the correct `lj_liquid_nvt_pe_error` fails `extraction` in every run |
| `sampling`: drift | A t² displacement after many spacings is called a drift, with its own correction | Thermal motion is ballistic only within a fraction of a spacing | `lj_liquid_nve_diffusion_plain_msd__net_momentum`; `lj_liquid_nve_diffusion_plain_msd` |
| `sampling`: g(r) counting error | Fails a peak read from a bin with a counting error over 5 % | Poisson statistics of the pair count | `lj_liquid_nvt_rdf__one_frame`; `lj_liquid_nvt_rdf` |
| `extraction`: a standard error that looks at the order and is still wrong | Where the column is the quantity and the series holds 50 independent samples, compares the number with sd·√(g/n): 2.5 times under or 4 times over fails | Two sound estimators of one error agree far better than that | `lj_liquid_nvt_pe_error__short_blocks`; `lj_liquid_nvt_pe_error` |
| `phase`: needs time; a measurement, not a cause | Abstains when the production run is shorter than 10·d/v; no longer demands a melting stage when another finding names a cause | A liquid needs a few crossing times to move a spacing; a finding that names no setting may be an effect | `lj_liquid_nve_diffusion__short_run`, `ar_liquid_nvt_pe__damping_in_ps` (in v1.4 the right correction of each was refused); `lj_liquid_npt_density_melted__no_melt` and the dev task with a superheated crystal still fail |
| `force_field`: tail and shift from the words | "plain truncation", "truncated and shifted", "with / no tail correction" are read from the statement when the model's reading gives none | The statement's own words | unit tests; `lj_liquid_nvt_pe_tail__no_tail` |
| `state_density`: the number to write | The finding gives the lattice constant (or the reduced density) that yields the stated density | Arithmetic the model otherwise has to do | `lj_liquid_nvt_pe__density` |
| scope: `units` | The checks that find a number on the wrong scale may have the `units` line corrected | A units-style slip is corrected at one line, which v1.4's scope rule refused | unit tests |
| `spec.normalise`: equivalent wordings | "Kelvin", "nvt", "fluid", "864" as text and the like are read as what they mean | In v1.4 such a reply dropped the value, and every check that needs it abstained silently; the reading is a model's, and models word it differently | unit tests |

Not changed: every v1.4 check's rule and threshold other than the ones above (ensemble, pressure, temperature, thermostat dynamics, timestep, the log checks, the phase check's displacement thresholds, equilibration and its transient test); the diagnostic run and when it is asked for; the number of rounds, re-asks and model requests; every prompt; `shared.py`; `b2.py` and its prompts (byte-identical). D1 makes no more model requests and no more LAMMPS runs than v1.4; the new checks cost one more run of `analyze.py` on a copy for a standard-error metric, and nothing otherwise.

## Arm D2: the script checks before the first run (in sample)

Built in `d2_prerun.py` for the arm `tools/rvD2` (B0's rewrite of the given script, then MD Doctor). **It is in sample:** it was designed after the test results were seen, on top of vG1's category-guided checks, and is compared with RVG1 batches that were run earlier.

In D1 every finding comes after a LAMMPS run, including those the script alone shows. D2 makes those before the first run. After a run it is D1: `MDDoctorPreRun.verify` is `MDDoctorFixed.verify`, inherited.

1. **The statement's conditions** are read as in D1's first round (the same request). D1 finds them in the earlier decision afterwards and does not ask again.
2. **Which checks can be made before a run is decided by what each check reads, not by a list.** Every check is run on the material as it is before a run: the statement, the metric, the script, `analyze.py` as given, the given files, an empty log, no analysis result. Every name it reads from the material is recorded. A check is made before the run when, on this script, it read nothing that a run produces and wanted no diagnostic run. Since it read none of it, it returns after the run what it returns now, so a finding made here is one D1 makes in its first round on the same script.
3. **A finding that `analyze.py` could resolve waits**, as does every finding of the checks that judge the analysis: a corrected analysis can only be tried on a run's files.
4. **The correction is D1's.** The checks that are left are handed to `MDDoctorFixed.verify` itself, in place of all of them. The request, the findings text, the rules for what a correction may change (`scope_problems`, `statement_fixed_problems`, the form of `fix` and `compute` lines), the look at the corrected script by the failing check, and the reply handling are D1's code, called as it is.
5. **It counts as a round and as a revision.** The agent applies the revision as the harness does after a run, counts it against the task's revisions, and keeps the decision with the others. The rounds after the run see it as an earlier round: a correction made here is confirmed or not by the checks on the run that follows, and D1 has one revision fewer left.
6. **No LAMMPS run is made**, whatever a check asks for.

**Two things the agent may do early, to hide waiting time** (`tools/rvD2`). Neither changes what is asked or what is run. The first is on by default there; the second is off unless a run asks for it, because on the one pilot that tried it, it cost more time than it hid (`tools/rvD2/README.md`).

- **The statement's conditions while the script is written.** `read_conditions` is the request of step 1 on its own. It does not show the script, so the agent makes it while the rewrite is still being written and hands the result to `precheck`, which then asks nothing.
- **The diagnostic run beside the first run.** `diagnostic_before_run` tells the agent which diagnostic LAMMPS run D1 will ask for in its first round after the run, as far as that can be told before the run: what the checks want from one on the material as it is before a run, built into a script by D1's own builder (`diagnostics.instrument`). The agent makes that run beside the first run and gives D1 its result if D1 then asks for exactly that run (the same script text, label and copied files); otherwise D1's request is run as always. The hook itself makes no run. What a check wants can change once the run exists: a script that records the atoms' displacement itself needs no diagnostic run after it, and the run made early is then a run of the budget spent for nothing.

**What this arm gives up.**

- **Every finding that needs the run.** Most checks do: on the scripted and replayed cases only `structure`, `force_field`, `element_map`, `mass`, `run_length` and `ensemble` were made before every run, and `pressure`, `state_density`, `thermostat_dynamics`, `phase` and `temperature` before some. A thermostat set to the wrong temperature is found from the log, after the run, as in D1.
- **One request's worth of findings.** D1's first round gives the model every finding at once, those from the script and those from the run. Here the script findings are corrected first and the run's findings come in the next round, with one revision already used.
- **The family may differ from D1's.** D1 reports the family of the first failing check that names a cause, among all checks; here it is the first among those made before the run, and it is carried into the later rounds.
- **A statement that the model misreads costs a correction without any run behind it.** The checks rest on the statement's conditions as the model read them. A condition read wrongly fails a check before the run exactly as it fails it after the run in D1, and the correction is then made on a script that may have been right.

**Where a false alarm can pass.** Nowhere that D1 does not already let one pass: a check made before the run returns what it returns after it. What changes is the cost of one. In D1 a wrong finding on a correct script is acted on after a run that was made anyway; here the script is rewritten before any run, and the run that is then made is of the rewritten script. On the replay of the RVG1 batches (`tests/replay_prerun.py`) three control runs of one model were flagged before the run, all three flagged by D1 after the run as well: two where the rewrite had removed the thermostat before the production run, one where the model read a condition into the statement that it does not state.

## Files

| File | What it is |
|---|---|
| `hooks.py` | `get_hook`, the harness's entry point |
| `d1.py`, `b2.py` | the two arms |
| `d2_prerun.py` | arm D2: D1, and D1's script checks before the first run |
| `shared.py` | everything the arms have in common (no physics) |
| `spec.py` | D1: the statement's conditions |
| `statement_text.py` | what a statement fixes outright, read from its words without a model (vG1) |
| `checks/base.py` | the check interface and `Material`, what the checks work from |
| `checks/statement.py`, `checks/temperature.py` | statement against script |
| `checks/log_health.py` | log health |
| `checks/sample.py` | phase and thermostat dynamics |
| `diagnostics.py` | the diagnostic LAMMPS run: what is added to the script and how its result is read |
| `checks/outputs_checks.py` | equilibration, sampling, extraction |
| `lammps_script.py`, `lammps_log.py`, `outputs.py` | readers for the script, the log and the output files |
| `properties.py` | the independent estimates and unit conversions |
| `probe.py` | what `analyze.py` does with a file, by trial |
| `stats.py` | standard errors with correlation; the transient test |
| `prompts/` | every prompt, as text files with `{{placeholders}}`; `shared_file_rules.txt` (the edit layout) and `lammps_syntax.txt` (the reference) go into both arms' prompts |

Tests, cases and how to run them: `tests/README.md`.
