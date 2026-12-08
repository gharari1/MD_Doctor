# Figures

The result figures and tables of the blog post: the scripts that draw them, their outputs, and the measurements
they read. Each script is in this folder, finds the repository root from its own location, reads only files in this
repository (nothing is downloaded), and writes its output next to itself, over the committed file.

```bash
python3 figures/blog_results.py                       # repair rate, controls, cost, Pareto plots
python3 figures/blog_mdd_vs_llm_by_family.py          # MD Doctor minus Full LLM check, per failure family
python3 figures/blog_repair_table.py                  # the repair-rate table
python3 figures/blog_mdd_vs_mdd2_table.py             # MD Doctor against MD Doctor 2
```

## Figures and tables

| In the post | Script | Output | Reads |
|---|---|---|---|
| `results-repair-loose.svg`: repair rate by model and arm | `blog_results.py` | `blog_results_repair_loose.svg` / `.pdf` | `data/results.csv`; the Claude Code runs' `score.json` |
| `results-controls.svg`: controls declared broken and outside tolerance | `blog_results.py` | `blog_results_controls.svg` / `.pdf` | `data/results.csv`; Claude Code `score.json` |
| `results-cost.svg`: tokens, USD and wall time per run | `blog_results.py` | `blog_results_cost.svg` / `.pdf` | `data/results.csv`; Claude Code `cc_metrics.json` |
| `results-pareto.svg`: repair rate against tokens, USD and wall time | `blog_results.py` | `blog_results_pareto.svg` / `.pdf` | `data/results.csv`; Claude Code `score.json` and `cc_metrics.json` |
| `mdd-vs-llm-by-family-loose.svg`: MD Doctor minus Full LLM check, per failure family | `blog_mdd_vs_llm_by_family.py` | `blog_mdd_vs_llm_by_family_loose.svg` / `.pdf`, and `_loose_table.md` with the counts behind each marker | `combined.json` and `summary.json` of the B1 and D1 batches; seed-0 `score.json` for each task's family; checked against `data/results.csv` |
| Repair-rate table (seed mean ± std) | `blog_repair_table.py` | `blog_results_repair_loose_table.md` | `data/results.csv`; Claude Code `score.json` |
| MD Doctor against MD Doctor 2 | `blog_mdd_vs_mdd2_table.py` | `blog_mdd_vs_mdd2_table.md` | `data/results.csv`; `combined.json` and `summary.json` of the D1 and D2 batches |

The plots use the reproduction kit's arm names: Baseline = B0; Full LLM check = B1 (RVLC); MD Doctor = D1 (RVG1);
MD Doctor 2 = D2 (RVD2). A broken run is repaired when the value the agent reports is within the task's tolerance
of the reference. Every run in the plots is one of the 28 test tasks on seeds 0-2 (22 broken, 6 controls): 66
broken runs and 18 control runs per model and arm. Each script's docstring gives the definitions it uses: repair
rate, which runs count, and how dollars are priced. The top-level README gives the hardware, software and workload
of these runs.

The SVGs in the post were re-saved in a vector editor, which turned their text into outlines. Rendered, they match
the scripts' outputs.

## Measurements behind the plots

| File | What it holds |
|---|---|
| `data/results.csv` | One row per model and arm of the post (16 rows): the repair rate (`loose_repaired` out of `broken_design`; `loose_share_s0..s2` per seed, `loose_share_seed_std`), tokens, dollars and wall seconds per run (seed mean and std), controls declared broken and outside tolerance, and the run folders and hashes each row comes from. Its columns are defined in `data/results_columns.csv`. The rows are taken unchanged from our analysis's full comparison table of 2026-12-03, which also holds earlier versions of the arms; its generator and the full run records stay in the project's course repository |
| `runs/<batch>/summary.json` | Per-run records of a batch: task, seed, outcome, tokens, `usd_listed`, wall time |
| `runs/combined_test_*/combined.json` | Which run folders make up a three-seed batch, and the per-task counts across them |
| `runs/<batch>/<task>__<arm>__s<seed>/score.json` | The scorer's verdict for one run (value, tolerance, `within_tolerance` = repaired, failure family) |
| `runs/test_ccopus55_cc336_*/<run>/cc_metrics.json` | Tokens, dollars and wall time of one Claude Code run |

`runs/` holds only the 556 run files these scripts open, not the full run records.

## Software

| What | Version |
|---|---|
| Python | 3.13.13 (a base Miniconda install, not the project's environment) |
| matplotlib, NumPy | 3.10.9, 2.4.4 |
| Fonts | CMU Serif (Computer Modern), loaded from `~/Library/Fonts/cmun*.otf` when present; without it, matplotlib falls back to its default serif |

With these versions and fonts, the scripts reproduce the committed SVGs; the only differences are the SVG timestamp
and matplotlib's random clip-path ids. The tables come out byte for byte. Another matplotlib version or a missing
font changes how the figures look, not the numbers.
