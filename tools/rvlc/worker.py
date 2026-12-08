"""Arm RVLC's agent process: the harness's own worker (harness/worker.py, unchanged), building RVLC's agent.

    python -P -m mddr_rvlc.worker <out_dir>/spec.json      (started by harness.run_task through tools.rvlc.run_rvlc)

The spec says arm "B2" and hook md_doctor.hooks:get_hook, so harness.worker loads B2's hook and builds the hook's
model as for B2, then calls harness.agent.build_hooked, which is RVLC's builder here (agent.build_rvlc). The key,
the event log, the agent_config record, the result and the diagnosis on the pipe are all harness.worker's.
"""
from __future__ import annotations

import sys

import harness.agent

from .agent import build_rvlc


def main() -> int:
    harness.agent.build_hooked = build_rvlc          # read by harness.worker.main at call time
    from harness.worker import main as harness_worker_main

    return harness_worker_main()


if __name__ == "__main__":
    sys.exit(main())
