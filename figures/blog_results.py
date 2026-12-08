"""Blog figures: repair-rate bars, cost bars and efficiency Pareto plots.

Requested by the user on 2026-12-07 for the write-up ("the same as the poster, but with bar
plots just for repair rate (and mean with std). Also include fast").

Arms (names as in the reproduction kit, repro/), each seeds 0-2 on the same 28 test tasks
(22 with a planted fault, 6 controls):
  Baseline        = B0 three seeds (LammpsAgent alone; seeds 1-2 run after the results were read);
  Full LLM check  = RVLC (B0's rewrite, then B2's generic re-check);
  MD Doctor       = RVG1 (B0's rewrite, then D1 vG1), category-guided;
  MD Doctor fast  = RVD2 (D2 on RVG1: vG1's script-only checks before the first LAMMPS run,
                    the statement request overlapped with the run, then vG1 after each run).
Full LLM check, MD Doctor and MD Doctor fast are IN-SAMPLE (designed after the test results
were known), unreviewed, description only. vG1's designer saw one line of the suite's private
rule text by oversight (disclosed in tests/reports/guided_vG1.md).
Claude Code = arm CC on claude-opus-5.5, Claude Code 2.1.336, three seeds (seed 0 as on the
poster; seeds 1-2 run 2026-12-07), a different system from the URSA arms, model chosen after all
results were read; never pooled with or differenced against the other arms.

Repair rate = repaired / broken runs the design calls for (66 per arm and model; a run that
could not be counted is a failure: the user's ruling of 2026-12-05). With 22 broken runs per
seed this equals the mean of the three per-seed rates, so each bar is the seed mean and its
error bar the sample standard deviation (n - 1) over the three seeds (comparison.csv
<kind>_share_s0..s2 and <kind>_share_seed_std). Nothing is pooled across models.

Outputs, next to this file:
  blog_results_repair_loose.svg/.pdf           repair rate only;
  blog_results_pareto.svg/.pdf                 efficiency as Pareto plots: (loose) repair rate against tokens,
                                               USD and wall seconds per run, one column per model, the
                                               model's Pareto front dashed (user's request of 2026-12-07);
                                               error bars are the seed standard deviations on both axes;
  blog_results_cost.svg/.pdf                   tokens, USD and wall seconds per run as bars, one column
                                               each, linear axes (user's request of 2026-12-08);
  blog_results_controls.svg/.pdf               the 18 control runs per arm and model (6 correct scripts x 3
                                               seeds): share declared broken, share whose value left
                                               tolerance; seed mean and std, labels k/18 (2026-12-08).
MD Doctor fast (RVD2) was dropped from the bar figures on 2026-12-08 at the user's request; it is on the
Pareto plot as "MD Doctor 2" (the user's name for it, same day).
Cost caveats for the caption: tokens = input + output of every model call, every attempt, per
counted run (controls included), prompt tokens priced uncached; Claude Code's tokens count all
four kinds (most are cache reads) and it is priced at cache rates; Qwen dollars are the course
API's own tier; wall time includes hosted-service latency.

Source: analysis/out/comparison_2026-12-03/comparison.csv (three-seed rows) and
runs/test_ccopus55_cc336_{2026-12-03,s1_2026-12-07,s2_2026-12-07}/t*__CC__s<k>/{score,cc_metrics}.json.

Usage:  python3 blog_results.py [preview_dir]
"""
import csv
import json
import statistics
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
CC_DIRS = [ROOT / "runs" / d for d in ("test_ccopus55_cc336_2026-12-03",
                                      "test_ccopus55_cc336_s1_2026-12-07",
                                      "test_ccopus55_cc336_s2_2026-12-07")]

MODELS = [("standard", "Qwen"), ("Haiku 5.5", "Haiku 5.5"),
          ("Sonnet 5.5", "Sonnet 5.5"), ("Opus 5.5", "Opus 5.5")]
ARMS = [  # (csv arm, label, colour)
    ("B0 three seeds", "Baseline", "#A3A9B0"),
    ("RVLC (B0 rewrite + B2)", "Full LLM check", "#3F7FC3"),
    ("RVG1 (B0 rewrite + D1 vG1)", "MD Doctor", "#2F5A46"),
]
CC = ("Claude Code", "#C46A3F")
# MD Doctor 2 = arm RVD2 (MD Doctor fast, renamed by the user on 2026-12-08): on the Pareto plot only.
PARETO_ARMS = ARMS + [("RVD2 (D2 on RVG1)", "MD Doctor 2", "#7FB08F")]

rows = {}
with open(CSV, newline="") as fh:
    for r in csv.DictReader(fh):
        rows[(r["model"], r["arm"])] = r


def num(x):
    return float(x) if x not in ("", None) else None


def arm_point(m, a, kind):
    r = rows[(m, a)]
    assert r["seeds"] == "0,1,2", (m, a)
    k, n = int(r[f"{kind}_repaired"]), int(r["broken_design"])
    assert n == 66, (m, a)
    per_seed = [float(r[f"{kind}_share_s{s}"]) for s in range(3)]
    # the bar is the seed mean; with 22 design runs per seed it equals k / 66
    assert abs(statistics.mean(per_seed) - k / n) < 2e-3, (m, a, kind)
    assert abs(statistics.stdev(per_seed) - float(r[f"{kind}_share_seed_std"])) < 2e-3, (m, a, kind)
    return dict(y=100 * k / n, ye=100 * statistics.stdev(per_seed), k=k, n=n,
                tokens=num(r["tokens_per_run"]), usd=num(r["usd_per_run"]),
                wall=num(r["wall_s_per_run_mean"]))


def cc_point(kind):
    rate, tok, usd, wall = [], [], [], []
    for seed, d in enumerate(CC_DIRS):
        runs = sorted(d.glob(f"t*__CC__s{seed}"))
        met = [json.load(open(r / "cc_metrics.json")) for r in runs]
        sc = [json.load(open(r / "score.json")) for r in runs]
        br = [bool(s["repaired_strict" if kind == "strict" else "repaired"]) for s in sc
              if s["kind"] != "unbroken"]
        assert len(met) == 28 and len(br) == 22, (d, len(met), len(br))
        rate.append(sum(br) / 22)
        tok.append(sum(x["total_tokens"] for x in met) / 28)
        usd.append(sum(x["usd"] for x in met) / 28)
        wall.append(sum(x["wall_seconds"] for x in met) / 28)
    k = round(22 * sum(rate))
    return dict(y=100 * statistics.mean(rate), ye=100 * statistics.stdev(rate), k=k, n=66,
                tokens=statistics.mean(tok), usd=statistics.mean(usd), wall=statistics.mean(wall),
                tokens_e=statistics.stdev(tok), usd_e=statistics.stdev(usd), wall_e=statistics.stdev(wall))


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
})
ERR = dict(ecolor="#222222", elinewidth=1.0, capsize=3, capthick=1.0)
W = 0.8 / len(ARMS)


def bars(ax, pts, key, fmt, err=False, rot=0, fs=9.5, log=False, label_ok=None, arms=None):
    """One group per model; Claude Code as an extra bar beside Opus. err: False, True (the repair
    rate's seed std, "ye") or the key of another seed std. label_ok(v, ye): whether this axis prints
    the bar's value (one half of a broken axis prints only the bars that end in it). arms: the arm
    labels to draw (default every arm in ARMS); a point's "label", if set, replaces fmt(v)."""
    centres = []
    for i, (_, mlab) in enumerate(MODELS):
        base = arms or [a for _, a, _ in ARMS]
        group = base + ([CC[0]] if (mlab, CC[0]) in pts else [])
        c = i + (W / 2 if len(group) > len(base) else 0.0)
        centres.append(c)
        for j, alab in enumerate(group):
            q = pts[(mlab, alab)]
            x, v = c + (j - (len(group) - 1) / 2) * W, q[key]
            ye = (q["ye"] if err is True else q[err]) if err else 0.0
            ax.bar(x, v, width=W * 0.9, color=q["colour"], linewidth=0,
                   yerr=ye or None, error_kw=ERR)
            top = v * 1.12 if log else v + ye + 0.012 * ax.get_ylim()[1]
            if label_ok is None or label_ok(v, ye):
                ax.text(x, top, q.get("label") or fmt(v), ha="center", va="bottom", fontsize=fs, rotation=rot, color="#333333")
    ax.set_xticks(centres)
    ax.set_xticklabels([lab for _, lab in MODELS])
    ax.tick_params(axis="x", length=0)
    ax.set_xlim(-0.55, centres[-1] + 0.62)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.yaxis.grid(color="#E3E3E3", linewidth=0.6)
    ax.set_axisbelow(True)


def legend(fig, y):
    h = [Patch(facecolor=c, edgecolor=c, label=l) for _, l, c in ARMS]
    h.append(Patch(facecolor=CC[1], edgecolor=CC[1], label=CC[0]))
    fig.legend(handles=h, loc="lower center", bbox_to_anchor=(0.5, y), ncol=len(h), frameon=False,
               handlelength=1.3, handletextpad=0.4, columnspacing=1.3, fontsize=11)


def points(kind, arms=ARMS):
    pts = {}
    for m, mlab in MODELS:
        for a, alab, col in arms:
            pts[(mlab, alab)] = dict(arm_point(m, a, kind), colour=col)
    pts[("Opus 5.5", CC[0])] = dict(cc_point(kind), colour=CC[1])
    return pts


out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else None

# ---- repair rate (the loose verdict: the reported value within tolerance)
for kind, ylab in (("loose", "Repair rate"),):
    pts = points(kind)
    fig, ax = plt.subplots(figsize=(10.0, 4.2))
    ax.set_ylim(0, 100)
    bars(ax, pts, "y", lambda v: f"{v:.0f}", err=True)
    ax.set_ylabel(ylab)
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(decimals=0))
    legend(fig, -0.06)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    name = f"blog_results_repair_{kind}"
    for ext in ("svg", "pdf"):
        fig.savefig(HERE / f"{name}.{ext}", bbox_inches="tight")
    if out_dir:
        fig.savefig(out_dir / f"{name}.png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"--- {kind}")
    for (mlab, alab), p in pts.items():
        print(f"{mlab:10s} {alab:21s} {p['k']:2d}/{p['n']}  {p['y']:5.1f}% +- {p['ye']:4.1f}  "
              f"tokens {p['tokens']:8.0f}  usd {p['usd']:.4f}  wall {p['wall']:5.1f} s")

# ---- efficiency: Pareto plots of loose repair rate against cost, one column per model (loose since 2026-12-08, the user)
# (the user's request of 2026-12-07: "for the efficiency let's do pareto instead of bar plots").
# Each point is one arm on one model; the dashed step line joins the arms that no other arm of the
# same model beats on both axes (lower cost and higher repair rate). Nothing is compared across models.
pts = points("loose", PARETO_ARMS)
for m, mlab in MODELS:
    for a, alab, _ in PARETO_ARMS:
        r = rows[(m, a)]
        pts[(mlab, alab)].update(tokens_e=num(r["tokens_per_run_seed_std"]) or 0.0,
                                 usd_e=num(r["usd_per_run_seed_std"]) or 0.0,
                                 wall_e=num(r["wall_s_per_run_seed_std"]) or 0.0)
METRICS = [("tokens", "Tokens per run", True), ("usd", "USD per run", True), ("wall", "Wall time per run (s)", False)]


def front(ps, key):
    """Arms not beaten on both axes by another arm of the same model (ties kept)."""
    keep = [p for p in ps if not any(q is not p and q[key] <= p[key] and q["y"] >= p["y"]
                                     and (q[key] < p[key] or q["y"] > p["y"]) for q in ps)]
    return sorted(keep, key=lambda p: p[key])


fig, axes = plt.subplots(len(METRICS), len(MODELS), figsize=(15.0, 10.5))
for col, (_, mlab) in enumerate(MODELS):
    ps = [dict(pts[k], arm=k[1]) for k in pts if k[0] == mlab]
    for row, (key, xlab, log) in enumerate(METRICS):
        ax = axes[row][col]
        f = front(ps, key)
        xs, ys = [], []
        for i, p in enumerate(f):  # step line: flat to the next point's cost, then up
            xs += [p[key]] if i == 0 else [p[key], p[key]]
            ys += [p["y"]] if i == 0 else [f[i - 1]["y"], p["y"]]
        ax.plot(xs, ys, ls=(0, (4, 3)), color="#777777", lw=1.0, zorder=1)
        for p in ps:
            on = p in f
            ax.errorbar(p[key], p["y"], xerr=p[f"{key}_e"] or None, yerr=p["ye"] or None, fmt="none",
                        ecolor=p["colour"], elinewidth=0.9, alpha=0.7, zorder=2)
            ax.scatter(p[key], p["y"], s=90 if on else 60, color=p["colour"], zorder=3,
                       edgecolor="#111111" if on else "white", linewidth=1.2 if on else 0.8)
        if log:
            ax.set_xscale("log")
            ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
                (lambda v, _: f"{v / 1000:g}k") if key == "tokens" else (lambda v, _: f"\\${v:g}")))
            ax.xaxis.set_major_locator(matplotlib.ticker.LogLocator(base=10, subs=(1, 2, 5)))
            ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
            ax.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
            ax.tick_params(axis="x", labelsize=10)
            lo = min(p[key] for p in ps); hi = max(p[key] for p in ps)
            ax.set_xlim(lo / 1.6, hi * 1.6)
        else:
            ax.set_xlim(0, max(p[key] for p in ps) * 1.15)
        ax.set_ylim(0, 100)
        ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(decimals=0))
        ax.grid(color="#E3E3E3", linewidth=0.6)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.set_xlabel(xlab, fontsize=11)
        if col == 0:
            ax.set_ylabel("Repair rate")
        if row == 0:
            ax.set_title(mlab, fontsize=13)
h = [Line2D([], [], ls="", marker="o", markersize=8, color=c, label=l) for _, l, c in PARETO_ARMS]
h.append(Line2D([], [], ls="", marker="o", markersize=8, color=CC[1], label=CC[0]))
h.append(Line2D([], [], ls="", marker="o", markersize=8, color="white", markeredgecolor="#111111",
                label="on the model's Pareto front"))
h.append(Line2D([], [], ls=(0, (4, 3)), color="#777777", label="Pareto front"))
fig.legend(handles=h, loc="lower center", bbox_to_anchor=(0.5, -0.02), ncol=len(h), frameon=False,
           handletextpad=0.3, columnspacing=1.2, fontsize=11)
fig.tight_layout(rect=(0, 0.03, 1, 1), w_pad=1.0, h_pad=1.4)
for ext in ("svg", "pdf"):
    fig.savefig(HERE / f"blog_results_pareto.{ext}", bbox_inches="tight")
if out_dir:
    fig.savefig(out_dir / "blog_results_pareto.png", dpi=130, bbox_inches="tight")
for (mlab, _) in [(l, None) for _, l in MODELS]:
    ps = [dict(pts[k], arm=k[1]) for k in pts if k[0] == mlab]
    print(mlab, {key: [p["arm"] for p in front(ps, key)] for key, _, _ in METRICS})

# ---- efficiency as bars: tokens, USD and wall time per run, one column each, linear axes
# (the user's request of 2026-12-08: "one figure (3 columns) bar plots for tokens, USD, wall time.
# Do not use log scale"). Each bar is the seed mean, its error bar the seed standard deviation.
# Tokens and USD have a broken y-axis, so that Claude Code's bar does not flatten the others
# (user's request of 2026-12-08: "30-100k in tokens and 0.1 to $0.17"): the lower part runs from 0 to
# the first value, the upper part from the second value up to above Claude Code's bar.
BREAK = {"tokens": (30e3, 100e3, 120e3), "usd": (0.10, 0.17, 0.215)}
FMT = {"tokens": lambda v: f"{v / 1000:.1f}k" if v < 1e4 else f"{v / 1000:.0f}k",
       "usd": lambda v: "\\$" + f"{v:.2g}",   # two significant figures: Qwen's runs cost under a tenth of a cent
       "wall": lambda v: f"{v:.0f}"}
TICKS = {"tokens": matplotlib.ticker.FuncFormatter(lambda v, _: f"{v / 1000:g}k"),
         "usd": matplotlib.ticker.FuncFormatter(lambda v, _: f"\\${v:g}")}
fig = plt.figure(figsize=(16.0, 4.6))
gs = fig.add_gridspec(2, len(METRICS), height_ratios=(1, 3), hspace=0.08, wspace=0.28)
for col, (key, ylab, _) in enumerate(METRICS):
    if key not in BREAK:
        ax = fig.add_subplot(gs[:, col])
        ax.set_ylim(0, max(p[key] + p[f"{key}_e"] for p in pts.values()) * 1.22)
        bars(ax, pts, key, FMT[key], err=f"{key}_e", rot=90, fs=8.5)
        ax.set_ylabel(ylab)
        ax.tick_params(axis="x", labelsize=11)
        continue
    lo, hi, top = BREAK[key]
    up, ax = fig.add_subplot(gs[0, col]), fig.add_subplot(gs[1, col])
    up.set_ylim(hi, top)
    ax.set_ylim(0, lo)
    bars(up, pts, key, FMT[key], err=f"{key}_e", rot=90, fs=8.5, label_ok=lambda v, e: v > hi)
    bars(ax, pts, key, FMT[key], err=f"{key}_e", rot=90, fs=8.5, label_ok=lambda v, e: v <= lo)
    up.spines["bottom"].set_visible(False)
    up.tick_params(axis="x", bottom=False, labelbottom=False)
    up.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(2))
    for a in (up, ax):
        a.yaxis.set_major_formatter(TICKS[key])
    ax.tick_params(axis="x", labelsize=11)
    ax.set_ylabel(ylab)
    ax.yaxis.set_label_coords(-0.16 if key == "usd" else -0.12, 0.67)   # centred on both parts together
    # the break: two short slanted strokes on the y-axis, one on each part
    kw = dict(marker=[(-1, -0.5), (1, 0.5)], markersize=9, linestyle="none", color="k", mec="k", mew=1, clip_on=False)
    up.plot([0], [0], transform=up.transAxes, **kw)
    ax.plot([0], [1], transform=ax.transAxes, **kw)
legend(fig, -0.05)
for ext in ("svg", "pdf"):
    fig.savefig(HERE / f"blog_results_cost.{ext}", bbox_inches="tight")
if out_dir:
    fig.savefig(out_dir / "blog_results_cost.png", dpi=130, bbox_inches="tight")
plt.close(fig)


# ---- controls: correct scripts (6 per seed, 18 per arm and model). Left, the share the arm declared
# broken: only the arms with a check stage can (Baseline and Claude Code have no declare step, so they
# are left out rather than drawn as zeros). Right, the share whose final value left tolerance.
# Bars are the seed mean of the per-seed share, error bars its seed standard deviation, labels k/18.
def control_points(col):
    out = {}
    for m, mlab in MODELS:
        for a, alab, colour in ARMS:
            r = rows[(m, a)]
            assert r["controls_n"] == "18", (m, a)
            out[(mlab, alab)] = dict(y=100 * float(r[f"{col}_seed_mean"]) / 6, ye=100 * float(r[f"{col}_seed_std"]) / 6,
                                     label=f"{r[col]}/18", colour=colour)
    return out


cc_out = []
for seed, d in enumerate(CC_DIRS):
    sc = [json.load(open(r / "score.json")) for r in sorted(d.glob(f"t*__CC__s{seed}"))]
    ct = [x for x in sc if x["kind"] == "unbroken"]
    assert len(ct) == 6, d
    cc_out.append(sum(not x["within_tolerance"] for x in ct))
CTRL = [("controls_declared_broken", "Declared a correct script broken", ["Full LLM check", "MD Doctor"]),
        ("controls_outside_tolerance", "Value outside tolerance", None)]
fig, axes = plt.subplots(1, 2, figsize=(14.0, 4.2), gridspec_kw=dict(width_ratios=(2.6, 4)))
for ax, (col, title, arms) in zip(axes, CTRL):
    cp = control_points(col)
    if arms is None:
        cp[("Opus 5.5", CC[0])] = dict(y=100 * statistics.mean(cc_out) / 6, ye=100 * statistics.stdev(cc_out) / 6,
                                       label=f"{sum(cc_out)}/18", colour=CC[1])
    ax.set_ylim(0, 70)
    bars(ax, cp, "y", None, err=True, fs=9.5, arms=arms)
    ax.set_title(title, fontsize=13)
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(decimals=0))
    ax.tick_params(axis="x", labelsize=11)
axes[0].set_ylabel("Share of control runs")
legend(fig, -0.06)
fig.tight_layout(rect=(0, 0.05, 1, 1), w_pad=2.0)
for ext in ("svg", "pdf"):
    fig.savefig(HERE / f"blog_results_controls.{ext}", bbox_inches="tight")
if out_dir:
    fig.savefig(out_dir / "blog_results_controls.png", dpi=130, bbox_inches="tight")
plt.close(fig)
print("controls: Claude Code outside tolerance per seed", cc_out)
