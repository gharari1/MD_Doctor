#!/usr/bin/env python3
"""Per-task table for the suite builder's report, from the private files and the validation report.

    ~/miniconda3/envs/mddr/bin/python suite/private/tools/report_table.py [--md suite/private/TASKS.md]

For every task: kind, family, tier, property, system, underlying simulation, reference, tolerance in physical
units, which term of the rule set it, how far the given script is from the reference in tolerances (the
smallest miss over the seeds for a broken task, the largest deviation for an unbroken one), and the largest
deviation of the correct twin on the held-out seeds and of the alternative variants. Also the counts the brief
asks for. The output names faults' families and is private.
"""
import argparse
import collections
import json
import sys
from pathlib import Path

SUITE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SUITE))
import suitelib as S  # noqa: E402


def fmt(x: float) -> str:
    return f"{x:.6g}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", help="write the table as Markdown to this file")
    args = ap.parse_args()
    report = json.loads((S.PRIVATE / "validation_report.json").read_text()) if (S.PRIVATE / "validation_report.json").is_file() else {"results": []}
    passed = {r["task_id"]: r["pass"] for r in report["results"]}
    rows = []
    for tid in S.task_ids():
        d = S.PRIVATE / tid
        setup = json.loads((d / "setup.json").read_text())
        fault = json.loads((d / "fault.json").read_text())
        ref = json.loads((d / "reference.json").read_text())
        devs = ref.get("given_deviations_in_tolerances") or []
        control = fault["control"]
        rows.append({
            "id": tid, "kind": "unbroken" if control else "broken", "family": fault["family"], "tier": fault.get("tier") or "",
            "evidence": fault.get("cheapest_evidence") or "",
            "entry": fault.get("table_entry", ""), "property": setup["property"], "system": setup["system"], "base": setup["base"],
            "units": ref["units"], "reference": ref["reference"], "tolerance": ref["tolerance"],
            "relative_tolerance": ref["tolerance"] / abs(ref["reference"]), "set_by": ref.get("tolerance_set_by"),
            "seed_std": ref["seed_std"], "miss": (max(devs) if control else min(devs)) if devs else None,
            "variants_max": max((v.get("deviation_in_tolerances") or 0) for v in ref.get("variants", [{}])),
            "held_out_max": max(ref.get("held_out_deviations_in_tolerances") or [float("nan")]),
            "seconds": (ref.get("seconds") or {}).get("twin_max"), "validated": passed.get(tid),
        })
    lines = ["| Task | Kind | Family | Tier | Cheapest evidence | Property | Underlying simulation | Reference | Tolerance | Rel. | Set by | Given: miss (tol) | Twin, held-out seeds: max (tol) | Variants: max (tol) | Run (s) | Valid |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['id']} | {r['kind']} | {r['family']} | {r['tier']} | {r['evidence']} | {r['property']} | {r['base']} | {fmt(r['reference'])} {r['units']} | "
                     f"{fmt(r['tolerance'])} | {100 * r['relative_tolerance']:.2f} % | {r['set_by']} | "
                     f"{r['miss']:.2f} | {r['held_out_max']:.2f} | {r['variants_max']:.2f} | {r['seconds']} | {'yes' if r['validated'] else ('no' if r['validated'] is False else '?')} |")
    broken = [r for r in rows if r["kind"] == "broken"]
    counts = {k: dict(sorted(collections.Counter(r[k] for r in (broken if k in ("family", "tier", "evidence") else rows)).items()))
              for k in ("kind", "family", "tier", "evidence", "property", "system")}
    counts["underlying_simulations"] = len({r["base"] for r in rows})
    counts["most_tasks_on_one_simulation"] = max(collections.Counter(r["base"] for r in rows).values())
    last3 = sum(1 for r in broken if r["family"] in ("equilibration", "sampling_uncertainty", "analysis_extraction"))
    smallest = min(broken, key=lambda r: r["miss"]) if broken else None
    text = "\n".join(lines)
    summary = {"counts": counts, "broken_in_last_three_families": last3,
               "smallest_miss": {"task": smallest["id"], "tolerances": round(smallest["miss"], 2)} if smallest else None,
               "largest_unbroken_deviation": max((r["miss"] for r in rows if r["kind"] == "unbroken"), default=None),
               "largest_held_out_twin_deviation": max(r["held_out_max"] for r in rows),
               "largest_variant_deviation": max(r["variants_max"] for r in rows),
               "tolerance_set_by": dict(collections.Counter(r["set_by"] for r in rows)),
               "all_validated": all(r["validated"] for r in rows)}
    print(text)
    print(json.dumps(summary, indent=2))
    if args.md:
        Path(args.md).write_text("# Tasks of the suite (private)\n\nWritten by `tools/report_table.py` from each task's private files and the "
                                 "validation report.\n\n" + text + "\n\n```json\n" + json.dumps(summary, indent=2) + "\n```\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
