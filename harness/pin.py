"""Print the hashes a batch pins, as shell assignments (harness/README.md, "Starting a batch").

    eval "$(env -i PATH=/usr/bin:/bin HOME="$HOME" LANG=en_US.UTF-8 MDDR_QWEN_BASE_URL="$MDDR_QWEN_BASE_URL" \
        MDDR_QWEN_SERVER_INFO="$MDDR_QWEN_SERVER_INFO" ~/miniconda3/envs/mddr/bin/python -m harness.pin \
        --model harness/models/qwen.json)"

prints H_CONFIG (config_hash with default settings), H_B1 (the hook hash of B1) and H_B2D1 (of B2, D1 and D2), computed
exactly as harness.run_task computes them (the reviewer's command of R1 re-check 2, Part 3, as a module). Run it in
the same environment as the batch's runs: config_hash includes the model configuration as the environment fills it.
Settings other than the defaults go in as run_task's options do (--run-budget, --mpi-procs, ...).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .hook import hook_spec_for
from .model import load_model_config, public_view
from .run_task import hook_source
from .settings import Settings, config_hash, tool_versions


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m harness.pin", description=__doc__.split("\n\n")[0])
    ap.add_argument("--model", required=True)
    ap.add_argument("--run-budget", type=int)
    ap.add_argument("--max-revisions", type=int)
    ap.add_argument("--lammps-timeout", type=int)
    ap.add_argument("--task-timeout", type=int)
    ap.add_argument("--mpi-procs", type=int)
    args = ap.parse_args(argv)
    settings = Settings.from_overrides(run_budget=args.run_budget, max_revisions=args.max_revisions,
                                       lammps_timeout_s=args.lammps_timeout, task_timeout_s=args.task_timeout,
                                       mpi_procs=args.mpi_procs)
    model_public = public_view(load_model_config(args.model))
    print(f"H_CONFIG={config_hash(settings, model_public, tool_versions(Path(sys.prefix)))}")
    print(f"H_B1={hook_source(hook_spec_for('B1'), Path('.'))['hash']}")
    print(f"H_B2D1={hook_source(hook_spec_for('B2'), Path('.'))['hash']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
