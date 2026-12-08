"""Arm RVD2's runner: harness.run_task, unchanged, for arm D2, with RVD2's agent process.

    python -m tools.rvD2.run_rvD2 --task <task dir> --out <run dir> --model harness/models/<model>.json \
        --expect-config-hash "$H_CONFIG" --expect-hook-hash "$H_D2" --expect-rvd2-hash "$H_RVD2" --require-clean

Run it from the project root (project_md_dr/) with the mddr environment's Python, from `env -i`, exactly as
run_task (the model key in the model file's api_key_env; run_task takes it and restarts itself once, and so this
runner with it). `python -m tools.rvD2.pin --model ...` prints the three pins.

Everything is harness.run_task.main, called with `--arm D2`: the key handling, the box, the guard, the kernel
sandbox and its policy, the hook (D2's, md_doctor.hooks:get_hook, and its hash), the report socket, the sweeps, the
event summary, the hook's diagnosis, the reporting step, answer.json and the manifest. Two things differ, both made
here, around run_task and outside harness/:

  1. the agent process is `python -P -m mddr_rvD2.worker` instead of `-m harness.worker` (run_task's one Popen),
     and mddr_rvD2 is a copy of this package's in-run files (IN_RUN_FILES) placed in the run's import folder
     <run dir>/pylib/ beside the harness link, made by run_task (read-only inside the sandbox; the policy is not
     changed). The copies are checked against the source before the agent starts;
  2. after run_task has written manifest.json: `config_label` "RVD2", an `rvd2` block (the pin H_RVD2 and its
     parts, the agent process that ran, the copies' hashes, whether this arm's files changed during the run), and
     `command`, the command that was actually run (run_task's own, `-m harness.run_task --arm D2 ...`, is kept in
     rvd2.run_task_command).

`arm` is "D2" in the manifest and in answer.json, so suite/score.py (mddr.score/8, unchanged) treats the run as
D2's; config_label, rvd2 and agent_config.class ("PrecheckThenVerifyAgent") say which arm it was, and the event log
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

from . import (ARM_FOR_HARNESS, CONFIG_LABEL, EARLY_DIAGNOSTIC_ENV, HERE, IN_RUN_FILES, OVERLAP_ENV, PACKAGE_IN_RUN,
               files_sha256, rvD2_pin)

WORKER_MODULE = f"{PACKAGE_IN_RUN}.worker"
HARNESS_WORKER = "harness.worker"
RUN_TASK_OPTIONS = ("seed", "run_budget", "max_revisions", "lammps_timeout", "task_timeout", "mpi_procs",
                    "sandbox_root", "expect_config_hash", "expect_hook_hash")


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="python -m tools.rvD2.run_rvD2", description=__doc__.split("\n\n")[0])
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
    ap.add_argument("--expect-hook-hash", help="passed to run_task: the D2 hook's hook_source_hash")
    ap.add_argument("--expect-rvd2-hash", help="refuse to start unless the arm's pin (H_RVD2) is this")
    add_overlap_options(ap)
    ap.add_argument("--require-clean", action="store_true",
                    help="passed to run_task (harness/, src/, env/), and refuse when tools/rvD2/ has uncommitted changes")
    return ap.parse_args(argv)


def add_overlap_options(ap) -> None:
    """The three settings, each with its own pin. The default is the middle one: the statement request is made while
    the script is written, and the diagnostic run is made where D1 makes it."""
    ap.add_argument("--no-overlap", action="store_true",
                    help="no overlap: the statement request is made in the step before the run, as D1 would make it")
    ap.add_argument("--no-early-diagnostic", action="store_true",
                    help="the statement request early, the diagnostic run where D1 makes it. This is the default; the "
                         "option names it")
    ap.add_argument("--early-diagnostic", action="store_true",
                    help="both overlaps: also make the diagnostic run D1 will ask for beside the first LAMMPS run")


def overlap_setting(a) -> tuple[bool, bool]:
    """(the statement request early, the diagnostic run early), from the options; SystemExit when they contradict."""
    if a.early_diagnostic and (a.no_overlap or a.no_early_diagnostic):
        raise SystemExit("--early-diagnostic cannot be combined with --no-overlap or --no-early-diagnostic")
    overlap = not a.no_overlap
    return overlap, overlap and bool(a.early_diagnostic)


def run_task_argv(a) -> list[str]:
    out = ["--arm", ARM_FOR_HARNESS, "--task", a.task, "--out", a.out, "--model", a.model]
    for name in RUN_TASK_OPTIONS:
        v = getattr(a, name)
        if v is not None:
            out += ["--" + name.replace("_", "-"), str(v)]
    out += ["--force"] if a.force else []
    out += ["--require-clean"] if a.require_clean else []
    return out


def tools_rvD2_dirty() -> bool:
    try:
        out = subprocess.run(["git", "-C", str(PROJECT_ROOT), "status", "--porcelain", "--", "tools/rvD2"],
                             capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return True
    return bool(out.strip())


def compute_pin(a) -> dict:
    """H_RVD2 as run_task will see the run: its config_hash (same settings, model view and versions) and the D2
    hook's hash."""
    settings = Settings.from_overrides(run_budget=a.run_budget, max_revisions=a.max_revisions,
                                       lammps_timeout_s=a.lammps_timeout, task_timeout_s=a.task_timeout,
                                       mpi_procs=a.mpi_procs)
    cfg = load_model_config(a.model)
    h = config_hash(settings, public_view(cfg), tool_versions(rt.env_prefix()))
    hsrc = rt.hook_source(hook_spec_for(ARM_FOR_HARNESS), Path(a.task).resolve())
    overlap, early = overlap_setting(a)
    return rvD2_pin(h, (hsrc or {}).get("hash"), overlap=overlap, early_diagnostic=early)


class _SubprocessForRunTask:
    """harness.run_task's `subprocess`: the module itself, except that run_task's one Popen, the agent process,
    starts mddr_rvD2.worker instead of harness.worker. Anything else is refused."""

    def __init__(self):
        self.started: list[list[str]] = []

    def __getattr__(self, name):
        return getattr(subprocess, name)

    def Popen(self, cmd, *args, **kwargs):  # noqa: N802 - subprocess's name
        cmd = list(cmd)
        at = [i for i in range(len(cmd) - 1) if cmd[i] == "-m" and cmd[i + 1] == HARNESS_WORKER]
        if len(at) != 1 or self.started:
            raise RuntimeError(f"run_rvD2: unexpected process start from run_task: {cmd[:8]}")
        cmd[at[0] + 1] = WORKER_MODULE
        self.started.append(cmd)
        return subprocess.Popen(cmd, *args, **kwargs)


def install_in_run(lib: Path) -> dict:
    """Copy the in-run files into <run dir>/pylib/mddr_rvD2/ and check the copies against the source."""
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
        raise RuntimeError("run_rvD2: the copies of the in-run files differ from tools/rvD2/")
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
            print(f"run_rvD2: {e}", file=sys.stderr)
            return 1
        if a.expect_rvd2_hash and a.expect_rvd2_hash != pin["hash"]:
            print(f"run_rvD2: the RVD2 pin is {pin['hash']}, not the expected {a.expect_rvd2_hash}; not started",
                  file=sys.stderr)
            return 1
        if a.require_clean and tools_rvD2_dirty():
            print("run_rvD2: tools/rvD2/ has uncommitted changes (--require-clean); not started", file=sys.stderr)
            return 1

    overlap_on, early_on = overlap_setting(a)
    proxy = _SubprocessForRunTask()
    installed: dict = {}
    original_env = rt.agent_environment

    def agent_environment(box, out_dir, *args, **kwargs):
        env = original_env(box, out_dir, *args, **kwargs)
        if Path(out_dir).resolve() == out:            # the agent's environment, not the reporting step's
            env[OVERLAP_ENV] = "1" if overlap_on else "0"
            env[EARLY_DIAGNOSTIC_ENV] = "1" if early_on else "0"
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
    m["rvd2"] = {
        "pin_hash": pin["hash"],
        "pin": pin,
        "about": "arm RVD2: B0's rewrite (upstream LammpsAgent._author), then D1 vG1's script checks and correction "
                 "before the first LAMMPS run (the D2 hook's precheck), then D1 vG1's verify after each run that "
                 "exits 0; run through harness.run_task as arm D2",
        "status": "D2 on RVG1: category-guided checks (vG1), in-sample (designed after the test results), unreviewed, "
                  "description only; compared with RVG1 batches run earlier (a cross-batch comparison)",
        "arm_for_harness": ARM_FOR_HARNESS,
        "overlap": overlap_on,
        "early_diagnostic": early_on,
        "agent_process": proxy.started[0][proxy.started[0].index("-m"):][:2] if proxy.started else None,
        "agent_class": (m.get("agent_config") or {}).get("class"),
        "in_run_files_sha256": installed,
        "in_run_files_match_pin": installed == in_run,
        "config_hash_matches_pin": m.get("config_hash") == pin["config_hash"],
        "hook_source_hash_matches_pin": m.get("hook_source_hash") == pin["hook_source_hash"],
        "files_changed_during_run": files_end != pin["files_sha256"],
        "dirty_tools_rvD2": tools_rvD2_dirty(),
        "run_task_command": m.get("command"),
    }
    m["command"] = [sys.executable, "-m", "tools.rvD2.run_rvD2", *argv]
    manifest_path.write_text(json.dumps(m, indent=2, default=str) + "\n")
    print(f"run_rvD2: config_label {CONFIG_LABEL}, H_RVD2 {pin['hash'][:12]}, agent "
          f"{m['rvd2']['agent_class']}, process {' '.join(m['rvd2']['agent_process'] or ['?'])}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
