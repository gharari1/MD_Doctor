"""Print arm RVD2's pins, as shell assignments (from the project root, with the model's forwarder up and its
environment sourced, as for harness.pin):

    eval "$(env -i PATH=/usr/bin:/bin HOME="$HOME" LANG=en_US.UTF-8 \
        MDDR_CLAUDE_OPUS_BASE_URL="$MDDR_CLAUDE_OPUS_BASE_URL" \
        ~/miniconda3/envs/mddr/bin/python -m tools.rvD2.pin --model harness/models/claude-opus-5.5.json)"

H_CONFIG is the harness's config_hash and H_D2 the D2 hook's hook_source_hash (all of src/, so the same value as
D1's on the same tree), both computed by the unchanged harness code exactly as harness.pin and run_task compute them.
H_RVD2 is
the arm's own pin (tools/rvD2/__init__.py, rvD2_pin): H_CONFIG, H_D2 and the arm's files. tools.rvD2.run_rvD2 takes
them as --expect-config-hash, --expect-hook-hash and --expect-rvd2-hash.

The overlap options are run_rvD2's and must be the same on both commands: none (or --no-early-diagnostic, which names
the default: the statement request early), --no-overlap, or --early-diagnostic (both overlaps). H_CONFIG and H_D2 are
the same for all three; H_RVD2 differs.
"""
from __future__ import annotations

import argparse
import sys

from .run_rvD2 import add_overlap_options, compute_pin


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.rvD2.pin")
    ap.add_argument("--model", required=True)
    ap.add_argument("--task", default="harness/toy/tasks/toy_lj_temperature",
                    help="any task folder (the hook's hash is of src/ and does not depend on it)")
    ap.add_argument("--run-budget", type=int)
    ap.add_argument("--max-revisions", type=int)
    ap.add_argument("--lammps-timeout", type=int)
    ap.add_argument("--task-timeout", type=int)
    ap.add_argument("--mpi-procs", type=int)
    add_overlap_options(ap)                      # the same three settings as run_rvD2; each has its own H_RVD2
    ap.add_argument("--verbose", action="store_true", help="also print the pin's parts (as comments)")
    a = ap.parse_args(argv)
    pin = compute_pin(a)
    print(f"H_CONFIG={pin['config_hash']}")
    print(f"H_D2={pin['hook_source_hash']}")
    print(f"H_RVD2={pin['hash']}")
    if a.verbose:
        for k, v in pin.items():
            print(f"# {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
