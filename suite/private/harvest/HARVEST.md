# Fault harvest: what unmodified LammpsAgent gets wrong from scratch (private)

2026-11-26. GPU job 20326 (`mddr`), submitted 22:07 and cancelled 23:34 local time: 87 minutes, inside the
two-hour box. Nothing of the suite builder's is left running.

## What was run

`harvest.py` builds the upstream class `ursa.agents.LammpsAgent` (ursa-ai 0.18.0; no subclass, no hook, no
template, summary step off, 4 MPI processes) for each of the 20 prompts in `prompts.json`. The prompts are short
descriptions inside the suite's scope: six Lennard-Jones fluid or solid prompts in reduced units, two for argon
in `real` units, eleven for EAM metals and the CuNi alloy, one for a binary Lennard-Jones mixture; the properties
are density, potential energy per atom, lattice constant, radial distribution function and self-diffusion. The
potential is passed through upstream's user-potential arguments. Every LAMMPS launch is serialized and limited
to 300 s by `tools/lmp_locked.py`.

Four passes through the self-hosted Qwen (`cs2680-model`):

| Pass | Model configuration | Crash-fix attempts | Prompts |
|---|---|---|---|
| r0 | the harness's `qwen.json` as it is (thinking on, 16384-token cap) | 3 | 20 |
| r1 | `qwen_long.json`: the same with the cap raised to 40000 | 3 | 8 (those that died at the cap in r0, plus four others) |
| r2 | `qwen_nothink.json`: the same with thinking switched off per request | 3 | 20 |
| r3 | `qwen_nothink.json` | 10 (upstream's default) | 20 |

r1 to r3 are deviations from "the harness's configuration". They were added when r0 showed that most failures
had nothing to do with LAMMPS (below). They are reported separately.

## Outcome: almost nothing fails silently, because almost nothing runs

68 runs, 254 model requests.

| Pass | Runs | Exit 0 | LAMMPS still failing after the last fix | Agent died: empty reply | Agent died: malformed JSON |
|---|---|---|---|---|---|
| r0 | 20 | 1 | 12 | 7 | 0 |
| r1 | 8 | 0 | 6 | 2 | 0 |
| r2 | 20 | 1 | 10 | 2 | 7 |
| r3 | 20 | 1 | 4 | 3 | 12 |
| all | 68 | **3** | 32 | 14 | 19 |

- **Exit 0: 3 of 68 (4 %).** All three are wrong. None prints the `RESULT` line the prompt asks for, so none
  could be compared with a number automatically; they were read by hand against the suite builder's own
  simulations of the same prompts.
- **Empty replies.** With thinking on, a request that is still thinking at the token cap returns an empty
  answer, and upstream's `json.loads` raises. In r0 this ended 7 of 20 runs (7 of 68 requests at the cap). Raising
  the cap to 40000 did not remove it (2 of 29 requests still hit the cap).
- **Malformed JSON.** With thinking off, the model's JSON-wrapped script is often not valid JSON (unescaped
  control characters, text after the object). Upstream has no retry; the run dies.
- **LAMMPS errors.** The rest: commands before `create_box`, invented keywords, arithmetic inside arguments,
  `fix ave/time` syntax. Ten fix attempts instead of three moved one run to exit 0.

For the planner and the runner: this is the model, not the harness. Through Qwen as configured in
`harness/models/qwen.json`, about a third of from-scratch `LammpsAgent` runs end in an agent exception before
LAMMPS is the problem. Arms that only repair a given script make far fewer and shorter requests, so the rate there
may be lower, but a hook that asks the model for a full rewritten script will meet the same cap.

## The three silent failures

| Run | Prompt | What the script does | What is wrong | Suite builder's own value |
|---|---|---|---|---|
| `p02_r0` | LJ liquid density, NPT, T* 0.90, P* 0.50 | 100000 NPT steps from the lattice, Tdamp = Pdamp = 0.1 (20 timesteps), then stops | No equilibration split, no average, no result; `Dangerous builds = 4`. The thermo density near the end (0.79 to 0.80) is close to right, by luck of a long run | 0.7990 |
| `p10_r2` | Cu potential energy per atom, 300 K | 4000 atoms, no `velocity` command, `fix npt` at 300 K, 3000 steps | Atoms never move: T is 1e-19 K throughout. Reports the total energy of 4000 atoms at 0 K (-14160 eV) | -3.5000 eV per atom |
| `p11_r3` | Al density, 300 K, 1 bar | no `velocity` command, `fix npt temp 300 300 100.0 iso ... 1000.0` under `metal`, 60000 steps | T is 1e-21 K throughout; the box is still relaxing at the end (pressure -10000 bar, density 2.61 and falling); "average" is a file of single snapshots | 2.5753 g/cm^3 |

Two of the three have the same fault, which was only a candidate in the fault table before the harvest: **no
initial velocities on a perfect lattice under a Nose-Hoover thermostat leaves the system at 0 K for the whole
run, with no warning.**

## Latent faults in the scripts the model wrote

A script that crashes on syntax still shows the scientific choices the model made. `label.py` counts, by stated
rules, the choices that would have given a wrong answer silently once the syntax was fixed, in the last script of
every run that wrote one (54 of 68; 29 in `metal`, 18 in `lj`, 5 in `real` units, 2 with an invalid `units reduced`). The four passes use the same 20
prompts, so the scripts are not independent samples; "prompts" is the number of distinct prompts on which the
choice appeared.

| Scripts (of 54) | Prompts (of 20) | Family | Latent fault | Rule |
|---|---|---|---|---|
| 22 (of 29 `metal`) | 11 | units_parameters | Damping times with femtosecond values under `metal` (Tdamp 100 ps, Pdamp 1000 ps) | Tdamp >= 10 or Pdamp >= 100 |
| 20 | 15 | initialization | Velocities created at the target temperature on a perfect lattice | harmless with a working thermostat, T/2 without one |
| 16 | 12 | initialization | No initial velocities at all under a thermostat | no `velocity` command |
| 14 | 9 | sampling_uncertainty | No time average: the answer would be one instantaneous value | no `fix ave/*` |
| 13 | 7 | ensemble_thermostat | Damping shorter than 25 timesteps | manual suggests about 100 and 1000 |
| 12 | 10 | equilibration | One `run` only: nothing separates equilibration from production | |
| 6 (of 9 on the three prompts that ask for it) | 3 | force_field | Tail correction asked for, no `pair_modify tail yes` | |
| 4 | 4 | sampling_uncertainty | Production shorter than 5000 steps | |
| 3 (of 5 `real`) | 2 | units_parameters | Damping times with picosecond values under `real` (0.1 fs, 1 fs) | Tdamp <= 1 or Pdamp <= 10 |
| 3 (of 18 `lj`) | 3 | units_parameters | A lattice constant given to `lattice` under `lj`, where it is read as a reduced density | argument > 1.3 |
| 3 | 3 | sampling_uncertainty | `fix ave/time ... ave running` | |
| 2 (of 5 `real`) | 1 | units_parameters | Timestep with a picosecond value under `real` (0.002 fs) | timestep <= 0.01 |
| 1 | 1 | units_parameters | 10 GPa typed as `iso 10.0 10.0` under `metal` (10 bar) | |
| 1 | 1 | integration_stability | Two integrating fixes in force at a run | |

By hand (`labels.json`, `by_hand`): an extensive energy reported as per atom, a system eight times the size asked
for, and a run that extracts no result at all.

Not seen at all: wrong mixing rules and swapped element order (the pair settings, cross terms and element
order included, were given to the agent, as upstream intends), and any analysis fault (LammpsAgent writes no
analysis script with the summary step off).

## What this changes in the suite

1. **Units of time-valued parameters** is the best-attested fault in the harvest (22 of 29 `metal` scripts) and
   also in the forum (F2) and the manual (L2). The units family gets four tasks, two of them on damping or
   timestep values.
2. **No initial velocities** moves from candidate to planned in the initialization family, with the harvest as
   its source (`p10_r2`, `p11_r3`).
3. **No equilibration split, no time average, runs too short** support weighting toward equilibration and
   sampling, as the brief already asks.
4. A missing tail correction is common where one is asked for, which supports the pilot's force-field task.
   The harvest says nothing about mixing rules, cutoffs or analysis faults; those are weighted from the
   literature and the manual alone.
5. The frequencies are a weak input: three model configurations, one model, 20 prompts written by the suite
   builder. They rank faults; they do not estimate rates.

## Files

`prompts.json` the prompts; `harvest.py` the driver; `qwen_long.json`, `qwen_nothink.json` the two extra model
configurations; `runs/<prompt>_<pass>/` per run: `result.json`, `events.jsonl` (token counts per request),
`attempt_NN.in.lammps` and `attempt_NN.out.txt` (each attempt's script and output tail), `final.in.lammps` and
`final.stdout.txt`, or `last_script.in.lammps` and `last_log_tail.txt` when the agent died; `runs/summary.json`
and `summary.txt` from `summarize.py`; `labels.json` from `label.py`.
