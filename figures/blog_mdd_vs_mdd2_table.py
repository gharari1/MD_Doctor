"""Blog table: MD Doctor (RVG1) against MD Doctor 2 (RVD2, formerly "MD Doctor fast"), per model.

Requested by the user on 2026-12-08 ("generate the quantitive comparison of MD Doctor vs 2").
MD Doctor 2 = MD Doctor plus (1) the checks that read only the statement and the script, run on the
baseline's rewrite before the first LAMMPS run, and (2) the statement-reading model call made while the
baseline writes the script (overlap 1; the early-diagnostic overlap was off). Both arms start from B0's
rewrite, seeds 0-2 on the same 28 test tasks (22 broken, 6 controls). Both are IN-SAMPLE, unreviewed,
run as separate batches: a description, not a test.

Each cell is the seed mean ± the sample standard deviation over the three seeds.
  repair rate (loose) and strict repair: per-seed repaired / 22 (comparison.csv <kind>_share_s0..s2,
    rebuilt as exact counts and checked against the totals);
  tokens and wall seconds per run: comparison.csv *_seed_mean / *_seed_std;
  USD per run: from each batch's summary.json (usd_listed of every attempt / counted runs, per seed),
    because comparison.csv rounds dollars to four decimals;
  controls: correct scripts declared broken, total of 18.
The "change" row: repair in percentage points; costs as MD Doctor 2 / MD Doctor.

Source: analysis/out/comparison_2026-12-03/comparison.csv and the batches under runs/ named below.
Usage:  python3 blog_mdd_vs_mdd2_table.py   (writes blog_mdd_vs_mdd2_table.md next to this file)
"""
import csv
import json
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CSV = ROOT / "analysis" / "out" / "comparison_2026-12-03" / "comparison.csv"
MODELS = [("standard", "Qwen", "standard"), ("Haiku 5.5", "Haiku 5.5", "haiku55"),
          ("Sonnet 5.5", "Sonnet 5.5", "sonnet55"), ("Opus 5.5", "Opus 5.5", "opus55")]
ARMS = [("RVG1 (B0 rewrite + D1 vG1)", "MD Doctor"), ("RVD2 (D2 on RVG1)", "MD Doctor 2")]

rows = {}
with open(CSV, newline="") as fh:
    for r in csv.DictReader(fh):
        rows[(r["model"], r["arm"])] = r


def batch_runs(tag, arm):
    """Every run record (all attempts) of the arm's three-seed batch of record."""
    if arm.startswith("RVG1"):
        b = (f"combined_test_{tag}_b0d1vG1_s012_2026-12-04" if tag == "standard"
             else f"test_{tag}_b0d1vG1_2026-12-04")
    else:
        b = f"combined_test_{tag}_b0d2o1_s012_2026-12-05"
    bd = ROOT / "runs" / b
    if b.startswith("combined_"):
        out = []
        for f in json.load(open(bd / "combined.json"))["folders"]:
            out += json.load(open(ROOT / f / "summary.json"))["runs"]
        return out
    return json.load(open(bd / "summary.json"))["runs"]


def usd_per_seed(tag, arm):
    rr = batch_runs(tag, arm)
    out = []
    for s in range(3):
        usd = sum(r.get("usd_listed") or 0 for r in rr if r["seed"] == s)
        n = sum(1 for r in rr if r["seed"] == s and r.get("pooled"))
        assert 26 <= n <= 28, (tag, arm, s, n)   # a run that could not be counted is left out of the cost mean
        out.append(usd / n)
    return out


def repair_per_seed(r, kind):
    counts = [round(22 * float(r[f"{kind}_share_s{s}"])) for s in range(3)]
    assert sum(counts) == int(r[f"{kind}_repaired"]), (r["model"], r["arm"], kind)
    return [100 * c / 22 for c in counts]


ms = lambda xs, nd: f"{statistics.mean(xs):.{nd}f} ± {statistics.stdev(xs):.{nd}f}"
lines = ["| Model | Arm | Repair rate (%) | Strict repair (%) | Tokens per run | USD per run | Wall time per run (s) "
         "| Controls declared broken |",
         "|---|---|---:|---:|---:|---:|---:|---:|"]
for m, mlab, tag in MODELS:
    vals = {}
    for a, alab in ARMS:
        r = rows[(m, a)]
        assert r["seeds"] == "0,1,2" and r["broken_design"] == "66" and r["controls_n"] == "18", (m, a)
        usd = usd_per_seed(tag, a)
        assert abs(statistics.mean(usd) - float(r["usd_per_run"])) < 6e-5, (m, a, usd, r["usd_per_run"])
        v = dict(loose=repair_per_seed(r, "loose"), strict=repair_per_seed(r, "strict"), usd=usd,
                 tok=(float(r["tokens_per_run_seed_mean"]), float(r["tokens_per_run_seed_std"])),
                 wall=(float(r["wall_s_per_run_seed_mean"]), float(r["wall_s_per_run_seed_std"])),
                 ctrl=int(r["controls_declared_broken"]))
        vals[alab] = v
        usd_nd = 4 if statistics.mean(usd) < 0.01 else 3
        lines.append(f"| {mlab} | {alab} | {ms(v['loose'], 1)} | {ms(v['strict'], 1)} | "
                     f"{v['tok'][0]:,.0f} ± {v['tok'][1]:,.0f} | {ms(usd, usd_nd)} | "
                     f"{v['wall'][0]:.1f} ± {v['wall'][1]:.1f} | {v['ctrl']}/18 |")
    a, b = vals["MD Doctor"], vals["MD Doctor 2"]
    pp = lambda k: f"{statistics.mean(b[k]) - statistics.mean(a[k]):+.1f} pp".replace("-", "−")
    lines.append(f"| {mlab} | change | {pp('loose')} | {pp('strict')} | ×{b['tok'][0] / a['tok'][0]:.2f} | "
                 f"×{statistics.mean(b['usd']) / statistics.mean(a['usd']):.2f} | ×{b['wall'][0] / a['wall'][0]:.2f} | "
                 f"{b['ctrl'] - a['ctrl']:+d} |".replace("+0 |", "0 |").replace("|-", "|−"))
text = "\n".join(lines) + "\n"
(HERE / "blog_mdd_vs_mdd2_table.md").write_text(text)
print(text, end="")
