"""Blog figure: MD Doctor minus the full LLM check, repair rate, per failure mode.

Prepared for the blog write-up on the user's ruling of 2026-12-04 ("poster is done, but
prepare those figures for the writeup"): an exception to the project's never-difference /
never-pool rule for this figure set and the per-model set (blog_mdd_vs_llm_diff.py) only.

Arms, both starting from B0's rewrite of the script, seeds 0-2 on the same 28 test tasks
(22 with a planted fault, 6 controls; the rates are over all 66 broken runs per arm and
model that the design calls for, a run not counted being a failure: the user's ruling of
2026-12-05):
  MD Doctor      = RVG1 (B0's rewrite, then D1 vG1), category-guided;
  Full LLM check = RVLC (B0's rewrite, then B2's generic re-check).
Both IN-SAMPLE (designed after the test results), unreviewed, description only. RVG1's
designer saw one line of the suite's private rule text by oversight (disclosed in
tests/reports/guided_vG1.md); the line is not quoted here.

For each failure mode and model: the difference in percentage points of each arm's own
broken runs (tasks x 3 seeds). Markers: each model's difference. Bar: the unweighted mean of the four
models' differences (each model has equal weight; not a pooled estimate). Descriptive, not
a test. The right-hand columns of the mean and of the runs per model and arm, and the hatching
of the small families (3 or 6 runs per model and arm), were removed at the user's request
(2026-12-08); the means and run counts stay in the table.
The fractions behind every marker are written to blog_mdd_vs_llm_by_family_<kind>_table.md.

Repairs are read from the run folders, counted broken runs of seeds 0-2: for RVLC (all
models) and standard's RVG1, runs/combined_test_<tag>_<variant>_s012_2026-12-04/
combined.json per_task; for the Claude models' RVG1, runs/test_<tag>_b0d1vG1_2026-12-04/
summary.json (seeds 0-2 in one batch). Each task's family comes from its seed-0
score.json. The counts are checked against the three-seed rows of
analysis/out/comparison_2026-12-03/comparison.csv (analyst commit 731c81830): strict and
loose totals, broken_design, strict per family.

Default: strict repair (the scorer's primary verdict); --loose for loose repair.
Usage:  python3 blog_mdd_vs_llm_by_family.py [--loose] [preview.png]
Writes blog_mdd_vs_llm_by_family_<kind>.svg/.pdf and _<kind>_table.md next to this file.
"""
import collections
import csv
import json
import statistics
from decimal import Decimal, ROUND_HALF_UP
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker
from matplotlib import font_manager
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CSV = ROOT / "analysis" / "out" / "comparison_2026-12-03" / "comparison.csv"

LOOSE = "--loose" in sys.argv
ARGV = [a for a in sys.argv[1:] if a != "--loose"]
KIND = "loose" if LOOSE else "strict"
OUT = f"blog_mdd_vs_llm_by_family_{KIND}"

MODELS = [  # (csv model, label, tag, marker)
    ("standard", "Qwen", "standard", "o"),
    ("Haiku 5.5", "Haiku 5.5", "haiku55", "s"),
    ("Sonnet 5.5", "Sonnet 5.5", "sonnet55", "^"),
    ("Opus 5.5", "Opus 5.5", "opus55", "D"),
]
FAMILIES = [  # (family, label)
    ("units_parameters", "Units"),
    ("force_field", "Force field"),
    ("integration_stability", "Integration"),
    ("ensemble_thermostat", "Thermostat / ensemble"),
    ("initialization", "Initialization"),
    ("equilibration", "Equilibration"),
    ("sampling_uncertainty", "Sampling"),
    ("analysis_extraction", "Analysis"),
]
GREEN, BLUE = "#2F5A46", "#3F7FC3"


def source(tag, arm):
    """(folder, kind): the three-seed results of record for one model and arm."""
    if arm == "RVG1" and tag != "standard":
        return ROOT / "runs" / f"test_{tag}_b0d1vG1_2026-12-04", "summary"
    v = "b0d1vG1" if arm == "RVG1" else "b0b2"
    return ROOT / "runs" / f"combined_test_{tag}_{v}_s012_2026-12-04", "combined"


def task_info(tag, arm):
    """{task: (kind, family)} from a seed-0 folder (each task's kind and family are fixed)."""
    s0 = (ROOT / "runs" / f"test_{tag}_b0d1vG1_s0_2026-12-04" if arm == "RVG1" and tag == "standard"
          else ROOT / "runs" / f"test_{tag}_b0d1vG1_2026-12-04" if arm == "RVG1"
          else ROOT / "runs" / f"test_{tag}_b0b2_s0_2026-12-04")
    out = {}
    for r in json.load(open(s0 / "summary.json"))["runs"]:
        if r["seed"] == 0:
            fam = json.load(open(s0 / r["run"] / "score.json"))["family"]
            out[r["run"].split("__")[0]] = (r["kind"], fam)
    return out


CSV_ARM = {"RVG1": "RVG1 (B0 rewrite + D1 vG1)", "RVLC": "RVLC (B0 rewrite + B2)"}
rows = {}
with open(CSV, newline="") as fh:
    for r in csv.DictReader(fh):
        rows[(r["model"], r["arm"])] = r


def counts(model, tag, arm):
    """{family: [strict, loose, n]} over all broken runs of seeds 0-2 (n = tasks x 3), checked against the CSV."""
    b, how = source(tag, arm)
    info = task_info(tag, arm)
    fam = collections.defaultdict(lambda: [0, 0, 0])
    if how == "summary":
        for r in json.load(open(b / "summary.json"))["runs"]:
            if not r["pooled"] or r["kind"] != "broken":
                continue
            f = json.load(open(b / r["run"] / "score.json"))["family"]
            fam[f][0] += bool(r["repaired_strict"])
            fam[f][1] += bool(r["repaired"])
            fam[f][2] += 1
    else:
        c = json.load(open(b / "combined.json"))
        assert c["combined"] and c["pins_match"] and c["tree_ok"], b
        for t, v in c["per_task"].items():
            kind, f = info[t]
            if kind != "broken":
                continue
            fam[f][0] += v["strict"]
            fam[f][1] += v["loose"]
            fam[f][2] += v["n"]
    # The design's denominator (the user's ruling of 2026-12-05): every broken task of the
    # family x 3 seeds; a run that was not counted, or was lost, counts as a failure.
    for f, n_tasks in collections.Counter(f for k, f in info.values() if k == "broken").items():
        assert fam[f][2] <= 3 * n_tasks, (model, arm, f)
        fam[f][2] = 3 * n_tasks
    R = rows[(model, CSV_ARM[arm])]
    assert R["seeds"] == "0,1,2", (model, arm)
    assert (sum(v[0] for v in fam.values()), sum(v[1] for v in fam.values()),
            sum(v[2] for v in fam.values())) == (
        int(R["strict_repaired"]), int(R["loose_repaired"]), int(R["broken_design"])), (model, arm)
    for f, v in fam.items():
        assert f"{v[0]}/{v[2]}" == R["strict_" + f], (model, arm, f, v, R["strict_" + f])
    return fam


I = 1 if LOOSE else 0
diff = {}  # (model label, family) -> (points, kd, nd, kl, nl)
for m, lab, tag, _ in MODELS:
    d, l = counts(m, tag, "RVG1"), counts(m, tag, "RVLC")
    for f, _ in FAMILIES:
        kd, nd = d[f][I], d[f][2]
        kl, nl = l[f][I], l[f][2]
        diff[(lab, f)] = (100.0 * (kd / nd - kl / nl), kd, nd, kl, nl)
mean = {f: statistics.mean(diff[(lab, f)][0] for _, lab, _, _ in MODELS) for f, _ in FAMILIES}
runs = {}  # family -> (usual runs per model and arm, [exceptions])
for f, _ in FAMILIES:
    ns = collections.Counter()
    for _, lab, _, _ in MODELS:
        _, _, nd, _, nl = diff[(lab, f)]
        ns[nd] += 1
        ns[nl] += 1
    usual = ns.most_common(1)[0][0]
    exc = [(lab, arm, n) for _, lab, _, _ in MODELS
           for arm, n in (("MD Doctor", diff[(lab, f)][2]), ("full LLM check", diff[(lab, f)][4]))
           if n != usual]
    runs[f] = (usual, exc)


def signed(v, nd=0):
    """Signed value with nd decimals, halves away from zero (12.5 -> 13 at nd=0), U+2212 minus."""
    q = Decimal(str(float(v))).quantize(Decimal(1).scaleb(-nd), rounding=ROUND_HALF_UP)
    return "0" if q == 0 else ("+" if q > 0 else "\u2212") + f"{abs(q):.{nd}f}"


# ------------------------------------------------------------------ style
_cmu = sorted((Path.home() / "Library" / "Fonts").glob("cmun*.otf"))
for _f in _cmu:
    font_manager.fontManager.addfont(str(_f))
plt.rcParams.update({
    "font.family": "CMU Serif" if _cmu else "serif",
    "mathtext.fontset": "cm",
    "font.size": 12,
    "axes.linewidth": 0.8,
    "svg.fonttype": "none",
    "pdf.fonttype": 42,
    "hatch.color": "white",
    "hatch.linewidth": 1.2,
})

order = sorted(FAMILIES, key=lambda t: mean[t[0]], reverse=True)
ys = list(range(len(order)))[::-1]  # most in MD Doctor's favour on top
fig, ax = plt.subplots(figsize=(10.0, 5.0))
offsets = (-0.27, -0.09, 0.09, 0.27)
for y, (f, _) in zip(ys, order):
    v = mean[f]
    ax.barh(y, v, height=0.66, color=GREEN if v >= 0 else BLUE, linewidth=0, alpha=0.9)
    for (_, lab, _, mk), dy in zip(MODELS, offsets):
        ax.scatter(diff[(lab, f)][0], y - dy, marker=mk, s=30, color="#1A1A1A", zorder=3,
                   edgecolor="white", linewidth=0.6)
ax.axvline(0, color="#222222", linewidth=0.9)
ax.set_xlim(-85, 85)
ax.set_xticks([-75, -50, -25, 0, 25, 50, 75])
ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: signed(v)))
ax.xaxis.grid(color="#E3E3E3", linewidth=0.6)
ax.set_axisbelow(True)
ax.tick_params(axis="y", length=0)
for side in ("top", "right", "left"):
    ax.spines[side].set_visible(False)
ax.set_yticks(ys)
ax.set_yticklabels([lab for _, lab in order])
ax.text(0.0, 1.02, "← full LLM check higher", transform=ax.transAxes,
        ha="left", va="bottom", fontsize=10.5, color=BLUE)
ax.text(1.0, 1.02, "MD Doctor higher →", transform=ax.transAxes,
        ha="right", va="bottom", fontsize=10.5, color=GREEN)
ax.set_xlabel(f"MD Doctor minus full LLM check, {'' if LOOSE else 'strict '}repair rate (percentage points)")  # loose: plain "repair rate" (user, 2026-12-08)
handles = [Line2D([], [], ls="", marker=mk, markersize=6, color="#1A1A1A", label=lab)
           for _, lab, _, mk in MODELS]
handles += [Patch(facecolor="#777777", label="mean")]
ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.17), ncol=6,
          frameon=False, fontsize=10.5, handletextpad=0.3, columnspacing=1.1)
fig.tight_layout()

for ext in ("svg", "pdf"):
    fig.savefig(HERE / f"{OUT}.{ext}", bbox_inches="tight")
if ARGV:
    fig.savefig(ARGV[0], dpi=150, bbox_inches="tight")

# ------------------------------------------------------------------ table of fractions
lines = [f"{KIND.capitalize()} repair, MD Doctor (RVG1) vs full LLM check (RVLC), seeds 0-2: "
         "repaired / broken runs (a run not counted is a failure), and the difference in percentage points. "
         "Mean = unweighted mean of the four models' differences (not a pooled estimate).", "",
         "| Failure mode | " + " | ".join(lab for _, lab, _, _ in MODELS) + " | Mean |",
         "|---|" + "---|" * (len(MODELS) + 1)]
for f, flab in order:
    cells = []
    for _, lab, _, _ in MODELS:
        d, kd, nd, kl, nl = diff[(lab, f)]
        cells.append(f"{kd}/{nd} vs {kl}/{nl} ({signed(d)})")
    lines.append(f"| {flab} | " + " | ".join(cells) + f" | {signed(mean[f], 1)} |")
notes = sorted({f"{lab}'s {arm} has {n} counted runs in {dict(FAMILIES)[f]}, not {runs[f][0]}"
                for f, _ in FAMILIES for lab, arm, n in runs[f][1]})
if notes:
    lines += ["", "\\* " + "; ".join(notes) + " (the others were not counted)."]
(HERE / f"{OUT}_table.md").write_text("\n".join(lines) + "\n")
print("\n".join(lines))
