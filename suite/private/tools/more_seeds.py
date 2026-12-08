#!/usr/bin/env python3
"""Eight more velocity seeds for the correct twin of every task, for suite/private/DECISIONS.md. Nothing is applied.

    ~/miniconda3/envs/mddr/bin/python suite/private/tools/more_seeds.py

The reference and the tolerance of a task come from 8 seeds (the script's own and validate.OTHER_SEEDS). A standard
deviation estimated from 8 runs is itself uncertain by about a quarter, and the tolerance is five of them. This tool
runs the twin with the 8 seeds below as well, so that decision_tables.py can show what reference, tolerance and
margins each task would have with 16. The held-out seeds of validate.py (808, 909, 1010) stay held out.
Results: suite/private/more_seeds.json. No reference.json is touched.
"""
import json
import sys
from pathlib import Path

SUITE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SUITE))
import suitelib as S  # noqa: E402
import validate as V  # noqa: E402

EXTRA_SEEDS = [1111, 1212, 1313, 1414, 1515, 1616, 1717, 1818]


def main() -> int:
    runner = S.Runner(S.SUITE / "_work" / "more_seeds")
    out = {"seeds": EXTRA_SEEDS, "tasks": {}}
    for tid in S.task_ids():
        g = V.gather(tid)
        runs = V.run_values(g, runner, g["twin_script"], g["twin_analyze"], EXTRA_SEEDS)
        bad = [r["seed"] for r in runs if r["value"] is None or r["returncode"] != 0 or r["errors"]]
        out["tasks"][tid] = {"twin_values": [r["value"] for r in runs], "failed_seeds": bad}
        print(tid, "failed" if bad else "ok", [round(r["value"], 6) if r["value"] is not None else None for r in runs], flush=True)
        (S.PRIVATE / "more_seeds.json").write_text(json.dumps(out, indent=1) + "\n")
    print(f"{runner.lammps_runs} LAMMPS runs, {runner.lammps_seconds:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
