"""Build reference/expected.json from our committed run folders (run on our checkout; reads runs/ only).

    python3 repro/reference/make_expected.py            # from project_md_dr/; rewrites repro/reference/expected.json
    python3 repro/reference/make_expected.py --check    # rebuild and compare with the committed file

The kit runs four arms, under the names the project uses in public (the user's decision of 2026-12-07):
    Baseline (B0)          = harness arm B0 (no checks)
    Full LLM check (B1)    = arm RVLC: B0's rewrite, then B2's generic re-check after each run (tools/rvlc)
    MD Doctor (D1)         = arm RVG1: B0's rewrite, then D1 vG1 after each run (tools/rvG1)
    MD Doctor 2 (D2)    = arm RVD2: RVG1 with D1 vG1's script-only checks before the first run, overlap 1 only
                             (tools/rvD2)
For each model and arm it records the repairs (a broken run is repaired when its reported value is within the task's
tolerance of the reference: score.json's `within_tolerance`, the summary's deviation_in_tolerances <= 1) of every
pooled run of our three-seed test batches
(the runner's summary.json, before the analyst's blind rulings, which is what the kit's own scorer gives), per
task: [repaired, counted] for broken tasks, and for controls the runs declared broken and pushed outside
tolerance; the mean prompt and completion tokens and wall seconds per run (for the cost projection); and which
folders each arm comes from. Every run used must carry its arm's hook hash of record (B0: none), so a folder of
another code version cannot slip in. RVLC, RVG1 and RVD2 are in-sample (designed after the test results were read),
unreviewed, description only; B0 seeds 1-2 ran after the results were read.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
RUNS = PROJECT / "runs"
OUT = Path(__file__).resolve().parent / "expected.json"
HOOKS = {"vG1": "2af3c191095376ff623a26eb03e5d41a9f9cb902e168eb5c78f3f76f15a3f09a",    # src at 71c4cee06
         "rvD2": "5617f5f7f9b0d7d792c8f0080a0702e0b4b762645b41f192cc41bc3533ed5614"}   # src at 1f39d7254
ARMS = {   # the kit's arm -> (our arm name in the run folders, its hook, public label, tools folder, src tree)
    "B0": ("B0", None, "Baseline (B0)", None, "vG1"),
    "B1": ("RVLC", HOOKS["vG1"], "Full LLM check (B1)", "rvlc", "vG1"),
    "D1": ("RVG1", HOOKS["vG1"], "MD Doctor (D1)", "rvG1", "vG1"),
    "D2": ("RVD2", HOOKS["rvD2"], "MD Doctor 2 (D2)", "rvD2", "rvD2"),
}
MODELS = {"haiku55": ("claude-haiku-5.5", "Claude Haiku 5.5"), "sonnet55": ("claude-sonnet-5.5", "Claude Sonnet 5.5"),
          "opus55": ("claude-opus-5.5", "Claude Opus 5.5"), "standard": ("standard", "Qwen (API)")}


def sources() -> dict:
    """reference -> {kit arm: [folder, ...]}; later folders fill only slots the earlier ones lack."""
    s: dict = {}
    for m in ("haiku55", "sonnet55", "opus55", "standard"):
        b0 = ([f"test_{m}_b01_v14_2026-12-01"] if m != "standard" else ["test_standard_v1_2026-11-29"]) + \
             [f"test_{m}_b0s12_v14_2026-12-02"]
        rvlc = [f"test_{m}_b0b2_s{k}_2026-12-04" for k in (0, 1, 2)]
        rvg1 = ([f"test_{m}_b0d1vG1_2026-12-04"] if m != "standard" else
                ["test_standard_b0d1vG1_s0_2026-12-04", "test_standard_b0d1vG1_s1_2026-12-04",
                 "test_standard_b0d1vG1_s1_retry_2026-12-04", "test_standard_b0d1vG1_s2_2026-12-04"])
        rvd2 = [f"test_{m}_b0d2o1_s{k}_2026-12-05" for k in (0, 1, 2)]
        s[m] = {"B0": b0, "B1": rvlc, "D1": rvg1, "D2": rvd2}
    return s


def arm_rows(folders: list[str], kit_arm: str) -> tuple[list[dict], list[str]]:
    ours, hook = ARMS[kit_arm][0], ARMS[kit_arm][1]
    rows, slots, used = [], set(), []
    for f in folders:
        summary = json.loads((RUNS / f / "summary.json").read_text())
        took = 0
        for r in summary["runs"]:
            if r.get("arm") != ours or not r.get("pooled"):
                continue
            slot = (r["task"], r["seed"])
            if slot in slots:
                continue
            h = r.get("hook_source_hash")
            if (h or None) != hook:
                raise SystemExit(f"make_expected: {f} {r['run']}: hook {str(h)[:12]} is not {ours}'s of record")
            slots.add(slot)
            rows.append(r)
            took += 1
        if took:
            used.append(f)
    return rows, used


def within_tolerance(r: dict) -> bool:
    """Repaired: the reported value is within the task's tolerance of the reference (score.py's `within_tolerance`)."""
    d = r.get("deviation_in_tolerances")
    return d is not None and d <= 1.0


def describe(rows: list[dict]) -> dict:
    broken = [r for r in rows if r.get("kind") == "broken"]
    controls = [r for r in rows if r.get("kind") != "broken"]
    per_task: dict = {}
    for r in broken:
        c = per_task.setdefault(r["task"], [0, 0])
        c[0] += within_tolerance(r)
        c[1] += 1
    ctl: dict = {}
    for r in controls:
        c = ctl.setdefault(r["task"], [0, 0, 0])
        c[0] += bool(r.get("declared_broken"))
        c[1] += bool(r.get("control_outside_tolerance"))
        c[2] += 1

    def mean(key):
        v = [r[key] for r in rows if isinstance(r.get(key), (int, float))]
        return round(statistics.mean(v), 1) if v else None
    return {"broken_repaired": sum(c[0] for c in per_task.values()),
            "broken_counted": sum(c[1] for c in per_task.values()),
            "controls_declared_broken": sum(c[0] for c in ctl.values()),
            "controls_outside_tolerance": sum(c[1] for c in ctl.values()),
            "controls_counted": sum(c[2] for c in ctl.values()),
            "per_task": dict(sorted(per_task.items())),
            "controls_per_task": dict(sorted(ctl.items())),
            "mean_tokens_input": mean("tokens_input"), "mean_tokens_output": mean("tokens_output"),
            "mean_wall_seconds": mean("wall_seconds")}


def versions() -> dict:
    m = json.loads((RUNS / "test_haiku55_b0d2o1_s0_2026-12-05" / "t02__RVD2__s0" / "manifest.json").read_text())
    v = m.get("versions") or {}
    keep = [k for k in v if k.startswith(("langchain", "langgraph")) or k in
            ("ursa-ai", "openai", "anthropic", "tiktoken", "numpy", "scipy", "atomman", "lammps", "python",
             "potentials_sha256", "mpirun")]
    return {k: v[k] for k in sorted(keep)}


def build() -> dict:
    out = {"_comment": __doc__.split("\n\n")[0] + " Generated; do not edit by hand.",
           "hooks": HOOKS,
           "arms": {a: {"ours": v[0], "label": v[2], "tools": v[3], "src": v[4], "hook": v[1]} for a, v in ARMS.items()},
           "models": {k: {"model": v[0], "label": v[1]} for k, v in MODELS.items()},
           "versions_of_our_runs": versions(), "batches": {}}
    for ref, arms in sources().items():
        entry = {"model": MODELS[ref][0], "label": MODELS[ref][1], "code": "rv", "kind": "test",
                 "sample": "in-sample (RVLC, RVG1 and RVD2 were designed after the test results were read; "
                           "B0 seeds 1-2 ran after them), unreviewed, description only",
                 "arms": {}}
        for arm, folders in arms.items():
            rows, used = arm_rows(folders, arm)
            if not rows:
                raise SystemExit(f"make_expected: no pooled {ARMS[arm][0]} runs in {folders}")
            d = describe(rows)
            d["folders"] = used
            entry["arms"][arm] = d
        out["batches"][f"{ref}/rv/test"] = entry
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    text = json.dumps(build(), indent=1, sort_keys=False) + "\n"
    if a.check:
        same = OUT.is_file() and OUT.read_text() == text
        print("make_expected: expected.json is " + ("up to date" if same else "NOT the one built now"))
        return 0 if same else 1
    OUT.write_text(text)
    print(f"make_expected: wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
