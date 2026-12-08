"""Print arm RVLC's pins, as shell assignments (from the project root, with the model's forwarder up and its
environment sourced, as for harness.pin):

    eval "$(env -i PATH=/usr/bin:/bin HOME="$HOME" LANG=en_US.UTF-8 \
        MDDR_CLAUDE_OPUS_BASE_URL="$MDDR_CLAUDE_OPUS_BASE_URL" \
        ~/miniconda3/envs/mddr/bin/python -m tools.rvlc.pin --model harness/models/claude-opus-5.5.json)"

H_CONFIG is the harness's config_hash and H_B2 B2's hook_source_hash (harness.pin's H_B2D1), both computed by the
unchanged harness code exactly as harness.pin and run_task compute them (they are the same values a B2 batch on
this model pins). H_RVLC is the arm's own pin (tools/rvlc/__init__.py, rvlc_pin): H_CONFIG, H_B2 and the arm's files. tools.rvlc.run_rvlc takes
them as --expect-config-hash, --expect-hook-hash and --expect-rvlc-hash.
"""
from __future__ import annotations

import argparse
import sys

from .run_rvlc import compute_pin


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.rvlc.pin")
    ap.add_argument("--model", required=True)
    ap.add_argument("--task", default="harness/toy/tasks/toy_lj_temperature",
                    help="any task folder (the hook's hash is of src/ and does not depend on it)")
    ap.add_argument("--run-budget", type=int)
    ap.add_argument("--max-revisions", type=int)
    ap.add_argument("--lammps-timeout", type=int)
    ap.add_argument("--task-timeout", type=int)
    ap.add_argument("--mpi-procs", type=int)
    ap.add_argument("--verbose", action="store_true", help="also print the pin's parts (as comments)")
    a = ap.parse_args(argv)
    pin = compute_pin(a)
    print(f"H_CONFIG={pin['config_hash']}")
    print(f"H_B2={pin['hook_source_hash']}")
    print(f"H_RVLC={pin['hash']}")
    if a.verbose:
        for k, v in pin.items():
            print(f"# {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
