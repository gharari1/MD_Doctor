"""Arm CC: Claude Code, headless, in the same sandbox with the same statement and files.

UNVERIFIED. This launcher has not been run end to end: it needs hosted Claude (a filled-in copy of
harness/models/claude.PLACEHOLDER.json with provider "anthropic"), and the course's base URL and model ids were
not known when it was written. What was checked: the command line it builds matches `claude --help` of Claude
Code 2.1.278, and the prompt and environment are produced without error (python -m harness.cc --dry-run SPEC).

Started by harness.run_task (inside the kernel sandbox, with the task timeout) as

    python -m harness.cc <out_dir>/spec.json

Claude Code gets the working directory with the task's public files, the same task text as the LammpsAgent arms,
the same LAMMPS guard on PATH (run budget and per-run timeout), and one extra instruction: to leave
`diagnosis.json`. The reporting step afterwards is the harness's, exactly as in every other arm. Its own
configuration directory is a fresh one inside the sandbox, so it carries no memory, settings or credentials from
the user's Claude Code, and it authenticates only with the key from the model configuration.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .events import EventLog
from .settings import FAULT_FAMILIES
from .task import load_task, agent_task_text

MAX_TURNS = 60


def cc_prompt(task, settings: dict) -> str:
    return "\n".join([
        agent_task_text(task),
        "",
        "You are working in that directory now. Carry out the task. You may change `in.lammps` and `analyze.py` "
        "if you find that necessary. Leave the final versions of both files and the output files of your last "
        "LAMMPS run in this directory.",
        f"Run LAMMPS as `mpirun -np {settings['mpi_procs']} lmp -in in.lammps`. You may start at most "
        f"{settings['run_budget']} LAMMPS runs in total, and each run is stopped after {settings['lammps_timeout_s']} s.",
        "Do not write the result yourself: it is taken from `python analyze.py` after you finish.",
        "Before you finish, write `diagnosis.json` in this directory with exactly these keys: "
        '`declared_broken` (true if the files as given would have produced a wrong result, false if they were '
        f"fine), `fault_family` (one of {', '.join(FAULT_FAMILIES)}), and `diagnosis` (a short explanation of what "
        "was wrong and what you changed).",
    ])


def cc_command(prompt: str, model: str, exe: str | None = None) -> list[str]:
    exe = exe or shutil.which("claude") or "claude"      # run_task resolves it before HOME and PATH are replaced
    return [exe, "--print", prompt, "--output-format", "json", "--model", model, "--max-turns", str(MAX_TURNS),
            "--dangerously-skip-permissions",        # no one to ask; the kernel sandbox is the boundary
            "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"]


def cc_environment(spec: dict, base: dict, key: str) -> dict:
    """Claude Code reads its key from its environment, so in this arm the key IS in a process environment, by
    design (README, arm CC). Use a key that can be revoked after the run."""
    model = spec["model"]
    env = dict(base)
    env["CLAUDE_CONFIG_DIR"] = str(Path(base["HOME"]) / ".claude-cc")
    env["ANTHROPIC_API_KEY"] = key
    if model.get("base_url"):
        env["ANTHROPIC_BASE_URL"] = model["base_url"]
    env["ANTHROPIC_MODEL"] = model["model"]
    env["DISABLE_TELEMETRY"] = "1"
    env["DISABLE_AUTOUPDATER"] = "1"
    env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
    return env


def main() -> int:
    dry = "--dry-run" in sys.argv
    key = "" if dry else sys.stdin.readline().strip()
    if not dry:
        devnull = os.open(os.devnull, os.O_RDONLY)
        os.dup2(devnull, 0)
        os.close(devnull)
    from .events import open_result_channel, send_result

    open_result_channel()          # before the environment is built: claude gets neither the pipe nor its number
    spec = json.loads(Path([a for a in sys.argv[1:] if not a.startswith("--")][0]).read_text())
    out_dir = Path(spec["out_dir"])
    task = load_task(spec["given_dir"])
    prompt = cc_prompt(task, spec["settings"])
    cmd = cc_command(prompt, spec["model"]["model"], spec.get("claude_exe"))
    env = cc_environment(spec, dict(os.environ), key or "<set at run time>")
    if dry:
        shown = dict(env)
        shown["ANTHROPIC_API_KEY"] = "<set>" if shown.get("ANTHROPIC_API_KEY") else "<missing>"
        print(json.dumps({"command": cmd, "environment_keys": sorted(shown), "prompt": prompt}, indent=2))
        return 0

    events = EventLog(out_dir / "events.jsonl")
    events.write("agent_start", arm="CC", task_id=task.id)
    result = {"status": "worker_error", "error": None, "final_returncode": None}
    t0 = time.time()
    try:
        proc = subprocess.run(cmd, cwd=spec["workdir"], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        (out_dir / "cc_stdout.json").write_text(proc.stdout)
        (out_dir / "cc_stderr.txt").write_text(proc.stderr)
        try:
            reply = json.loads(proc.stdout.strip().splitlines()[-1])
        except (IndexError, json.JSONDecodeError):
            reply = {}
        usage = reply.get("usage") or {}
        events.write(
            "llm_call", ok=proc.returncode == 0, usage_reported=bool(usage), seconds=round(time.time() - t0, 3),
            input_tokens=int(usage.get("input_tokens") or 0) + int(usage.get("cache_read_input_tokens") or 0) + int(usage.get("cache_creation_input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
            total_tokens=sum(int(usage.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")),
            cache_read_tokens=int(usage.get("cache_read_input_tokens") or 0),
            cache_write_tokens=int(usage.get("cache_creation_input_tokens") or 0), reasoning_tokens=0,
            aggregate_of_turns=reply.get("num_turns"), reported_cost_usd=reply.get("total_cost_usd"),
        )
        workdir = os.path.realpath(spec["workdir"])
        runs = [e for e in events.read() if e.get("type") == "lammps_run" and e.get("cwd")
                and os.path.realpath(e["cwd"]) == workdir]            # the main runs, not diagnostic ones elsewhere
        last_rc = runs[-1].get("returncode") if runs else None
        ok = proc.returncode == 0 and not reply.get("is_error") and last_rc == 0
        result.update(status="completed" if ok else ("lammps_failed" if proc.returncode == 0 and not reply.get("is_error") else "worker_error"),
                      final_returncode=last_rc, cc_returncode=proc.returncode, num_turns=reply.get("num_turns"),
                      reported_cost_usd=reply.get("total_cost_usd"),
                      error=None if proc.returncode == 0 else (proc.stderr or "")[-2000:])
    except Exception as exc:  # noqa: BLE001
        result.update(error=f"{type(exc).__name__}: {exc}"[:2000])
    result["seconds"] = round(time.time() - t0, 3)
    events.write("agent_end", status=result["status"], seconds=result["seconds"])
    send_result("result", result=result)
    return 0 if result["status"] != "worker_error" else 1


if __name__ == "__main__":
    sys.exit(main())
