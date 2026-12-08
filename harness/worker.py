"""The agent process of one run. Started by harness.run_task inside the sandbox; not meant to be run by hand.

    python -P -m harness.worker <out_dir>/spec.json      (the model key arrives on stdin)

`-P` keeps the working directory off the front of the import path, so a task file cannot shadow a module the
worker imports; a hook module in the task folder is still found (harness.hook.load_hook appends the working
directory at the end). The worker reads the model key from stdin, then points stdin at /dev/null, so the key is
never in any process's environment. It builds two chat models, one for LammpsAgent and one for the hook, so their
requests are logged with different sources; builds the arm's agent; records the constructed agent's configuration
(`agent_config` event); runs it; and sends its result to run_task on a pipe only it holds (harness.events,
send_result; since R1 re-check 2 not a file in the run directory). Everything worth measuring is appended to
<out_dir>/events.jsonl as it happens, so a run that is killed still leaves its token and run counts behind.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def read_key_from_stdin() -> str:
    key = sys.stdin.readline().strip()
    devnull = os.open(os.devnull, os.O_RDONLY)
    os.dup2(devnull, 0)                     # children inherit /dev/null, not the pipe
    os.close(devnull)
    return key


def main() -> int:
    key = read_key_from_stdin()
    from .events import EventLog, open_result_channel, send_result

    open_result_channel()
    spec = json.loads(Path(sys.argv[1]).read_text())
    out_dir = Path(spec["out_dir"])

    events = EventLog(out_dir / "events.jsonl")
    result = {"status": "worker_error", "error": None, "final_returncode": None}
    t0 = time.time()
    try:
        from .model import build_chat_model
        from .task import load_task

        task = load_task(spec["given_dir"])
        llm = build_chat_model(spec["model"], key, events=events, seed=spec.get("seed"), source="agent")
        os.chdir(spec["workdir"])
        events.write("agent_start", arm=spec["arm"], task_id=task.id)

        from .agent import agent_config, agent_inputs, build_b0, build_hooked

        inputs = agent_inputs(task)
        if spec["arm"] == "B0":
            agent = build_b0(llm, task, spec)
        else:
            from .hook import load_hook

            hook = load_hook(spec["hook"], spec["arm"])
            hook_llm = build_chat_model(spec["model"], key, events=events, seed=spec.get("seed"), source="hook")
            agent = build_hooked(llm, hook_llm, task, spec, hook, events)
        del key
        events.write("agent_config", **agent_config(agent, inputs, llm))
        state = agent.invoke(inputs)
        rc = state.get("run_returncode") if isinstance(state, dict) else None
        result.update(
            status="completed" if rc == 0 else "lammps_failed",
            final_returncode=rc,
            fix_attempts=state.get("fix_attempts") if isinstance(state, dict) else None,
            verify_rounds=state.get("verify_round") if isinstance(state, dict) else None,
            verify_revisions=state.get("verify_revisions") if isinstance(state, dict) else None,
            hook_errors=getattr(agent, "hook_errors", []),
        )
    except Exception as exc:  # noqa: BLE001 - reported in the manifest
        result.update(status="worker_error", error=f"{type(exc).__name__}: {exc}"[:2000],
                      traceback=traceback.format_exc()[-6000:])
    # A model-side failure (hosted models, `model_failure_ends_run`: harness/replies.py item 6) decides the outcome,
    # whatever the agent or hook did after it: the run ended for a cause outside the arm.
    from . import replies

    if replies.MODEL_FAILURE is not None:
        result.update(status="worker_error", model_failure=replies.MODEL_FAILURE,
                      error=f"model failure (outside the arm): {replies.MODEL_FAILURE.get('error')}"[:2000])
    result["seconds"] = round(time.time() - t0, 3)
    events.write("agent_end", status=result["status"], seconds=result["seconds"])
    send_result("result", result=result)
    return 0 if result["status"] != "worker_error" else 1


if __name__ == "__main__":
    sys.exit(main())
