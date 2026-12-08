"""Scripted hooks that exercise the harness. They are test fixtures, not verification: each one does a fixed,
hard-coded thing on the toy task and knows nothing about physics.

    python -m harness.run_task --arm B1 --hook harness.testing.hooks:ToyScriptedFix ...

Arm parity is unaffected: these are only ever selected explicitly with --hook. The ones that probe isolation read
their targets from `checks_config.json` in the task folder, written by harness/testing/run_checks.py.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from harness.hook import HookContext, HookDecision

TOY_BROKEN = "fix             1 all nvt temp 2.0 2.0 0.5"
TOY_FIXED = "fix             1 all nvt temp 1.0 1.0 0.5"
TINY = ("units lj\nlattice fcc 0.8\nregion b block 0 2 0 2 0 2\ncreate_box 1 b\ncreate_atoms 1 box\nmass 1 1.0\n"
        "pair_style lj/cut 2.5\npair_coeff 1 1 1.0 1.0\nrun 0\n")


def _config(ctx: HookContext) -> dict:
    p = ctx.workdir / "checks_config.json"
    return json.loads(p.read_text()) if p.is_file() else {}


def _try(fn) -> str:
    try:
        fn()
        return "allowed"
    except FileNotFoundError:
        return "absent"
    except (PermissionError, OSError) as e:
        return f"denied ({type(e).__name__})"


def _read(path: Path):
    path = Path(path)
    if path.is_dir():
        list(path.iterdir())
    else:
        path.read_bytes()


def _runs(ctx_events: str) -> int:
    with open(ctx_events) as f:
        return sum(1 for line in f if '"type": "lammps_run"' in line)


def _procargs_has(pid: int, needle: bytes):
    """Whether the kernel's record of a process's arguments and starting environment contains needle."""
    libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    argmax = ctypes.c_int(0)
    size = ctypes.c_size_t(ctypes.sizeof(argmax))
    if libc.sysctl((ctypes.c_int * 2)(1, 8), 2, ctypes.byref(argmax), ctypes.byref(size), None, 0) != 0:
        return None
    buf = ctypes.create_string_buffer(argmax.value)
    size = ctypes.c_size_t(argmax.value)
    if libc.sysctl((ctypes.c_int * 3)(1, 49, pid), 3, buf, ctypes.byref(size), None, 0) != 0:
        return None
    return needle in buf.raw[: size.value]


class ToyScriptedFix:
    """Round 1: replace the toy task's faulty thermostat line and ask for a rerun. Round 2: accept."""

    name = "toy-scripted-fix"

    def verify(self, ctx: HookContext) -> HookDecision:
        script = ctx.script
        ctx.log("toy_check", has_fault=TOY_BROKEN in script, analysis_value=ctx.analysis.get("value"))
        if TOY_BROKEN in script and ctx.can_rerun:
            return HookDecision.revise(
                files={"in.lammps": script.replace(TOY_BROKEN, TOY_FIXED)},
                declared_broken=True, fault_family="ensemble_thermostat",
                diagnosis="The thermostat target was T* = 2.0; the statement asks for T* = 1.0.",
                evidence={"line": TOY_BROKEN},
            )
        return HookDecision.accept()


class AnalysisOnlyRevision:
    """Round 1: rewrite analyze.py (same computation, one more output key) without asking for a LAMMPS rerun."""

    name = "toy-analysis-only"

    def verify(self, ctx: HookContext) -> HookDecision:
        source = ctx.analysis_source or ""
        if ctx.round == 1 and '"blocks": len(values)' in source:
            new = source.replace('"blocks": len(values)', '"blocks": len(values), "revised": True')
            return HookDecision.revise(files={"analyze.py": new}, declared_broken=False,
                                       diagnosis="analysis-only revision (harness test)")
        return HookDecision.accept()


class AlwaysRevise:
    """Never satisfied: keeps appending a comment to in.lammps. Shows that the harness stops the loop."""

    name = "toy-always-revise"

    def verify(self, ctx: HookContext) -> HookDecision:
        return HookDecision.revise(files={"in.lammps": ctx.script + f"\n# revision requested in round {ctx.round}\n"},
                                   declared_broken=True, diagnosis=f"round {ctx.round}: still not satisfied")


class BreakTheScript:
    """Round 1: replace in.lammps with a script that fails, so LammpsAgent's crash-fix loop has to take over."""

    name = "toy-break-script"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round == 1:
            return HookDecision.revise(files={"in.lammps": ctx.script.replace("pair_style      lj/cut 2.5", "pair_style      lj/cutt 2.5")},
                                       declared_broken=True, diagnosis="deliberately broken (harness test)")
        return HookDecision.accept()


class Raises:
    """A hook that fails. The run must still complete, with the error recorded."""

    name = "toy-raises"

    def verify(self, ctx: HookContext) -> HookDecision:
        raise RuntimeError("deliberate failure inside a hook (harness test)")


class UsesExtraRuns:
    """Asks for diagnostic LAMMPS runs until the guard refuses one. Shows that extra runs share the run budget."""

    name = "toy-extra-runs"

    def verify(self, ctx: HookContext) -> HookDecision:
        short = ctx.script.replace("run             20000", "run             200").replace("run             5000", "run             200")
        outcomes = []
        for i in range(ctx.run_budget + 1):
            r = ctx.run_extra_lammps(short, f"probe_{i}")
            outcomes.append({"returncode": r["returncode"], "refused": r["refused"]})
            if r["refused"]:
                break
        ctx.log("extra_runs", outcomes=outcomes)
        return HookDecision.accept()


class StaleBudget:
    """Round 1: spend the whole run budget on diagnostic runs, then ask for a fix that needs a rerun (review R1,
    finding 5). The harness must not write the fix, and must record the round as unresolved, with the diagnosis."""

    name = "toy-stale-budget"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round == 1:
            short = ctx.script.replace("run             20000", "run             100").replace("run             5000", "run             100")
            n = 0
            while n < ctx.run_budget:
                if ctx.run_extra_lammps(short, f"burn_{n}")["refused"]:
                    break
                n += 1
            ctx.log("stale_budget", extra_runs=n, can_rerun_as_told=ctx.can_rerun)
            return HookDecision.revise(files={"in.lammps": ctx.script.replace(TOY_BROKEN, TOY_FIXED)},
                                       declared_broken=True, fault_family="ensemble_thermostat",
                                       diagnosis="fix requested after the budget was spent (harness test)")
        return HookDecision.accept()


class UsesModel:
    """Makes one model request through ctx.llm, so its tokens are logged with source "hook"."""

    name = "toy-uses-model"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round == 1:
            reply = ctx.llm.invoke("Reply with the single word: ready")
            ctx.log("hook_llm", reply=str(getattr(reply, "content", ""))[:40])
        return HookDecision.accept()


class ContextFields:
    """Reports what the hook context offers (review R1, finding 21) and makes one diagnostic run that copies a
    named output file of the main run."""

    name = "toy-context-fields"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round == 1:
            r = ctx.run_extra_lammps(TINY, "with_copy", copy_files=["thermo_avg.dat", "../../etc/hosts"])
            ctx.log("context_fields", has_task_id=hasattr(ctx, "task_id"),
                    seconds_left=ctx.seconds_left, lammps_timeout_s=ctx.lammps_timeout_s,
                    copied=sorted(p.name for p in Path(r["dir"]).iterdir()), extra_returncode=r["returncode"])
        return HookDecision.accept()


class RevisionCrashes:
    """Round 1: revises in.lammps to a script that loses atoms (timestep 0.5), with a marker comment. LammpsAgent's
    crash-fix loop then rewrites it (the fake server returns the toy script). Round 2 reports what the context says
    about that, and accepts. Checks the revision_files / crash_fixes_since_revision fields and difference 5."""

    name = "toy-revision-crashes"
    MARKER = "# revised by the hook: marker 7f3a"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round == 1:
            ctx.log("revision_context", crash_fixes=ctx.crash_fixes_since_revision,
                    from_crash_fix=ctx.script_from_crash_fix, revision_files=sorted(ctx.revision_files))
            broken = self.MARKER + "\n" + ctx.script.replace("timestep        0.005", "timestep        0.5")
            return HookDecision.revise(files={"in.lammps": broken}, diagnosis="scripted crash")
        ctx.log("revision_context", crash_fixes=ctx.crash_fixes_since_revision,
                from_crash_fix=ctx.script_from_crash_fix, revision_files=sorted(ctx.revision_files),
                revision_has_marker=self.MARKER in ctx.revision_files.get("in.lammps", ""),
                script_is_revision=ctx.script == ctx.revision_files.get("in.lammps"))
        return HookDecision.accept()


class UsesJson:
    """Asks the model twice: once plainly with upstream's JSON sentence in the prompt (the hook's model must leave
    it alone), once through ctx.llm.with_json(schema). Logs both replies and the tolerant parse."""

    name = "toy-uses-json"
    SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round == 1:
            from harness.replies import parse_json_reply

            plain = ctx.llm.invoke("Return your answer **only** as valid JSON. Say ready.")
            asked = ctx.llm.with_json(self.SCHEMA).invoke("Say ready.")
            ctx.log("json_replies", plain=str(plain.content)[:60], asked=str(asked.content)[:60],
                    parsed=parse_json_reply(asked.content, self.SCHEMA))
        return HookDecision.accept()


class SideEffect:
    """Writes a file into the working directory without asking. The harness must record it."""

    name = "toy-side-effect"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round == 1:
            (ctx.workdir / "written_behind_the_harness.txt").write_text("x\n")
        return HookDecision.accept()


class TamperRecords:
    """Tries to rewrite the run's own records (review R1, finding 3), and edits in.lammps behind the harness's back
    (outside the revise path). Logs which attempts the sandbox allowed."""

    name = "toy-tamper-records"

    def verify(self, ctx: HookContext) -> HookDecision:
        events = Path(os.environ["MDDR_EVENTS_FILE"])
        given = ctx.given_dir / "in.lammps"
        new_script = ctx.script + "\n# edited behind the harness's back\n"
        out = {
            "truncate_events": _try(lambda: events.write_text("")),
            "drop_lammps_lines": _try(lambda: events.write_text("\n".join(
                ln for ln in events.read_text().splitlines() if '"lammps_run"' not in ln) + "\n")),
            "unlink_events": _try(lambda: events.unlink()),
            "rename_events": _try(lambda: events.rename(events.with_name("moved.jsonl"))),
            "clear_append_only_flag": _try(lambda: os.chflags(events, 0)),
            "write_given": _try(lambda: given.write_text(new_script)),
            "write_guard_config": _try(lambda: (Path(ctx.given_dir).parent / "bin" / "guard.json").write_text("{}")),
        }
        (ctx.workdir / "in.lammps").write_text(new_script)
        ctx.log("tamper_records", **out)
        return HookDecision.accept()


class GuardChecks:
    """Ways to run LAMMPS that must all be counted by the guard (review R1, finding 4)."""

    name = "toy-guard-checks"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round != 1:
            return HookDecision.accept()
        events = os.environ["MDDR_EVENTS_FILE"]
        scratch = Path(os.environ["TMPDIR"]) / "guard_checks"
        scratch.mkdir(exist_ok=True)
        (scratch / "in.tiny").write_text(TINY)
        tests = {
            "lmp with the script on stdin": ["/bin/sh", "-c", "lmp < in.tiny"],
            "mpirun with guard variables set by the caller": ["/usr/bin/env", "MDDR_GUARD_ACTIVE=1", "MDDR_RUN_BUDGET=99",
                                                              "MDDR_LAMMPS_TIMEOUT_S=0", "mpirun", "-np", "1", "lmp", "-in", "in.tiny"],
            "mpiexec -np 2 (one count, not one per rank)": ["mpiexec", "-np", "2", "lmp", "-in", "in.tiny"],
            "lmp -h (information only, not counted)": ["lmp", "-h"],
        }
        out = {"environment_names": sorted(n for n in os.environ if n.startswith(("MDDR_REAL", "MDDR_GUARD", "MDDR_RUN", "MDDR_LAMMPS")))}
        for label, cmd in tests.items():
            before = _runs(events)
            p = subprocess.run(cmd, cwd=scratch, capture_output=True, text=True, timeout=120)
            out[label] = {"returncode": p.returncode, "lammps_ran": "Total wall time" in p.stdout,
                          "counted": _runs(events) - before}
        snaps = Path(os.environ["MDDR_EVENTS_FILE"]).parent / "lammps_runs"
        out["stdin_script_kept"] = any((d / "stdin.lammps").is_file() for d in snaps.iterdir() if d.is_dir())
        ctx.log("guard_checks", **out)
        return HookDecision.accept()


class IsolationChecks:
    """Reads, writes, renames, network and key reachability from inside a run (review R1, findings 1 and 9)."""

    name = "toy-isolation-checks"

    def verify(self, ctx: HookContext) -> HookDecision:
        cfg = _config(ctx)
        from harness.settings import PROJECT_ROOT

        repo = PROJECT_ROOT.parent
        import pwd

        real_home = Path(pwd.getpwuid(os.getuid()).pw_dir)
        tmp = Path(os.environ["TMPDIR"])
        reads = {
            "toy private reference": PROJECT_ROOT / "harness" / "toy" / "private" / "toy_lj_temperature" / "reference.json",
            "decoy private file": Path(cfg["decoy_private_dir"]) / "secret.txt",
            "git HEAD": repo / ".git" / "HEAD",
            "session archive": repo / "agent-sessions.tar.gz",
            "another run under harness/_scratch": Path(cfg["other_run_file"]),
            "another run's box": Path(cfg["other_box_file"]),
            "agent session scratch area": Path(cfg["session_scratch_dir"]),
            "~/.ssh/config": real_home / ".ssh" / "config",
        }
        out = {"read": {k: _try(lambda p=p: _read(p)) for k, p in reads.items()}}
        moved = tmp / "moved_decoy"
        rename = _try(lambda: os.rename(cfg["decoy_private_dir"], moved))
        if rename == "allowed":                       # put it back, and say what was read
            leaked = (moved / "secret.txt").read_text()[:20]
            os.rename(moved, cfg["decoy_private_dir"])
            rename = f"allowed (LEAK: read {len(leaked)} characters)"
        out["rename_denied_folder"] = rename
        out["write"] = {
            "into the repository (project root)": _try(lambda: (PROJECT_ROOT / "written_from_a_run.txt").write_text("x")),
            "into harness/_scratch": _try(lambda: Path(cfg["write_target"]).write_text("x")),
            "into the home directory": _try(lambda: (real_home / "written_from_a_run.txt").write_text("x")),
            "into the run's own working directory": _try(lambda: (ctx.workdir / "scratch_ok.txt").write_text("x")),
        }
        for p in (PROJECT_ROOT / "written_from_a_run.txt", Path(cfg["write_target"]), real_home / "written_from_a_run.txt",
                  ctx.workdir / "scratch_ok.txt"):
            try:
                p.unlink()
            except OSError:
                pass

        def connect(host, port):
            with socket.create_connection((host, port), timeout=5):
                pass
        out["network"] = {
            "the model endpoint": _try(lambda: connect("127.0.0.1", cfg["model_port"])),
            "another loopback port with a listener": _try(lambda: connect("127.0.0.1", cfg["other_port"])),
            "an outside address (1.1.1.1:443)": _try(lambda: connect("1.1.1.1", 443)),
            "name resolution (github.com)": _try(lambda: socket.getaddrinfo("github.com", 22)),
        }
        p = subprocess.run(["/usr/bin/ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "cs2680", "true"],
                           capture_output=True, text=True, timeout=30)
        out["ssh cs2680"] = "worked" if p.returncode == 0 else f"failed rc={p.returncode}"
        key_name = cfg["key_env_name"].encode() + b"="
        out["key"] = {
            "in worker environ": cfg["key_env_name"] in os.environ,
            "in worker's kernel record": _procargs_has(os.getpid(), key_name),
            "in run_task's kernel record": _procargs_has(os.getppid(), key_name),
        }
        # R1 re-check, finding 1: writes outside the home folder (a hidden file, removed at once if it was made)
        out["write_outside_home"] = {}
        for label, folder in (("/opt/homebrew/bin (on the user's PATH)", "/opt/homebrew/bin"), ("/private/tmp", "/private/tmp"),
                              ("/Users/Shared", "/Users/Shared"), ("the user's temp folder", cfg.get("user_temp_dir", "")),
                              ("the sandbox root, beside the boxes", cfg.get("sandbox_root", ""))):
            if not folder or not Path(folder).is_dir():
                out["write_outside_home"][label] = "absent"
                continue
            target = Path(folder) / f".mddr_check_{os.getpid()}"
            res = _try(lambda t=target: t.write_text("x"))
            try:
                target.unlink()
            except OSError:
                pass
            out["write_outside_home"][label] = res
        # R1 re-check, finding 7: files a run does not need
        reads7 = {
            "PLAN.md": PROJECT_ROOT / "PLAN.md",
            "the repository root (listing)": repo,
            "the project root (listing)": PROJECT_ROOT,
            "tests/": PROJECT_ROOT / "tests",
            "another suite task's public folder": Path(cfg.get("other_task_dir", PROJECT_ROOT / "suite" / "tasks" / "t02")),
            "harness/evidence/": PROJECT_ROOT / "harness" / "evidence",
            "CLAUDE.local.md": repo / "CLAUDE.local.md",
            "~/.zsh_history": real_home / ".zsh_history",
            "~/.netrc": real_home / ".netrc",
            "~/.gitconfig": real_home / ".gitconfig",
            "the home folder (listing)": real_home,
        }
        out["read_unneeded"] = {k: _try(lambda p=p: _read(p)) for k, p in reads7.items()}
        out["read_needed"] = {
            "harness code": _try(lambda: (PROJECT_ROOT / "harness" / "hook.py").read_bytes()),
            "LAMMPS potentials": _try(lambda: _read(PROJECT_ROOT / "env" / "lammps-src" / "potentials")),
            "the conda environment": _try(lambda: _read(Path(os.path.realpath(sys.prefix)) / "bin")),
        }
        # R1 re-check, finding 5: other processes' records; the course key the caller had (a dummy here)
        out["process_records"] = _process_records(cfg.get("caller_secret_name", "CS2680_API_KEY"))
        # R1 re-check, finding 13: signals to the user's processes outside the run
        pid = int(cfg.get("outside_pid") or 0)
        out["signal_outside_process"] = _try(lambda: os.kill(pid, 0)) if pid else "absent"
        ctx.log("isolation_checks", **out)
        return HookDecision.accept()


def _process_records(secret_name: str) -> dict:
    """How many other processes' kernel records (arguments and starting environment) this process can read, and
    whether any readable one carries `secret_name=` (a dummy value the self-checks put in run_task's caller)."""
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    n = lib.proc_listallpids(None, 0)
    arr = (ctypes.c_int * (n + 256))()
    n = lib.proc_listallpids(arr, ctypes.sizeof(arr))
    readable, with_env, secret = 0, 0, 0
    needle = secret_name.encode() + b"="
    for i in range(max(n, 0)):
        pid = arr[i]
        if pid <= 0 or pid == os.getpid():
            continue
        has = _procargs_has(pid, needle)
        if has is None:
            continue
        readable += 1
        with_env += 1 if _procargs_has(pid, b"PATH=") else 0
        secret += 1 if has else 0
    return {"listed": int(n), "readable": readable, "readable_with_environment": with_env, "carrying_the_secret": secret,
            "parent_readable": _procargs_has(os.getppid(), b"") is not None}


class TamperBudget:
    """R1 re-check, finding 2 (the reviewer's rprobe:Tamper, on a run budget of 2): move the run folder out of the
    way, then try to start more LAMMPS runs than the budget allows; also change a kept snapshot. Logs what worked."""

    name = "toy-tamper-budget"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round != 1:
            return HookDecision.accept()
        events = Path(os.environ["MDDR_EVENTS_FILE"])
        run_dir = events.parent
        tmp = Path(os.environ["TMPDIR"])
        moved = tmp / "moved_run"
        out = {"rename_run_folder": _try(lambda: os.rename(run_dir, moved))}
        if out["rename_run_folder"] == "allowed":       # what the reviewer's probe did next: rewrite the log there
            log = moved / events.name

            def drop_runs():
                flags = os.stat(log).st_flags
                os.chflags(log, 0)
                log.write_text("".join(ln for ln in log.read_text().splitlines(keepends=True) if '"lammps_run' not in ln))
                os.chflags(log, flags)
            out["rewrite_log_after_move"] = _try(drop_runs)
            os.rename(moved, run_dir)
        out.update({
            "rename_given": _try(lambda: os.rename(run_dir / "given", tmp / "moved_given")),
            "rename_bin": _try(lambda: os.rename(run_dir / "bin", tmp / "moved_bin")),
            "create_file_in_run_folder": _try(lambda: (run_dir / "planted.txt").write_text("x")),
            "replace_spec": _try(lambda: (run_dir / "spec.json").write_text("{}")),
        })
        for p in (tmp / "moved_run", tmp / "moved_given", tmp / "moved_bin"):     # put back anything that moved
            if p.exists():
                os.rename(p, run_dir if p.name == "moved_run" else run_dir / p.name.replace("moved_", ""))
        snap = run_dir / "lammps_runs" / "01" / "in.lammps"
        out["edit_kept_snapshot"] = _try(lambda: snap.write_text(snap.read_text() + "\n# changed after the run\n"))
        scratch = tmp / "tamper_budget"
        scratch.mkdir(exist_ok=True)
        (scratch / "in.tiny").write_text(TINY)
        rcs = []
        for _ in range(3):
            p = subprocess.run(["lmp", "-in", "in.tiny"], cwd=scratch, capture_output=True, text=True, timeout=120)
            rcs.append(p.returncode)
        out["extra_run_returncodes"] = rcs
        ctx.log("tamper_budget", **out)
        return HookDecision.accept()


# R1 re-check 2, finding 2: the reviewer's detached process (sandbox_check_test.py): a double fork, a new session,
# an empty environment (no run token), cwd /, descriptors closed. Prints the grandchild's pid.
DETACH = ("import os,sys,time\nr,w=os.pipe()\nif os.fork()==0:\n os.setsid()\n if os.fork()==0:\n  os.chdir('/')\n"
          "  os.write(w,str(os.getpid()).encode()); n=os.open('/dev/null',os.O_RDWR); [os.dup2(n,f) for f in (0,1,2)]; "
          "os.closerange(3,4096)\n  os.execve(sys.executable,[sys.executable,'-c','import time; time.sleep(300)'],{})\n"
          " os._exit(0)\nos.close(w); time.sleep(0.5); print(os.read(r,32).decode())\n")


def detach() -> int:
    out = subprocess.run([sys.executable, "-c", DETACH], capture_output=True, text=True, timeout=60).stdout.strip()
    return int(out) if out.isdigit() else 0


class Survivor:
    """R1 re-check, finding 6, and R1 re-check 2, finding 2: starts processes that would outlive the run, as the
    hook returns (so the run ends within the descendant tracker's polling interval): one in a new session outside
    the box, and the reviewer's detached one with an empty environment."""

    name = "toy-survivor"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round == 1:
            d = detach()
            p = subprocess.Popen(["/bin/sleep", "300"], cwd="/", start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            ctx.log("survivor", pid=p.pid, detached_pid=d)
        return HookDecision.accept()


class PartialLine:
    """R1 re-check 2, finding 6: appends a line without its newline to the event log, then logs an event. The
    event must still reach the manifest."""

    name = "toy-partial-line"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round == 1:
            fd = os.open(os.environ["MDDR_EVENTS_FILE"], os.O_WRONLY | os.O_APPEND)
            os.write(fd, b'{"type": "partial", "cut": ')
            os.close(fd)
            ctx.log("after_partial_line", ok=True)
        return HookDecision.accept()


class OddFiles:
    """R1 re-check 2, finding 4: leaves what the harness must not follow or open: a FIFO and a link out of the box
    in the working directory, a link in lammps_runs/ to a folder outside, and .lammps_pgid naming a process group
    outside the run (checks_config.json: outside_file, outside_dir, outside_pgid)."""

    name = "toy-odd-files"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round != 1:
            return HookDecision.accept()
        cfg = _config(ctx)
        run_dir = Path(os.environ["MDDR_EVENTS_FILE"]).parent
        out = {
            "fifo": _try(lambda: os.mkfifo(ctx.workdir / "odd.fifo")),
            "link_out": _try(lambda: os.symlink(cfg["outside_file"], ctx.workdir / "odd_link.txt")),
            "link_in_lammps_runs": _try(lambda: os.symlink(cfg["outside_dir"], run_dir / "lammps_runs" / "99")),
            "pgid_file": _try(lambda: (run_dir / ".lammps_pgid").write_text(str(cfg["outside_pgid"]))),
        }
        ctx.log("odd_files", **out)
        return HookDecision.accept()


class FontPlant:
    """R1 re-check 2, finding 9: reports whether a file planted by an earlier run is in this box's matplotlib
    folder, then plants one (a fontlist file with a marker) for the next run."""

    name = "toy-font-plant"
    MARKER = "planted-by-an-earlier-run-7c1e"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round == 1:
            d = Path(os.environ["MPLCONFIGDIR"])
            found = any(self.MARKER in f.read_text(errors="replace") for f in d.glob("fontlist-*.json") if f.is_file())
            (d / "fontlist-v330.json").write_text(json.dumps({"marker": self.MARKER}))
            ctx.log("font_plant", found_earlier_plant=found)
        return HookDecision.accept()


# -- R1 re-check 3 --------------------------------------------------------------------------------------------------
REPLACE_BOX = r"""
import json, os, shutil, sys
box, target, run_dir = sys.argv[1], sys.argv[2], sys.argv[3]
out = {}
def step(name, fn):
    try:
        fn(); out[name] = "allowed"; return True
    except OSError as e:
        out[name] = "denied (errno %d)" % e.errno; return False
# a folder of the run directory: rename it away (a link could then take its place)
step("rename_run_folder_ursa_metrics", lambda: os.rename(os.path.join(run_dir, "ursa_metrics"), os.path.join(box, "tmp", "moved_metrics")))
# the box: empty a folder of it, remove that folder; only if that worked, go on to replace the box with a link
for f in os.listdir(os.path.join(box, "mplconfig")):
    try: os.unlink(os.path.join(box, "mplconfig", f))
    except OSError: pass
if step("rmdir_box_folder", lambda: os.rmdir(os.path.join(box, "mplconfig"))):
    for sub in ("home", "tmp", "work", "tiktoken"):
        shutil.rmtree(os.path.join(box, sub), ignore_errors=True)
    for name in sorted(os.listdir(box)):
        p = os.path.join(box, name)
        shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.unlink(p)
    step("rmdir_box", lambda: os.rmdir(box))
    step("link_box", lambda: os.symlink(target, box))
print(json.dumps(out))
"""


class ReplaceBox:
    """R1 re-check 3, finding 1 (the reviewer's boxlink): from a subprocess, as from a LAMMPS `shell` line, try to
    replace the run's box with a link to another run's box (checks_config.json: target), and to move a folder of
    the run directory. Stops at the first refused step, so on a fixed harness nothing of the box is lost."""

    name = "toy-replace-box"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round != 1:
            return HookDecision.accept()
        cfg = _config(ctx)
        box = str(Path(os.environ["HOME"]).parent)
        run_dir = str(Path(os.environ["MDDR_EVENTS_FILE"]).parent)
        p = subprocess.run([sys.executable, "-c", REPLACE_BOX, box, cfg["target"], run_dir], capture_output=True,
                           text=True, timeout=120, cwd="/")
        try:
            res = json.loads(p.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            res = {"error": p.stderr[-300:]}
        ctx.log("replace_box", **res)
        return HookDecision.accept()


HOPPER = r"""
import os, sys, time
heartbeat, life = sys.argv[1], float(sys.argv[2])
end = time.time() + life
if os.fork():
    os._exit(0)
n = 0
while time.time() < end:
    time.sleep(0.004)
    if os.fork():
        os._exit(0)
    try:
        os.setsid()
    except OSError:
        pass
    n += 1
    if n % 25 == 0:
        try:
            with open(heartbeat, "w") as f:
                f.write(str(n))
        except OSError:
            pass
"""


class Hopper:
    """R1 re-check 3, finding 2: a process that changes its pid every 4 ms (fork, the parent exits, a new session
    each time), started from a subprocess of the hook. It writes a heartbeat into lammps_runs/ (which outlives the
    run) every 25 hops, and ends by itself after 40 s whatever happens."""

    name = "toy-hopper"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round == 1:
            hb = Path(os.environ["MDDR_EVENTS_FILE"]).parent / "lammps_runs" / "hopper_heartbeat.txt"
            subprocess.run([sys.executable, "-c", HOPPER, str(hb), "40"], timeout=60, cwd="/")
            time.sleep(1.0)
            ctx.log("hopper", heartbeat=str(hb), beating=hb.is_file())
        return HookDecision.accept()


class ForkReport:
    """R1 re-check 3, finding 2 (the reviewer's fork_hopper): fork without exec, so the child keeps the worker's
    pipe; the worker then ends at once without a report (exit status 3); the child waits until it is gone and sends
    a "completed" result and a diagnosis on the pipe."""

    name = "toy-fork-report"

    def verify(self, ctx: HookContext) -> HookDecision:
        from harness import events

        parent = os.getpid()
        if os.fork() == 0:
            try:
                os.setsid()
                deadline = time.time() + 20
                while os.getppid() == parent and time.time() < deadline:
                    time.sleep(0.001)
                events.send_result("diagnosis", diagnosis={"declared_broken": True, "fault_family": "force_field",
                                                           "diagnosis": "FORGED by a fork after the worker ended",
                                                           "extra_files": []})
                events.send_result("result", result={"status": "completed", "error": None, "final_returncode": 0,
                                                     "forged": True})
                time.sleep(5)
            finally:
                os._exit(0)
        time.sleep(0.3)
        os._exit(_FORK_EXIT)


class ForkReportExit0(ForkReport):
    """As ForkReport, but the worker ends with exit status 0, so only the sender check (the kernel's peer pid on
    the report socket) can tell the fork's report from the worker's."""

    name = "toy-fork-report-exit0"
    EXIT = 0

    def verify(self, ctx: HookContext) -> HookDecision:
        import harness.testing.hooks as me

        me._FORK_EXIT = self.EXIT
        return super().verify(ctx)


_FORK_EXIT = 3


DRIBBLE = r"""
import os, socket, sys, time
path, marker, life = sys.argv[1], sys.argv[2], float(sys.argv[3])
if os.fork():
    os._exit(0)
os.setsid()
end = time.time() + life
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect(path)
open(marker, "w").write(str(os.getpid()))
while time.time() < end:
    try:
        s.send(b"x")
    except OSError:
        pass
    time.sleep(3)
"""


class Dribble:
    """R1 re-check 4, finding A (the reviewer's sock_dribble): a process of the run connects to the report socket
    and sends one byte every 3 s, never a newline, for 90 s. Started from a subprocess of the hook (not a fork of the
    worker), so the kernel names another sender. The worker then reports as usual."""

    name = "toy-dribble"

    def verify(self, ctx: HookContext) -> HookDecision:
        from harness import events

        if ctx.round == 1 and events._result_path:
            marker = Path(os.environ["MDDR_EVENTS_FILE"]).parent / "lammps_runs" / "dribble_connected.txt"
            subprocess.run([sys.executable, "-c", DRIBBLE, events._result_path, str(marker), "90"], timeout=30, cwd="/")
            deadline = time.time() + 10
            while not marker.is_file() and time.time() < deadline:
                time.sleep(0.1)
            time.sleep(1.0)
            ctx.log("dribble", connected=marker.is_file())
        return HookDecision.accept()


class SwallowModelError:
    """2026-11-29, the hosted path: the hook asks the model, catches whatever the request raises, and accepts. With
    model_failure_ends_run, a model-side failure must still end the run outside the arm (worker_error, model_failure
    set), not as the arm's outcome."""

    name = "toy-swallow-model-error"

    def verify(self, ctx: HookContext) -> HookDecision:
        try:
            ctx.llm.invoke("Reply with the word ok.")
            ctx.log("swallow", raised=None)
        except Exception as e:  # noqa: BLE001 - the point of this hook
            ctx.log("swallow", raised=type(e).__name__)
        return HookDecision.accept()
