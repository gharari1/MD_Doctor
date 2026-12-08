"""Project a batch's cost and time from our runs (repro/reference/expected.json), before anything is spent.

    python estimate.py --reference haiku55 --kind devpilot --arms B0,B1,D1,D2 --runs 56 \\
        --price-in 0.1 --price-out 0.5

Cost: for each arm, our mean prompt and completion tokens per run of the same model in our three-seed test batches
(also for a toy, one task or a dev pilot: there is no dev pilot of record for the rewrite-first arms), times the person's prices, times the number of runs of that arm, times 1.15 for
retries and reruns. A model we did not run is projected from the most token-hungry of our hosted models per arm,
and says so. Time: our mean wall time per run, plus 0.2 min of scoring per run, run one at a time; a slower machine
takes longer. Prints shell assignments: EST_USD, EST_MIN, EST_BASIS.
"""
from __future__ import annotations

import argparse
import json
import shlex
import sys
from pathlib import Path

REPRO = Path(__file__).resolve().parent.parent


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reference", default="")
    ap.add_argument("--code", default="rv")   # accepted for older callers; the kit has one code set
    ap.add_argument("--kind", required=True)
    ap.add_argument("--arms", required=True)
    ap.add_argument("--runs", type=int, required=True)
    ap.add_argument("--price-in", type=float, required=True)
    ap.add_argument("--price-out", type=float, required=True)
    a = ap.parse_args(argv)
    batches = json.loads((REPRO / "reference" / "expected.json").read_text())["batches"]
    arms = [x for x in a.arms.split(",") if x]
    per_arm = max(1, a.runs // max(1, len(arms)))
    key = f"{a.reference}/rv/test"
    if key in batches:
        sources = [batches[key]]
        basis = f"our {batches[key]['label']} test runs"
    else:
        sources = [b for k, b in batches.items() if not k.startswith("standard")]
        basis = "the most token-hungry of our Claude models: no runs of this model of ours"
    usd = minutes = 0.0
    for arm in arms:
        rows = [s["arms"][arm] for s in sources if arm in s["arms"]]
        if not rows:
            continue
        tin = max(r["mean_tokens_input"] or 0 for r in rows)
        tout = max(r["mean_tokens_output"] or 0 for r in rows)
        wall = max(r["mean_wall_seconds"] or 60 for r in rows)
        usd += per_arm * (tin * a.price_in + tout * a.price_out) / 1e6
        minutes += per_arm * (wall / 60 + 0.2)
    usd *= 1.15
    print(f"EST_USD={usd:.2f}")
    print(f"EST_MIN={max(1, round(minutes))}")
    print(f"EST_BASIS={shlex.quote(basis)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
