#!/usr/bin/env python3
"""LAMMPS guard: stands in for `mpirun`, `mpiexec`, `lmp` and `lmp_mpi` during a harness run.

Each run has its own `bin/` directory (made by harness.sandbox.make_guard_bin) holding links to this file and a
`guard.json` with the run's settings. `bin/` is first on the agent's PATH and is read-only inside the kernel
sandbox, so the settings come from a file the agent cannot change, not from its environment. LammpsAgent's
`mpirun_cmd` is `bin/mpirun` and its `lammps_cmd` is `lmp`.

Every invocation is a counted, timed LAMMPS run, however the script is given (`-in file`, `-i file`, or on stdin),
except information-only calls (`lmp -h`, `mpirun --version` and the like), which pass straight through. For each
run the guard

  * refuses it when the run budget is used up (exit status 125, with a message). The budget counts
    `lammps_run_start` events, written under a lock before the run begins, so a run killed before it ends still
    counts and two simultaneous launches cannot share the last run;
  * kills it at the wall-clock limit (exit status 124, with a message);
  * records one `lammps_run` event in the run's append-only event log;
  * keeps a copy of the input script (or of the stdin script) and of the log under lammps_runs/NN/.

A launch through `mpirun`/`mpiexec` runs the real MPI launcher with the real `lmp` substituted for the names
`lmp`/`lmp_mpi`, so the ranks never reach this shim and are not counted again. It also picks a free loopback port
for MPI's PMIx server from the pool the sandbox allows (two launches seconds apart cannot reuse one port).
Standard library only.
"""
import hashlib
import json
import os
import random
import shutil
import signal
import socket
import subprocess
import sys
import time

INFO_FLAGS = {"-h", "-help", "--help", "-V", "--version"}
LMP_NAMES = {"lmp", "lmp_mpi"}


def load_config():
    here = os.path.dirname(os.path.abspath(sys.argv[0]))      # the run's bin/, not where the link points
    path = os.path.join(here, "guard.json")
    try:
        with open(path) as f:
            return json.load(f)
    except OSError:
        sys.stderr.write(f"mddr guard: no guard.json beside {sys.argv[0]}; this command only works inside a harness run\n")
        sys.exit(127)


def event(cfg, kind, **data):
    line = "\n" + json.dumps({"type": kind, "time": round(time.time(), 3), **data}) + "\n"     # newline first: see events.py
    fd = os.open(cfg["events_file"], os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line.encode())
    finally:
        os.close(fd)


def count_starts(cfg):
    """LAMMPS runs started so far: `lammps_run_start` lines in the run's event log. The log is append-only and
    cannot be moved or replaced inside the sandbox (R1 re-check, finding 2), so this count can only grow."""
    try:
        with open(cfg["events_file"]) as f:
            return sum(1 for line in f if '"type": "lammps_run_start"' in line)
    except OSError:
        return 0


def reserve_run(cfg, name, args):
    """Check the budget and record the start in one step, under an exclusive lock on the event log, so two
    launches at the same moment cannot both take the last run. Returns the run's number, or None when refused."""
    import fcntl

    fd = os.open(cfg["events_file"], os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        budget = int(cfg.get("run_budget") or 0)
        used = count_starts(cfg)
        if budget and used >= budget:
            line = {"type": "lammps_run_refused", "time": round(time.time(), 3), "argv": [name, *args],
                    "cwd": os.getcwd(), "budget": budget}
            os.write(fd, ("\n" + json.dumps(line) + "\n").encode())
            return None
        n = used + 1
        line = {"type": "lammps_run_start", "time": round(time.time(), 3), "n": n, "argv": [name, *args], "cwd": os.getcwd()}
        os.write(fd, ("\n" + json.dumps(line) + "\n").encode())
        return n
    finally:
        os.close(fd)                     # closing the descriptor releases the lock


def input_file(args):
    for flag in ("-in", "-i"):
        if flag in args:
            i = args.index(flag)
            if i + 1 < len(args):
                return args[i + 1]
    return None


def pick_pmix_port(lo, hi):
    ports = list(range(lo, hi))
    random.shuffle(ports)
    for port in ports:
        s = socket.socket()
        try:
            s.bind(("0.0.0.0", port))           # the same test PMIx's own bind makes (no SO_REUSEADDR)
            return port
        except OSError:
            continue
        finally:
            s.close()
    return None


def main():
    cfg = load_config()
    name = os.path.basename(sys.argv[0])
    args = sys.argv[1:]
    launcher = name.startswith("mpi")
    real = cfg["real_mpirun"] if launcher else cfg["real_lmp"]
    if args and all(a in INFO_FLAGS for a in args):
        os.execv(real, [real, *args])             # information only (lmp -h, mpirun --version): not a simulation

    n = reserve_run(cfg, name, args)
    if n is None:
        budget = int(cfg.get("run_budget") or 0)
        sys.stderr.write(f"ERROR: the LAMMPS run budget for this task ({budget} runs) is used up; this run was not started.\n")
        return 125

    timeout = float(cfg.get("lammps_timeout_s") or 0) or None
    snap = os.path.join(cfg["runs_dir"], f"{n:02d}")
    os.makedirs(snap, exist_ok=True)
    script = input_file(args)
    stdin_data = None
    digest = None
    if script and os.path.isfile(script):
        with open(script, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        shutil.copy2(script, os.path.join(snap, os.path.basename(script)))
    elif script is None and not sys.stdin.isatty():
        stdin_data = sys.stdin.buffer.read()      # a script on stdin: keep a copy, then hand it on
        digest = hashlib.sha256(stdin_data).hexdigest()
        with open(os.path.join(snap, "stdin.lammps"), "wb") as f:
            f.write(stdin_data)

    env = dict(os.environ)
    cmd = [real, *args]
    port = None
    if launcher:
        cmd = [real, *[cfg["real_lmp"] if a in LMP_NAMES or (os.path.basename(a) in LMP_NAMES and os.path.dirname(os.path.abspath(a)) == os.path.dirname(os.path.abspath(sys.argv[0]))) else a for a in args]]
        lo, hi = cfg.get("pmix_ports") or (None, None)
        if lo:
            port = pick_pmix_port(lo, hi)
            if port:
                env["PMIX_MCA_ptl_tcp_ipv4_port"] = str(port)
        env.update(cfg.get("mpi_env") or {})

    t0 = time.time()
    child = subprocess.Popen(cmd, env=env, start_new_session=True,      # own process group: killable as one
                             stdin=subprocess.PIPE if stdin_data is not None else None)
    if stdin_data is not None:
        try:
            child.stdin.write(stdin_data)
            child.stdin.close()
        except BrokenPipeError:
            pass
    with open(cfg["pgid_file"], "w") as f:
        f.write(str(child.pid))

    def kill_group(sig):
        try:
            os.killpg(child.pid, sig)
        except ProcessLookupError:
            pass

    def record(returncode, timed_out, interrupted):
        if os.path.exists(cfg["pgid_file"]):
            os.remove(cfg["pgid_file"])
        log = os.path.join(os.getcwd(), "log.lammps")
        if os.path.isfile(log) and os.path.getmtime(log) >= t0 - 1:
            shutil.copy2(log, os.path.join(snap, "log.lammps"))
        event(cfg, "lammps_run", n=n, argv=[name, *args], cwd=os.getcwd(), returncode=returncode,
              seconds=round(time.time() - t0, 3), timed_out=timed_out, interrupted=interrupted,
              input_sha256=digest, script_on_stdin=stdin_data is not None, pmix_port=port)

    def on_signal(signum, _frame):       # the harness is stopping the task: take LAMMPS down with us
        kill_group(signal.SIGTERM)
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            kill_group(signal.SIGKILL)
        record(None, False, True)
        sys.exit(128 + signum)

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    timed_out = False
    try:
        rc = child.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        kill_group(signal.SIGTERM)
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            kill_group(signal.SIGKILL)
            child.wait()
        rc = 124
        sys.stderr.write(
            f"ERROR: this LAMMPS run exceeded the wall-clock limit of {timeout:.0f} s and was stopped. "
            "The simulation must finish within that limit.\n"
        )
    record(rc, timed_out, False)
    return rc


if __name__ == "__main__":
    sys.exit(main())
