"""Blog table: repair rate per arm and model, seed mean ± sample standard deviation, in percent.

Requested by the user on 2026-12-08: "the loose repair rate table with just mean pm std. without
MD Doctor fast". Same sources and definitions as blog_results.py (see its docstring): each cell is
the mean of the three per-seed rates (22 broken runs per seed, 66 per arm and model) and the sample
standard deviation (n - 1) over the seeds. Claude Code ran on Opus 5.5 only; it is a different
system and is not to be differenced against the other arms.

Usage:  python3 blog_repair_table.py [loose]   (the repair rate; `loose` is accepted for the old command line)
Writes blog_results_repair_<kind>_table.md next to this file and prints it.
"""
import csv
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CSV = HERE / "data" / "results.csv"
CC_DIRS = [ROOT / "runs" / d for d in ("test_ccopus55_cc336_2026-12-03",
                                      "test_ccopus55_cc336_s1_2026-12-07",
                                      "test_ccopus55_cc336_s2_2026-12-07")]
MODELS = [("standard", "Qwen"), ("Haiku 5.5", "Haiku 5.5"), ("Sonnet 5.5", "Sonnet 5.5"), ("Opus 5.5", "Opus 5.5")]
ARMS = [("B0 three seeds", "Baseline"), ("RVLC (B0 rewrite + B2)", "Full LLM check"),
        ("RVG1 (B0 rewrite + D1 vG1)", "MD Doctor")]
KIND = sys.argv[1] if len(sys.argv) > 1 else "loose"
assert KIND == "loose", "results.csv has the repair rate (loose) only"

rows = {}
with open(CSV, newline="") as fh:
    for r in csv.DictReader(fh):
        rows[(r["model"], r["arm"])] = r


def arm_cell(m, a):
    r = rows[(m, a)]
    assert r["seeds"] == "0,1,2" and int(r["broken_design"]) == 66, (m, a)
    # the CSV's per-seed shares are rounded to 3 decimals: recover the exact counts out of 22
    counts = [round(22 * float(r[f"{KIND}_share_s{s}"])) for s in range(3)]
    assert sum(counts) == int(r[f"{KIND}_repaired"]), (m, a, counts)
    return [c / 22 for c in counts]


def cc_cell():
    rate = []
    for seed, d in enumerate(CC_DIRS):
        sc = [json.load(open(r / "score.json")) for r in sorted(d.glob(f"t*__CC__s{seed}"))]
        br = [bool(s["repaired_strict" if KIND == "strict" else "repaired"]) for s in sc if s["kind"] != "unbroken"]
        assert len(sc) == 28 and len(br) == 22, (d, len(sc), len(br))
        rate.append(sum(br) / 22)
    return rate


fmt = lambda xs: f"{100 * statistics.mean(xs):.1f} ± {100 * statistics.stdev(xs):.1f}"
lines = ["| Arm | " + " | ".join(lab for _, lab in MODELS) + " |",
         "|---|" + "---:|" * len(MODELS)]
for a, alab in ARMS:
    lines.append(f"| {alab} | " + " | ".join(fmt(arm_cell(m, a)) for m, _ in MODELS) + " |")
lines.append("| Claude Code | " + " | ".join(fmt(cc_cell()) if lab == "Opus 5.5" else "–" for _, lab in MODELS) + " |")
text = "\n".join(lines) + "\n"
(HERE / f"blog_results_repair_{KIND}_table.md").write_text(text)
print(text, end="")
