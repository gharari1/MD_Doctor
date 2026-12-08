"""Arm RVLC's runner: harness.run_task, unchanged, for arm B2, with RVLC's agent process.

    python -m tools.rvlc.run_rvlc --task <task dir> --out <run dir> --model harness/models/<model>.json \
        --expect-config-hash "$H_CONFIG" --expect-hook-hash "$H_B2" --expect-rvlc-hash "$H_RVLC" --require-clean

Run it from the project root (project_md_dr/) with the mddr environment's Python, from `env -i`, exactly as
run_task (the model key in the model file's api_key_env; run_task takes it and restarts itself once, and so this
runner with it). `python -m tools.rvlc.pin --model ...` prints the three pins.

Everything is harness.run_task.main, called with `--arm B2`: the key handling, the box, the guard, the kernel
sandbox and its policy, the hook (B2's, md_doctor.hooks:get_hook, and its hash), the report socket, the sweeps, the
event summary, the hook's diagnosis, the reporting step, answer.json and the manifest. Two things differ, both made
here, around run_task and outside harness/:

  1. the agent process is `python -P -m mddr_rvlc.worker` instead of `-m harness.worker` (run_task's one Popen),
     and mddr_rvlc is a copy of this package's in-run files (IN_RUN_FILES) placed in the run's import folder
     <run dir>/pylib/ beside the harness link, made by run_task (read-only inside the sandbox; the policy is not
     changed). The copies are checked against the source before the agent starts;
  2. after run_task has written manifest.json: `config_label` "RVLC", an `rvlc` block (the pin H_RVLC and its
     parts, the agent process that ran, the copies' hashes, whether this arm's files changed during the run), and
     `command`, the command that was actually run (run_task's own, `-m harness.run_task --arm B2 ...`, is kept in
     rvlc.run_task_command).

`arm` stays "B2" in the manifest and in answer.json, so suite/score.py (mddr.score/8, unchanged) treats the run as
B2's; config_label, rvlc and agent_config.class ("RewriteThenVerifyAgent") say which arm it was, and the event log
starts with an `arm_variant` line. Exit status as run_task's; 1 also when this runner refuses to start.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import harness.run_task as rt
from harness.hook import hook_spec_for
from harness.model import ModelConfigError, load_model_config, public_view
from harness.settings import PROJECT_ROOT, Settings, config_hash, tool_versions

from . import (ARM_FOR_HARNESS, CONFIG_LABEL, HERE, IN_RUN_FILES, PACKAGE_IN_RUN, files_sha256, rvlc_pin)

WORKER_MODULE = f"{PACKAGE_IN_RUN}.worker"
HARNESS_WORKER = "harness.worker"
RUN_TASK_OPTIONS = ("seed", "run_budget", "max_revisions", "lammps_timeout", "task_timeout", "mpi_procs",
                    "sandbox_root", "expect_config_hash", "expect_hook_hash")


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="python -m tools.rvlc.run_rvlc", description=__doc__.split("\n\n")[0])
    ap.add_argument("--task", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", required=True, help="a model configuration of the harness (harness/models/*.json)")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--run-budget", type=int)
    ap.add_argument("--max-revisions", type=int)
    ap.add_argument("--lammps-timeout", type=int)
    ap.add_argument("--task-timeout", type=int)
    ap.add_argument("--mpi-procs", type=int)
    ap.add_argument("--sandbox-root")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--expect-config-hash", help="passed to run_task: the harness's config_hash")
    ap.add_argument("--expect-hook-hash", help="passed to run_task: B2's hook_source_hash")
    ap.add_argument("--expect-rvlc-hash", help="refuse to start unless the arm's pin (H_RVLC) is this")
    ap.add_argument("--require-clean", action="store_true",
                    help="passed to run_task (harness/, src/, env/), and refuse when tools/rvlc/ has uncommitted changes")
    return ap.parse_args(argv)


def run_task_argv(a) -> list[str]:
    out = ["--arm", ARM_FOR_HARNESS, "--task", a.task, "--out", a.out, "--model", a.model]
    for name in RUN_TASK_OPTIONS:
        v = getattr(a, name)
        if v is not None:
            out += ["--" + name.replace("_", "-"), str(v)]
    out += ["--force"] if a.force else []
    out += ["--require-clean"] if a.require_clean else []
    return out


def tools_rvlc_dirty() -> bool:
    try:
        out = subprocess.run(["git", "-C", str(PROJECT_ROOT), "status", "--porcelain", "--", "tools/rvlc"],
                             capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return True
    return bool(out.strip())


def compute_pin(a) -> dict:
    """H_RVLC as run_task will see the run: its config_hash (same settings, model view and versions) and B2's
    hook hash."""
    settings = Settings.from_overrides(run_budget=a.run_budget, max_revisions=a.max_revisions,
                                       lammps_timeout_s=a.lammps_timeout, task_timeout_s=a.task_timeout,
                                       mpi_procs=a.mpi_procs)
    cfg = load_model_config(a.model)
    h = config_hash(settings, public_view(cfg), tool_versions(rt.env_prefix()))
    hsrc = rt.hook_source(hook_spec_for(ARM_FOR_HARNESS), Path(a.task).resolve())
    return rvlc_pin(h, (hsrc or {}).get("hash"))


class _SubprocessForRunTask:
    """harness.run_task's `subprocess`: the module itself, except that run_task's one Popen, the agent process,
    starts mddr_rvlc.worker instead of harness.worker. Anything else is refused."""

    def __init__(self):
        self.started: list[list[str]] = []

    def __getattr__(self, name):
        return getattr(subprocess, name)

    def Popen(self, cmd, *args, **kwargs):  # noqa: N802 - subprocess's name
        cmd = list(cmd)
        at = [i for i in range(len(cmd) - 1) if cmd[i] == "-m" and cmd[i + 1] == HARNESS_WORKER]
        if len(at) != 1 or self.started:
            raise RuntimeError(f"run_rvlc: unexpected process start from run_task: {cmd[:8]}")
        cmd[at[0] + 1] = WORKER_MODULE
        self.started.append(cmd)
        return subprocess.Popen(cmd, *args, **kwargs)


def install_in_run(lib: Path) -> dict:
    """Copy the in-run files into <run dir>/pylib/mddr_rvlc/ and check the copies against the source."""
    dest = lib / PACKAGE_IN_RUN
    if dest.is_symlink() or dest.is_file():
        dest.unlink()
    elif dest.exists():
        shutil.rmtree(dest)
    dest.mkdir()
    for name in IN_RUN_FILES:
        shutil.copyfile(HERE / name, dest / name)
    copied, source = files_sha256(dest, IN_RUN_FILES), files_sha256(HERE, IN_RUN_FILES)
    if copied != source:
        raise RuntimeError("run_rvlc: the copies of the in-run files differ from tools/rvlc/")
    return copied


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    a = parse_args(argv)
    out = Path(a.out).resolve()
    pin = None
    if os.environ.get(rt.KEY_FD_VAR):
        # run_task has restarted this process with the key on a pipe: check the pin now (before that, run_task only
        # loads the task and the model file and restarts)
        try:
            pin = compute_pin(a)
        except (ModelConfigError, FileNotFoundError, json.JSONDecodeError) as e:
            print(f"run_rvlc: {e}", file=sys.stderr)
            return 1
        if a.expect_rvlc_hash and a.expect_rvlc_hash != pin["hash"]:
            print(f"run_rvlc: the RVLC pin is {pin['hash']}, not the expected {a.expect_rvlc_hash}; not started",
                  file=sys.stderr)
            return 1
        if a.require_clean and tools_rvlc_dirty():
            print("run_rvlc: tools/rvlc/ has uncommitted changes (--require-clean); not started", file=sys.stderr)
            return 1

    proxy = _SubprocessForRunTask()
    installed: dict = {}
    original_env = rt.agent_environment

    def agent_environment(box, out_dir, *args, **kwargs):
        env = original_env(box, out_dir, *args, **kwargs)
        if Path(out_dir).resolve() == out:            # the agent's environment, not the reporting step's
            installed.update(install_in_run(Path(env["PYTHONPATH"].split(os.pathsep)[0])))
        return env

    rt.agent_environment = agent_environment
    rt.subprocess = proxy
    try:
        rc = rt.main(run_task_argv(a))
    finally:
        rt.agent_environment = original_env
        rt.subprocess = subprocess

    manifest_path = out / "manifest.json"
    if pin is None or not manifest_path.is_file():
        return rc
    m = json.loads(manifest_path.read_text())
    files_end = files_sha256()
    in_run = {n: pin["files_sha256"][n] for n in IN_RUN_FILES}
    m["config_label"] = CONFIG_LABEL
    m["rvlc"] = {
        "pin_hash": pin["hash"],
        "pin": pin,
        "about": "arm RVLC: B0's rewrite (upstream LammpsAgent._author), then B2's generic re-check (generic-recheck-b2) "
                 "after each LAMMPS run that exits 0, no MD Doctor checks; run through harness.run_task as arm B2 (so `arm` "
                 "reads B2 for the scorer)",
        "status": "in-sample (designed after the test results), unreviewed, description only: "
                  "never pooled with or differenced against other batches, nor across models",
        "arm_for_harness": ARM_FOR_HARNESS,
        "agent_process": proxy.started[0][proxy.started[0].index("-m"):][:2] if proxy.started else None,
        "agent_class": (m.get("agent_config") or {}).get("class"),
        "in_run_files_sha256": installed,
        "in_run_files_match_pin": installed == in_run,
        "config_hash_matches_pin": m.get("config_hash") == pin["config_hash"],
        "hook_source_hash_matches_pin": m.get("hook_source_hash") == pin["hook_source_hash"],
        "files_changed_during_run": files_end != pin["files_sha256"],
        "dirty_tools_rvlc": tools_rvlc_dirty(),
        "run_task_command": m.get("command"),
    }
    m["command"] = [sys.executable, "-m", "tools.rvlc.run_rvlc", *argv]
    manifest_path.write_text(json.dumps(m, indent=2, default=str) + "\n")
    print(f"run_rvlc: config_label {CONFIG_LABEL}, H_RVLC {pin['hash'][:12]}, agent "
          f"{m['rvlc']['agent_class']}, process {' '.join(m['rvlc']['agent_process'] or ['?'])}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
