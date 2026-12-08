"""Read the check level's outputs (check.sh) into <out>/check.json and one line per item.

    python check_summary.py --out <check folder> --smoke-ok 0|1

From suite/validate.py's report it reads tests 1 (layout), 2 (runs), 3 (given), 4 (correct) and 6 (lint) of each
task; test 5 (the harness under the macOS sandbox) is skipped in the container. It also records the largest
deviation of the correct twin's held-out seeds, in tolerances, which compare.py shows as the LAMMPS layer.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

READ = ("1_layout", "2_runs", "3_given", "4_correct", "6_lint")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--smoke-ok", type=int, required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    smoke = (out / "smoke.log").read_text() if (out / "smoke.log").is_file() else ""
    melt_diff = [float(x) for x in re.findall(r"largest scaled difference ([-0-9.eE+]+)", smoke)]
    result = {"smoke": {"pass": bool(a.smoke_ok), "log": "smoke.log", "melt_largest_difference": melt_diff or None},
              "tasks": {}, "pass": False}
    try:
        rep = json.loads((out / "validation.json").read_text())
        rows = rep.get("results") or []
    except (OSError, ValueError):
        rows = []
        result["validation_error"] = "no readable validation.json (see validation.log)"
    ok = bool(a.smoke_ok) and bool(rows)
    for r in rows:
        tests = r.get("tests") or {}
        read = {k: bool((tests.get(k) or {}).get("pass")) for k in READ}
        correct = tests.get("4_correct") or {}
        dev = [abs(x) for x in (correct.get("held_out_deviations_in_tolerances") or []) if isinstance(x, (int, float))]
        result["tasks"][r["task_id"]] = {"kind": r.get("kind"), "tests": read, "pass": all(read.values()),
                                         "held_out_max_deviation_in_tolerances": max(dev) if dev else None,
                                         "reference_drift_in_tolerances": correct.get("reference_drift_in_tolerances"),
                                         "given_smallest_miss_in_tolerances": (tests.get("3_given") or {}).get("smallest_miss"),
                                         "problems": {k: (tests.get(k) or {}).get("problems") for k in READ
                                                      if not read[k]}}
        ok = ok and all(read.values())
    result["pass"] = ok
    (out / "check.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"check: LAMMPS smoke {'PASS' if a.smoke_ok else 'FAIL'}")
    for t, v in result["tasks"].items():
        print(f"check: {t} ({v['kind']}) tests 1-4 and 6 {'PASS' if v['pass'] else 'FAIL'}"
              + (f"; failed: {', '.join(k for k, p in v['tests'].items() if not p)}" if not v["pass"] else ""))
    if not rows:
        print("check: suite validation gave no results (see validation.log)")
    print(f"check: {'ALL PASS' if ok else 'FAILED'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
