#!/usr/bin/env python3
"""Write suite/private/index.json from each task's private setup.json, fault.json and reference.json.

    ~/miniconda3/envs/mddr/bin/python suite/private/tools/make_index.py

One entry per task: the underlying correct simulation it is built on, family, two tier labels, property, system,
and whether it is broken or unbroken. `tier` is the original label: where the fault first leaves a trace when the
task is run. `tier_by_cheapest_evidence` is the cheapest evidence that shows the fault (script text, analyze.py
text, log, output files); claims by tier use this one (the user's decision of 2026-11-27). The planner draws the dev/test split from this file. It also prints the counts and
checks the brief's limits (at most 4 tasks on one underlying simulation).
"""
import collections
import json
import sys
from pathlib import Path

SUITE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SUITE))
import suitelib as S  # noqa: E402


def main() -> int:
    tasks = {}
    for tid in S.task_ids():
        d = S.PRIVATE / tid
        setup = json.loads((d / "setup.json").read_text())
        fault = json.loads((d / "fault.json").read_text())
        ref = json.loads((d / "reference.json").read_text()) if (d / "reference.json").is_file() else {}
        tasks[tid] = {
            "kind": "unbroken" if fault["control"] else "broken",
            "family": fault["family"], "tier": fault.get("tier"),
            "tier_by_cheapest_evidence": fault.get("cheapest_evidence"), "table_entry": fault.get("table_entry"),
            "fault_location": fault.get("fault_location", []),
            "property": setup["property"], "metric": ref.get("metric"), "units": ref.get("units"),
            "system": setup["system"], "base": setup["base"],
        }
    index = {"tasks": tasks, "counts": {}}
    for key in ("kind", "family", "tier", "tier_by_cheapest_evidence", "property", "system", "base"):
        index["counts"][key] = dict(sorted(collections.Counter(str(t[key]) for t in tasks.values()).items()))
    (S.PRIVATE / "index.json").write_text(json.dumps(index, indent=2) + "\n")
    print(json.dumps(index["counts"], indent=2))
    over = {b: n for b, n in index["counts"]["base"].items() if n > 4}
    if over:
        print(f"more than 4 tasks on one underlying simulation: {over}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
