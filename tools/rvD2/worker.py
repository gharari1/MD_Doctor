"""Arm RVD2's agent process: the harness's own worker (harness/worker.py, unchanged), building RVD2's agent.

    python -P -m mddr_rvD2.worker <out_dir>/spec.json      (started by harness.run_task through tools.rvD2.run_rvD2)

The spec says arm "D2" and hook md_doctor.hooks:get_hook, so harness.worker loads D2's hook and builds the hook's
model as for D1, then calls harness.agent.build_hooked, which is RVD2's builder here (agent.build_rvD2). The key,
the event log, the agent_config record, the result and the diagnosis on the pipe are all harness.worker's.
"""
from __future__ import annotations

import sys

import harness.agent

from .agent import build_rvD2


def main() -> int:
    harness.agent.build_hooked = build_rvD2          # read by harness.worker.main at call time
    from harness.worker import main as harness_worker_main

    return harness_worker_main()


if __name__ == "__main__":
    sys.exit(main())
