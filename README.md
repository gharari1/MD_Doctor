# MD Doctor

MD Doctor checks the physics of a molecular-dynamics simulation that an LLM agent wrote and ran, and sends the agent
back to fix what it finds. This repository holds two things:

- **The reproduction kit** (`repro/`): it reruns any harness arm with any model in containers on another machine
  and checks the result against ours. With it come only the files it builds and scores with: the agent harness
  (`harness/`), the 42-task LAMMPS suite with its scorer and private references (`suite/`), the code of each arm
  (`tools/` and `repro/code/`), and the environment pins (`env/`, `repro/env/`).
- **The result figures of our blog post** (`figures/`): their scripts and outputs, and the measurements they read:
  the per-model, per-arm table `analysis/out/comparison_2026-12-03/comparison.csv` and the run files the scripts
  open (`runs/`). `figures/README.md` lists each figure, its command, its inputs and the software it was drawn with.

The agent is URSA's `LammpsAgent` (ursa-ai 0.18.0). Each task gives it a statement of what to simulate, a LAMMPS
script and an analysis script; 22 of the 28 test tasks have one planted fault, 6 are correct controls. A broken run
counts as **repaired** when the value the agent reports is within the task's tolerance of the held-out reference
(`suite/score.py`, field `within_tolerance`). The **repair rate** is the share of broken runs repaired.

## The four arms

| Arm | Name | What it is | Code |
|---|---|---|---|
| `B0` | Baseline | The agent alone: it rewrites the script from the statement, runs LAMMPS and reports; no checks | harness arm B0 |
| `B1` | Full LLM check | B0's rewrite, then a generic LLM re-check of the result after each LAMMPS run (no MD Doctor checks) | `tools/rvlc`, `repro/code/vG1/src` |
| `D1` | MD Doctor | B0's rewrite, then MD Doctor's physics checks (vG1) after each LAMMPS run | `tools/rvG1`, `repro/code/vG1/src` |
| `D2` | MD Doctor 2 | MD Doctor with its script-only checks moved before the first LAMMPS run | `tools/rvD2`, `repro/code/rvD2/src` |

## Our result (what the kit compares against)

Repair rate on the broken test tasks, in percent: the mean over seeds 0, 1 and 2 of each seed's rate (22 broken
tasks per seed), ± the sample standard deviation over the three seeds, and in brackets the repaired runs out of 66.
A run that was not counted (a model-service failure, or a check the run failed for a reason outside the arm) counts
as a failure here. The kit's comparison uses the counted runs; `repro/reference/expected.json` holds both, per task.

| Model | Baseline (B0) | Full LLM check (B1) | MD Doctor (D1) | MD Doctor 2 (D2) |
|---|---|---|---|---|
| Claude Haiku 5.5 | 16.7 ± 2.6 (11 / 66) | 90.9 ± 0.0 (60 / 66) | 69.7 ± 2.6 (46 / 66) | 71.2 ± 2.6 (47 / 66) |
| Claude Sonnet 5.5 | 77.3 ± 4.5 (51 / 66) | 95.5 ± 0.0 (63 / 66) | 83.3 ± 5.2 (55 / 66) | 89.4 ± 6.9 (59 / 66) |
| Claude Opus 5.5 | 84.8 ± 5.2 (56 / 66) | 89.4 ± 2.6 (59 / 66) | 93.9 ± 2.6 (62 / 66) | 84.8 ± 9.5 (56 / 66) |
| Qwen (API) | 4.5 ± 0.0 (3 / 66) | 30.3 ± 2.6 (20 / 66) | 37.9 ± 5.2 (25 / 66) | 43.9 ± 6.9 (29 / 66) |

Claude Code (2.1.336) on Claude Opus 5.5, the same tasks and seeds: 86.4 ± 4.5 (57 / 66). It is a different system,
so the figures show it beside the four arms rather than as one of them; the kit does not run it.

Qwen (API) is the CS2680 course API's `standard` model; our analysis found it is very likely Qwen3.6-35B-A3B with
thinking off.

## Reproducing the figures

No Docker or API key is needed. From the repository root, with Python 3 and matplotlib (we used Python 3.13.13,
matplotlib 3.10.9 and NumPy 2.4.4):

```bash
python3 figures/blog_results.py                       # repair rate, controls, cost, Pareto plots
python3 figures/blog_mdd_vs_llm_by_family.py --loose  # MD Doctor minus Full LLM check, per failure family
python3 figures/blog_repair_table.py loose            # the repair-rate table
python3 figures/blog_mdd_vs_mdd2_table.py             # MD Doctor against MD Doctor 2
```

Each script writes next to itself, over the committed output. The tables come out byte for byte; the SVGs differ
only in their date stamp and generated element ids. `figures/README.md` maps each figure in the post to its script
and inputs.

## Installation

Everything runs in containers. You need Docker (Docker Desktop on macOS or Windows, Docker Engine on Linux), about
25 GB of free disk, and an API key for the models you want to run. Windows users run the kit from WSL2.

```bash
git clone git@github.com:gharari1/MD_Doctor.git
cd MD_Doctor
bash repro/mddr.sh build        # builds the image for this machine (linux/arm64 or linux/amd64), ~10-20 min
```

The image pins the base image by digest, the conda packages by an explicit lock per architecture
(`repro/env/conda-linux-*.lock`), the pip packages at our exact versions (`env/requirements.lock`), the LAMMPS
potentials by commit, and both `src/` trees (`repro/code/`). `bash repro/mddr.sh build` prints the versions it
installed.

## Running it

```bash
bash repro/mddr.sh check        # no API key: LAMMPS on your CPU, three suite tasks, the harness on a fake model ($0)
bash repro/mddr.sh toy          # the toy task under all four arms with your model (about $0.01 on Haiku)
bash repro/mddr.sh task t07 D1,D2
bash repro/mddr.sh pilot        # the 14 dev tasks, every arm, seed 0
bash repro/mddr.sh test         # the 28 test tasks, every arm, seeds 0-2: the main result
bash repro/mddr.sh compare repro/out/<batch folder> --check repro/out/<check folder>
```

Each paid level asks for the endpoint (the CS2680 course API, the native Anthropic API, or any OpenAI-compatible
URL, including your own vLLM or SGLang server for Qwen), the model id and the key. The key is typed at a hidden
prompt and reaches only a forwarder container; the runs never see it. Before starting, the script shows the
projected cost and asks for a dollar cap, which the forwarder enforces. `compare` reports whether your batch matches
ours in three layers: exact code and environment, LAMMPS on your CPU, and the agent outcomes per arm with a
bootstrap interval. The full guide, the isolation design, what differs from our Mac runs, and troubleshooting are
in [`repro/README.md`](repro/README.md).

## What our numbers rest on

### Hardware

| | Our runs of record | Kit runs |
|---|---|---|
| Machine | MacBook Pro (Mac16,8), Apple M4 Pro, 12 cores (8 performance, 4 efficiency), 24 GB memory | Any linux/arm64 or linux/amd64 Docker host; checked on the same Mac under Docker Desktop (engine 29.8.1) |
| Operating system | macOS 15.6.1, arm64 | Ubuntu 24.04 in the image |
| LAMMPS processes per run | 4 (`mpirun -np 4`) | 4 |
| Models | Served by the CS2680 course API (`https://api.cs2680.com/v1`); we do not know its hardware | The endpoint you choose |

Wall times include the model service's latency and depend on its load; token counts and outcomes do not depend on
the machine.

### Software

| | Version |
|---|---|
| LAMMPS | 22 Jul 2025 Update 6 (conda-forge, Open MPI 5.0.11); potentials at `stable_22Jul2025_update6`, sha256 `28b787b1…` |
| Python | 3.12.16 |
| Agent | ursa-ai 0.18.0, langchain-core 1.8.5, langchain-openai 1.8.5, langgraph 1.2.24, openai 3.60.0, tiktoken 0.14.0 (full list: `repro/reference/expected.json`, `versions_of_our_runs`; `env/requirements.lock`) |
| Harness settings | run budget 6 LAMMPS runs per task, 3 revision rounds, 600 s per LAMMPS run, 3600 s per task, summary step off (`harness/settings.py`) |
| Code of each arm | B1 and D1: src at `71c4cee06` (hook hash `2af3c1910953`); D2: src at `1f39d7254` (hook `5617f5f7f9b0`); B0: no hook. Per model the `config_hash` of our runs: Haiku `0955aad29c20`, Sonnet `4a019796fefe`, Opus `17611302d5cf`, Qwen (API) `37b38999c1ee`. A container run has its own `config_hash` (Linux build), so the kit compares outcomes, not hashes; the hook hashes must match |
| Models | `claude-haiku-5.5`, `claude-sonnet-5.5`, `claude-opus-5.5`, `standard` (Qwen (API)) at the course API, each with the sampling, token cap and retry settings in `harness/models/` |
| Claude Code comparison | Claude Code 2.1.336 on `claude-opus-5.5`, seeds 0-2 (`runs/test_ccopus55_cc336_2026-12-03`, `_s1_2026-12-07`, `_s2_2026-12-07`; `config_hash` `2d2b1e91b261` in all 84 runs), on the same Mac with `mpirun -np 4` |
| Figures | Python 3.13.13, matplotlib 3.10.9, NumPy 2.4.4 (`figures/README.md`) |

### Workload

| | |
|---|---|
| Suite | 42 tasks (`suite/tasks`, split in `suite/split.json`): 14 development tasks and 28 test tasks (22 broken, 6 correct controls) |
| Main result | Per model and arm: the 28 test tasks × seeds 0, 1, 2 = 84 runs (66 broken, 18 controls); four arms × four models = 1,344 runs, plus 84 Claude Code runs |
| Run folders | B0: `runs/test_<model>_b01_v14_2026-12-01` (seed 0; Qwen (API): `test_standard_v1_2026-11-29`) and `runs/test_<model>_b0s12_v14_2026-12-02` (seeds 1-2). B1: `runs/test_<model>_b0b2_s{0,1,2}_2026-12-04`. D1: `runs/test_<model>_b0d1vG1_2026-12-04` (Qwen (API): one folder per seed). D2: `runs/test_<model>_b0d2o1_s{0,1,2}_2026-12-05`. Only the files the figure scripts read are in this repository; `comparison.csv` carries the per-arm numbers of all of them |
| Scoring | `suite/score.py` on every run, against `suite/private` (checked against `repro/reference/private_manifest.sha256`) |
| Costs | Tokens from the model replies; dollars at the course API's prices (Haiku $0.10 / $0.50, Sonnet $2 / $10, Opus $4 / $20, Qwen (API) $0.08 / $0.28 per million prompt / completion tokens) |

## Repository map

| Path | What it is |
|---|---|
| `repro/` | The kit: entry script, Dockerfile, container code, forwarder, Linux locks, harness patch, reference numbers, tests |
| `harness/` | The agent harness the runs use (patched for Linux inside the image; the file here is unchanged) |
| `suite/` | The tasks, the scorer and the private references the scorer reads (never mounted into the agent's container) |
| `tools/` | The wrappers of the rewrite-first arms (B1, D1, D2) |
| `env/` | The pip lock, the conda environment file and the LAMMPS smoke inputs |
| `figures/` | The blog post's result figures and tables: scripts, outputs, and an index (`figures/README.md`) |
| `analysis/out/comparison_2026-12-03/` | The per-model, per-arm table the plots read, and its column definitions |
| `runs/` | The run files the figure scripts read: `summary.json`, `combined.json`, and per-run `score.json` and `cc_metrics.json` |

## License

MIT (`LICENSE`).
