"""Rerun the files a run submitted, in a clean sandbox, and report the metric again.

    python -m harness.rerun --run <run dir> [--keep <dir>]

This is the second half of the plan's repair criterion ("rerunning the files the agent submitted reproduces the
reported value"). It takes <run dir>/final/ (the final in.lammps, analyze.py and support files), runs LAMMPS on
them once with the run's own settings (MPI processes, wall-clock limit, kernel sandbox) and then `python
analyze.py`, exactly as the harness's reporting step does. No model is involved. It prints one JSON object:

    {"task_id", "arm", "reported": <value in answer.json>, "rerun": <value now>, "abs_diff", "rel_diff",
     "lammps_returncode", "lammps_seconds", "analysis_status"}

Deciding whether the two values agree (and against which tolerance) is the scorer's job, not this module's.
Exit status 0 when LAMMPS exited 0 and the analysis produced a value.
"""
from __future__ import annotations

import argparse
import json
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .records import copy_tree_plain
from .report import run_analysis
from .sandbox import (SweepError, agent_environment, box_identity, env_prefix, kernel_sandbox_available, make_guard_bin,
                      make_sandbox, policy, profile_text, sbcheck_available, stop_sandbox_members, wrap_command)
from .settings import Settings
from .task import SCRIPT_NAME


def rerun(run_dir: Path, keep: Path | None = None) -> dict:
    run_dir = Path(run_dir).resolve()
    final = run_dir / "final"
    manifest = json.loads((run_dir / "manifest.json").read_text())
    answer = json.loads((final / "answer.json").read_text())
    s = {**Settings().as_dict(), **manifest.get("settings", {})}
    box = make_sandbox(f"rerun__{manifest['run_id']}__{secrets.token_hex(3)}")     # two reruns at once: two boxes
    box_id = box_identity(box)
    work = box / "work"
    for p in final.rglob("*"):
        if p.is_file() and p.name != "answer.json":
            (work / p.relative_to(final)).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, work / p.relative_to(final))
    scratch_out = box / "out"
    (scratch_out / "lammps_runs").mkdir(parents=True)        # the rerun's "run directory", read-only but this folder
    make_guard_bin(scratch_out, dict(s, run_budget=1))
    wrap = []
    sandboxed = bool(s.get("kernel_sandbox") and kernel_sandbox_available())
    if sandboxed and not sbcheck_available():
        shutil.rmtree(box, ignore_errors=True)
        raise SystemExit("harness.rerun: env/sbcheck/sbsweep is missing; build it with `bash env/sbcheck/build.sh`")
    if sandboxed:
        profile = scratch_out / "sandbox.sb"
        profile.write_text(profile_text(policy(scratch_out, box, final, None)))
        wrap = wrap_command(profile)
    env = agent_environment(box, scratch_out, s)
    prefix = env_prefix()
    result = {"task_id": manifest["task_id"], "arm": manifest["arm"], "run_id": manifest["run_id"],
              "reported": answer["metric"]["value"], "rerun": None, "abs_diff": None, "rel_diff": None,
              "lammps_returncode": None, "lammps_seconds": None, "analysis_status": None}
    if (work / SCRIPT_NAME).is_file():
        t0 = time.time()
        # its own session, like the run's reporting step (R1 re-check 2, finding 3): the scorer's process group,
        # and whatever started it, stays out of reach of the rerun's processes
        proc = subprocess.run([*wrap, str(scratch_out / "bin" / "mpirun"), "-np", str(s["mpi_procs"]), "lmp",
                               "-in", SCRIPT_NAME],
                              cwd=work, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              start_new_session=True)
        result.update(lammps_returncode=proc.returncode, lammps_seconds=round(time.time() - t0, 3))
        if proc.returncode == 0:
            analysis = run_analysis(work, str(prefix / "bin" / "python"), s["analysis_timeout_s"],
                                    expected_metric=answer["metric"]["name"], wrap=wrap, env=env)
            result.update(rerun=analysis["value"], analysis_status=analysis["status"])
    if result["rerun"] is not None and result["reported"] is not None:
        result["abs_diff"] = abs(result["rerun"] - result["reported"])
        result["rel_diff"] = result["abs_diff"] / abs(result["reported"]) if result["reported"] else None
    if sandboxed:              # anything the rerun's LAMMPS or analyze.py left running (finding 2); fail closed
        try:
            result["processes_stopped"] = len(stop_sandbox_members(box, box_id)["stopped"])
        except SweepError as e:
            result["sweep_error"] = str(e)[:500]
    if keep:
        keep = Path(keep)
        if keep.exists():
            shutil.rmtree(keep)
        copy_tree_plain(work, keep)
    shutil.rmtree(box, ignore_errors=True)
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m harness.rerun", description=__doc__.split("\n\n")[0])
    ap.add_argument("--run", required=True, help="a run directory written by harness.run_task")
    ap.add_argument("--keep", help="copy the rerun's working directory here")
    args = ap.parse_args(argv)
    result = rerun(Path(args.run), Path(args.keep) if args.keep else None)
    print(json.dumps(result, indent=2))
    if result.get("sweep_error"):
        print(f"harness.rerun: the end-of-run sweep failed: {result['sweep_error']}", file=sys.stderr)
        return 1
    return 0 if result["lammps_returncode"] == 0 and result["rerun"] is not None else 1


if __name__ == "__main__":
    sys.exit(main())
