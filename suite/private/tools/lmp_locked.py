#!/usr/bin/env python3
"""Stand-in for `mpirun` that runs one LAMMPS job at a time, with a wall-clock limit.

    lmp_locked.py -np 4 lmp -in in.lammps

Used by the suite builder's own tools (the harvest driver, calibration runs) so that two LAMMPS jobs never share
the Mac: every launch takes the same file lock first. It then calls the real `mpirun` of the mddr environment with
the arguments it was given. On timeout it kills the process group and exits 124.

Environment:
    SUITE_LMP_TIMEOUT   seconds per run (default 600)
    SUITE_LMP_LOG       optional: a JSON-lines file; one record per launch (cwd, seconds, return code)
"""
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
LOCK = HERE.parents[1] / "_work" / ".lmp.lock"       # the same file as suitelib.LOCK
PREFIX = Path(os.environ.get("MDDR_ENV_PREFIX", Path.home() / "miniconda3" / "envs" / "mddr"))


def main() -> int:
    timeout = float(os.environ.get("SUITE_LMP_TIMEOUT", "600"))
    env = dict(os.environ)
    env["PATH"] = f"{PREFIX / 'bin'}{os.pathsep}{env.get('PATH', '')}"
    env.setdefault("OMP_NUM_THREADS", "1")
    env.setdefault("LAMMPS_POTENTIALS", str(PROJECT / "env" / "lammps-src" / "potentials"))
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        t0 = time.time()
        proc = subprocess.Popen([str(PREFIX / "bin" / "mpirun"), *sys.argv[1:]], env=env, start_new_session=True)
        try:
            rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            print(f"lmp_locked: LAMMPS killed after {timeout:.0f} s", file=sys.stderr)
            rc = 124
        seconds = round(time.time() - t0, 2)
    log = os.environ.get("SUITE_LMP_LOG")
    if log:
        with open(log, "a") as f:
            f.write(json.dumps({"cwd": os.getcwd(), "argv": sys.argv[1:], "seconds": seconds, "returncode": rc}) + "\n")
    return rc


if __name__ == "__main__":
    sys.exit(main())
