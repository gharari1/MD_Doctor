"""Arm RVG1's agent process: the harness's own worker (harness/worker.py, unchanged), building RVG1's agent.

    python -P -m mddr_rvG1.worker <out_dir>/spec.json      (started by harness.run_task through tools.rvG1.run_rvG1)

The spec says arm "D1" and hook md_doctor.hooks:get_hook, so harness.worker loads D1's hook and builds the hook's
model as for D1, then calls harness.agent.build_hooked, which is RVG1's builder here (agent.build_rvG1). The key,
the event log, the agent_config record, the result and the diagnosis on the pipe are all harness.worker's.
"""
from __future__ import annotations

import sys

import harness.agent

from .agent import build_rvG1


def main() -> int:
    harness.agent.build_hooked = build_rvG1          # read by harness.worker.main at call time
    from harness.worker import main as harness_worker_main

    return harness_worker_main()


if __name__ == "__main__":
    sys.exit(main())
