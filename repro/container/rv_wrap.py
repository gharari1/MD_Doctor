"""Run or pin one of the rewrite-first arms (tools/rvlc, tools/rvG1, tools/rvD2) in the container, where there is no
macOS kernel sandbox. The arms' files are used byte for byte as committed; this wrapper changes two things in the
process that imports them, and nothing on disk:

1. harness.settings.Settings.from_overrides gets kernel_sandbox=False unless a caller sets it, so the arm's own pin
   (compute_pin) hashes the settings run_task uses with --no-kernel-sandbox;
2. the arm's run_task_argv gets --no-kernel-sandbox appended, which the arms do not pass on themselves (their
   READMEs say so: they were built for the Mac).

    python rv_wrap.py pin  <rvlc|rvG1|rvD2> --model M.json      -> H_CONFIG=..., H_HOOK=..., H_ARM=...
    python rv_wrap.py run  <rvlc|rvG1|rvD2> <run_<arm>.py arguments>

Run from a project root (cwd) whose src/ is the arm's tree of record: 71c4cee06 for rvlc and rvG1 (hook
2af3c1910953), 1f39d7254 for rvD2 (hook 5617f5f7f9b0). The kit's driver picks the root.
"""
from __future__ import annotations

import argparse
import importlib
import os
import sys

ARMS = {"rvlc": "run_rvlc", "rvG1": "run_rvG1", "rvD2": "run_rvD2"}


def patch(arm: str):
    sys.path.insert(0, os.getcwd())
    import harness.settings as hs

    orig = hs.Settings.from_overrides.__func__

    def from_overrides(cls, **overrides):
        overrides.setdefault("kernel_sandbox", False)
        return orig(cls, **overrides)

    hs.Settings.from_overrides = classmethod(from_overrides)
    mod = importlib.import_module(f"tools.{arm}.{ARMS[arm]}")
    argv_orig = mod.run_task_argv

    def run_task_argv(a):
        out = argv_orig(a)
        return out if "--no-kernel-sandbox" in out else out + ["--no-kernel-sandbox"]

    mod.run_task_argv = run_task_argv
    return mod


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2 or argv[0] not in ("pin", "run") or argv[1] not in ARMS:
        print(__doc__, file=sys.stderr)
        return 2
    what, arm, rest = argv[0], argv[1], argv[2:]
    mod = patch(arm)
    if what == "run":
        return mod.main(rest)
    ap = argparse.ArgumentParser(prog=f"rv_wrap.py pin {arm}")
    ap.add_argument("--model", required=True)
    ap.add_argument("--task", default="harness/toy/tasks/toy_lj_temperature")
    a = ap.parse_args(rest)
    for k in ("run_budget", "max_revisions", "lammps_timeout", "task_timeout", "mpi_procs"):
        setattr(a, k, None)
    if arm == "rvD2":   # the setting of record: overlap 1 on, early diagnostic off (the runner's default)
        a.no_overlap, a.early_diagnostic, a.no_early_diagnostic = False, False, False
    pin = mod.compute_pin(a)
    print(f"H_CONFIG={pin['config_hash']}")
    print(f"H_HOOK={pin['hook_source_hash']}")
    print(f"H_ARM={pin['hash']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
