"""The one command every arm goes through.

    python -m harness.run_task --arm B1 --task harness/toy/tasks/toy_lj_temperature \
        --out harness/_scratch/toy_B1 --model harness/models/qwen.json

Run it from the project root (project_md_dr/) with the mddr environment's Python. It

  1. takes the model key out of its own environment (take_key) and hashes the task's public files,
  2. copies those files into a fresh box outside the repository and builds the run's guard directory,
  3. runs the arm's agent there under the kernel sandbox, with the task timeout; the key goes to the agent
     process on a pipe,
  4. runs the reporting step (final analyze.py -> final/answer.json), the same for every arm,
  5. writes manifest.json.

Exit status: 0 the agent finished and its last LAMMPS run exited 0; 2 the agent did not finish cleanly (LAMMPS
never succeeded, timeout, agent error; the manifest says which); 1 the harness itself could not run.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from . import HARNESS_SCHEMA
from .events import RESULT_SOCKET_VAR, EventLog, ResultServer
from .hook import hook_spec_for
from .model import ModelConfigError, cost_usd, health_url, load_model_config, public_view
from .records import (clear_append_only, copy_tree_plain, hash_files, read_regular, real_dir, regular_file, remove_tree,
                      set_append_only, unusual_entries)
from .report import finalize, read_diagnosis
from .sandbox import (RUN_DIR_WRITE_FOLDERS, SBCHECK, SweepError, agent_environment, box_identity, box_intact,
                      result_socket_path,
                      env_prefix, kernel_sandbox_available, make_guard_bin, make_sandbox, DescendantTracker, policy,
                      profile_text, sandbox_members, sbcheck_available, sbcheck_sha256, stop_pids, stop_sandbox_members,
                      stop_token_processes, wrap_command)
from .settings import (ARMS, ENV_DIR, FAULT_FAMILIES, HOOK_ARMS, PROJECT_ROOT, SRC_DIR, Settings, canonical, config_hash,
                       git_commit, sha256_file, sha256_text, source_tree, tool_versions)
from .task import TaskError, copy_public_files, load_task

MANIFEST_SCHEMA = "mddr.manifest/2"
KEY_FD_VAR = "MDDR_KEY_FD"


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="python -m harness.run_task", description=__doc__.split("\n\n")[0])
    ap.add_argument("--arm", required=True, choices=ARMS)
    ap.add_argument("--task", required=True, help="task directory (task.json, in.lammps, analyze.py, support files)")
    ap.add_argument("--out", required=True, help="run directory to create (must not exist, or be empty)")
    ap.add_argument("--model", required=True, help="model configuration JSON (harness/models/*.json)")
    ap.add_argument("--seed", type=int, default=0, help="repeat index; sent to the model as its seed where supported")
    ap.add_argument("--hook", help="override the arm's hook: package.module:attribute (hook arms only)")
    ap.add_argument("--run-budget", type=int, help=f"LAMMPS runs per task (default {Settings.run_budget})")
    ap.add_argument("--max-revisions", type=int, help=f"verification revisions (default {Settings.max_revisions})")
    ap.add_argument("--lammps-timeout", type=int, help=f"seconds per LAMMPS run (default {Settings.lammps_timeout_s})")
    ap.add_argument("--task-timeout", type=int, help=f"seconds for the whole agent (default {Settings.task_timeout_s})")
    ap.add_argument("--mpi-procs", type=int, help=f"MPI processes (default {Settings.mpi_procs})")
    ap.add_argument("--summarize", action="store_true", help="also run LammpsAgent's summary step (off by default; costly, see README)")
    ap.add_argument("--no-kernel-sandbox", action="store_true", help="run without sandbox-exec (recorded in the manifest)")
    ap.add_argument("--sandbox-root", help="where boxes are made (default: the per-user temporary directory; must be outside the repository)")
    ap.add_argument("--force", action="store_true", help="delete an existing --out directory first")
    ap.add_argument("--expect-config-hash", help="refuse to start unless config_hash is this (a batch pins it)")
    ap.add_argument("--expect-hook-hash", help="refuse to start unless hook_source_hash is this; 'none' for an arm "
                                               "without a hook (B0, CC), so a batch can always pass it")
    ap.add_argument("--require-clean", action="store_true",
                    help="refuse to start when harness/, src/ or env/ have uncommitted changes (runs of record)")
    return ap.parse_args(argv)


# What run_task keeps of its caller's environment when it restarts itself (R1 re-check, finding 5): the basics,
# the variables the model configuration names, and the project's own MDDR_* settings. Never anything that looks
# like a credential (the model key travels on a pipe instead).
ENV_KEEP = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TZ", "TERM")
SECRET_WORDS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD", "AUTH", "CREDENTIAL", "COOKIE", "SESSION")


def kept_environment(cfg: dict, environ: dict) -> dict:
    """The allow-listed part of an environment: ENV_KEEP, the variables the model configuration names (base URL,
    server description, health URL) and MDDR_* names, minus anything whose name contains a credential word."""
    named = {cfg.get(k) for k in ("base_url_env", "server_info_env", "health_url_env")} - {None}

    def keep(name: str) -> bool:
        if name == cfg.get("api_key_env"):
            return False
        if name in ENV_KEEP:
            return True
        if any(w in name.upper() for w in SECRET_WORDS):
            return False
        return name in named or name.startswith("MDDR_")
    return {k: v for k, v in environ.items() if keep(k)}


def take_key(cfg: dict) -> str:
    """The model key, without leaving it, or any other credential of the caller, in a process record (review R1,
    finding 9; R1 re-check, finding 5).

    The kernel keeps a copy of each process's starting environment, readable by any process of the same user. So
    run_task always restarts itself once: it writes the key into a pipe and re-executes itself with an
    allow-listed environment (kept_environment: no key, no other credential such as CS2680_API_KEY or a login
    token) and the pipe's descriptor in MDDR_KEY_FD; the new image reads the key from there. The agent process later
    gets it on its stdin. What remains: the process that STARTED run_task keeps its own starting environment in its
    kernel record; start batches from `env -i` (README)."""
    if os.environ.get(KEY_FD_VAR):
        fd = int(os.environ.pop(KEY_FD_VAR))
        with os.fdopen(fd, "r") as f:
            return f.read().strip()
    key = os.environ.get(cfg["api_key_env"], "")
    r, w = os.pipe()
    os.write(w, key.encode())
    os.close(w)
    os.set_inheritable(r, True)
    env = kept_environment(cfg, dict(os.environ))
    env[KEY_FD_VAR] = str(r)
    os.execve(sys.executable, [sys.executable, *sys.orig_argv[1:]], env)


class Stopped(Exception):
    """run_task received SIGTERM, SIGINT or SIGHUP: stop the agent's processes before exiting (finding 6)."""

    def __init__(self, signum: int):
        super().__init__(signum)
        self.signum = signum


def _raise_stopped(signum, _frame):
    raise Stopped(signum)


def kill_tree(proc: subprocess.Popen, pgid_file: Path, own=lambda pgid: False) -> None:
    """Stop the agent's process group, then any LAMMPS run the guard left behind. The guard writes its LAMMPS
    group's id into .lammps_pgid, a file any process of the run can write: the group is signalled only when
    own(pgid) says it is the run's (a process the descendant tracker saw), never a group the file merely names
    (R1 re-check 2: a run could otherwise have the harness kill any process group of the user, the Qwen tunnel's
    for one). In a kernel-sandboxed run, sandbox membership stops LAMMPS anyway."""
    for sig, wait in ((signal.SIGTERM, 15), (signal.SIGKILL, 5)):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            break
        try:
            proc.wait(timeout=wait)
            break
        except subprocess.TimeoutExpired:
            continue
    data = read_regular(pgid_file, limit=64)
    if data is not None:
        try:
            pgid = int(data.decode().strip())
            if pgid > 1 and own(pgid):
                os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, ValueError, PermissionError, UnicodeDecodeError):
            pass


def box_processes(box: Path, ident: str | None = None) -> list[int]:
    """Processes with a file, or their working directory, inside the box (lsof +D). MPI ranks get their own
    process groups from the launcher, so signalling the agent's group does not reach them; this does. Refused
    (SweepError) unless the box is the real folder the harness created: through a link, lsof +D would list every
    process working in the link's target (R1 re-check 3, finding 1)."""
    if not box_intact(box, ident):
        raise SweepError(f"{box} is not the box the harness created; lsof was not run")
    try:
        out = subprocess.run(["lsof", "-t", "+D", str(box)], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return sorted({int(x) for x in out.split() if x.strip().isdigit() and int(x) != os.getpid()})


def sweep_box(box: Path, grace_s: float = 10.0, ident: str | None = None) -> list[int]:
    """Wait for every process still working in the box to end: SIGTERM, then SIGKILL after grace_s. Returns the
    pids that had to be signalled. Run before the reporting step, so no LAMMPS rank is still writing output. A
    fallback since R1 re-check 2 (sandbox membership finds the same processes and more)."""
    signalled, t0, sig = [], time.time(), signal.SIGTERM
    while True:
        pids = box_processes(box, ident)
        if not pids:
            return signalled
        if time.time() - t0 > grace_s:
            sig = signal.SIGKILL
        if time.time() - t0 > grace_s + 10:
            return signalled
        for pid in pids:
            try:
                os.kill(pid, sig)
                if pid not in signalled:
                    signalled.append(pid)
            except (ProcessLookupError, PermissionError):
                pass
        time.sleep(0.5)


TOKEN_KEYS = ("input_tokens", "output_tokens", "total_tokens", "cache_read_tokens", "cache_write_tokens", "reasoning_tokens")


def _empty_tokens() -> dict:
    # calls: every request sent, retries included; retries: attempts after the first; the outcome counts are per
    # attempt (harness/replies.py)
    # requests_started: llm_request_start events; cut_off: started but never ended (the task timeout killed them)
    return {"calls": 0, "failed_calls": 0, **{k: 0 for k in TOKEN_KEYS}, "llm_seconds": 0.0, "calls_without_usage": 0,
            "retries": 0, "empty_replies": 0, "json_repaired": 0, "json_invalid": 0, "transport_errors": 0,
            "requests_started": 0, "cut_off": 0}


def summarize_events(events: list[dict], workdir: Path | None = None) -> dict:
    """Counts for the manifest from the event log. The log is append-only, but any process of the run may append
    to it, so these are what the run's processes wrote (the guard's run counts are written under a lock by the
    guard itself; the agent's status and the hook's statement come from the worker's pipe, not from here)."""
    tokens, by_source = _empty_tokens(), {}
    runs, refused, rounds, side_effects, agent_cfg, started = [], 0, [], [], None, 0
    for e in events:
        kind = e.get("type")
        if kind == "llm_request_start":
            for t in (tokens, by_source.setdefault(e.get("source") or "unknown", _empty_tokens())):
                t["requests_started"] += 1
        elif kind == "llm_call":
            src = by_source.setdefault(e.get("source") or "unknown", _empty_tokens())
            for t in (tokens, src):
                t["calls"] += 1
                t["retries"] += 1 if e.get("retry") else 0
                outcome = e.get("outcome")
                if outcome in ("empty", "json_repaired", "json_invalid"):
                    t["empty_replies" if outcome == "empty" else outcome] += 1
                if not e.get("ok"):
                    t["failed_calls"] += 1
                    t["transport_errors"] += 1 if e.get("outcome") == "error" else 0
                    continue
                if not e.get("usage_reported", True):
                    t["calls_without_usage"] += 1
                for k in TOKEN_KEYS:
                    t[k] += max(0, int(e.get(k) or 0))
                t["llm_seconds"] += max(0.0, float(e.get("seconds") or 0.0))
        elif kind == "lammps_run":
            runs.append({k: e.get(k) for k in ("n", "returncode", "seconds", "timed_out", "interrupted", "input_sha256",
                                               "script_on_stdin", "cwd")})
        elif kind == "lammps_run_start":
            started += 1
        elif kind == "lammps_run_refused":
            refused += 1
        elif kind == "verify_round":
            rounds.append({k: e.get(k) for k in ("round", "action", "applied", "unresolved", "reason", "next", "files",
                                                 "declared_broken", "fault_family", "analysis_status", "analysis_value",
                                                 "hook_seconds")})
        elif kind == "hook_side_effects":
            side_effects.append({"round": e.get("round"), "files": e.get("files")})
        elif kind == "agent_config" and agent_cfg is None:
            agent_cfg = {k: v for k, v in e.items() if k not in ("type", "time")}
    for t in (tokens, *by_source.values()):
        t["llm_seconds"] = round(t["llm_seconds"], 3)
        t["cut_off"] = max(0, t["requests_started"] - t["calls"]) if t["requests_started"] else 0
    tokens["by_source"] = by_source
    main_runs = runs
    if workdir is not None:
        wd = os.path.realpath(workdir)
        main_runs = [r for r in runs if r.get("cwd") and os.path.realpath(r["cwd"]) == wd]
    return {
        "tokens": tokens,
        # runs: every run started (the guard records the start before the run); ended: runs whose end was recorded
        "lammps": {"runs": max(started, len(runs)), "ended": len(runs), "seconds": round(sum(r["seconds"] or 0 for r in runs), 3),
                   "timed_out": sum(1 for r in runs if r["timed_out"]), "refused_over_budget": refused,
                   "last_main_returncode": main_runs[-1]["returncode"] if main_runs else None, "detail": runs},
        "verification": {"rounds": len(rounds), "revisions": sum(1 for r in rounds if r["applied"]),
                         "unresolved": any(r["unresolved"] for r in rounds),
                         "unrequested_changes": side_effects, "detail": rounds},
        "agent_config": agent_cfg,
    }


def poll_health(url: str | None) -> dict | None:
    """One GET of the model server's health URL before the task (also resets the self-hosted server's idle
    watchdog, review R1 finding 13). Recorded, never fatal: a model-free arm can still run."""
    if not url:
        return None
    t0 = time.time()
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            status = r.status
    except Exception as e:  # noqa: BLE001
        status = f"{type(e).__name__}: {str(e)[:120]}"
    return {"url": url, "status": status, "seconds": round(time.time() - t0, 3)}


def hook_source(hook_spec: str | None, task_dir: Path) -> dict | None:
    """What the hook is made of (review R1, finding 10): every file under src/ for the implementer's hooks;
    the module's own file for any other hook."""
    if not hook_spec:
        return None
    module = hook_spec.split(":", 1)[0]
    if module.split(".")[0] == "md_doctor":
        tree = source_tree(SRC_DIR) or {"hash": None, "files": []}
        return {"kind": "src_tree", "root": "src", **tree}
    parts = module.split(".")
    for base in (PROJECT_ROOT, SRC_DIR, Path(task_dir)):
        for cand in (base.joinpath(*parts).with_suffix(".py"), base.joinpath(*parts, "__init__.py")):
            if cand.is_file():
                try:
                    shown = str(cand.relative_to(PROJECT_ROOT))
                except ValueError:
                    shown = f"<task folder>/{cand.name}"
                digest = sha256_file(cand)
                return {"kind": "module_file", "hash": digest, "files": [{"path": shown, "sha256": digest}]}
    return {"kind": "not_found", "hash": None, "files": []}


def tiktoken_cache(box: Path, model_name: str) -> Path | None:
    """For the summary step only: tiktoken downloads its encodings on first use, and the sandbox has no network.
    Fill a harness-owned cache once (outside the sandbox) and copy it into the box."""
    shared = box.parent / "_tiktoken"
    shared.mkdir(exist_ok=True)
    try:
        import tiktoken

        os.environ["TIKTOKEN_CACHE_DIR"] = str(shared)
        tiktoken.encoding_for_model(model_name)
    except Exception:  # noqa: BLE001 - recorded by the absence of a cache; the summary step will say why
        pass
    finally:
        os.environ.pop("TIKTOKEN_CACHE_DIR", None)
    dest = box / "tiktoken"
    shutil.copytree(shared, dest, dirs_exist_ok=True)
    return dest


def diagnosis_matches_log(diag: dict, rounds: list[dict]) -> bool | None:
    """Whether the hook's diagnosis file says what its decisions in the append-only event log say (the latest
    decision that sets a field wins, as in harness.hook.summarize_decisions). None without rounds."""
    if not rounds:
        return None
    broken, family = None, None
    for r in rounds:
        if r.get("declared_broken") is not None:
            broken = r["declared_broken"]
        if r.get("fault_family") is not None:
            family = r["fault_family"] if r["fault_family"] in FAULT_FAMILIES else None
    return diag.get("declared_broken") == broken and diag.get("fault_family") == family


def snapshots_match_events(out: Path, runs: list[dict]) -> bool | None:
    """Whether each LAMMPS run's kept input script (lammps_runs/NN/) still has the hash its event recorded. The
    snapshots are written by the guard, inside the sandbox, so the agent could change them; the events cannot be
    changed (append-only). Only plain files are hashed, never through a link. None when there is nothing to
    compare."""
    compared, ok = 0, True
    for r in runs:
        n, digest = r.get("n"), r.get("input_sha256")
        if not n or not digest:
            continue
        snap = out / "lammps_runs" / f"{int(n):02d}"
        files = [p for p in snap.iterdir() if regular_file(p) and p.name != "log.lammps"] if real_dir(snap) else []
        compared += 1
        if not any(sha256_file(p) == digest for p in files):
            ok = False
    return ok if compared else None


def current_job(state_file: Path | None = None) -> str | None:
    """The id of the GPU job this checkout's Qwen scripts recorded (env/qwen/.state/job, written by submit.sh)."""
    data = read_regular(state_file or ENV_DIR / "qwen" / ".state" / "job", limit=4096)
    if not data:
        return None
    first = data.decode(errors="replace").split()
    return first[0] if first and first[0].isdigit() else None


def listed_pricing(model_public: dict) -> dict | None:
    """The prices the course API's model list gives for the model (as the forwarder describes it), unchanged."""
    srv = model_public.get("server")
    entry = srv.get("model_entry") if isinstance(srv, dict) else None
    return entry.get("pricing") if isinstance(entry, dict) else None


def hosted_cost_note(model_public: dict) -> str | None:
    if not isinstance(model_public.get("server"), dict) or "model_entry" not in model_public["server"]:
        return None
    return ("hosted model through the course API: the API reports token counts but no cost, and its model list gives "
            "prices without a unit (listed_pricing), so usd is left null; the tokens above are the API's own counts")


def server_check(model_cfg: dict, model_public: dict, state_file: Path | None = None) -> dict | None:
    """Whether the server description run_task was given (model.server, from the environment) is the description
    of the job that is up now (R1 re-check 2, Part 3: a stale MDDR_QWEN_SERVER_INFO after a new GPU job left
    config_hash unchanged). None for a model without a server description.

    For a hosted model behind the course forwarder (server_info_url, 2026-11-29): whether the forwarder answered
    with a description of the configured model and upstream (`forwarder_upstream` in the configuration); a
    forwarder started for another model, or against a stand-in upstream, does not match."""
    if model_cfg.get("server_info_url"):
        srv = model_public.get("server")
        srv = srv if isinstance(srv, dict) else {}
        ok = (srv.get("model") == model_cfg.get("model") and srv.get("upstream") == model_cfg.get("forwarder_upstream")
              and not srv.get("unreadable"))
        return {"kind": "forwarder", "described": bool(srv), "model": srv.get("model"), "upstream": srv.get("upstream"),
                "matches": bool(ok)}
    if not model_cfg.get("server_info_env"):
        return None
    described = (model_public.get("server") or {}).get("job_id") if isinstance(model_public.get("server"), dict) else None
    recorded = current_job(state_file)
    matches = None if recorded is None else (described is not None and str(described) == recorded)
    return {"described_job": described, "recorded_job": recorded, "matches": matches}


def start_refusals(args, git_info: dict, server: dict | None, sandboxed: bool) -> list[str]:
    """Why a run must not start (each a sentence); empty when it may. --require-clean refuses: uncommitted changes
    in harness/, src/ or env/; no git repository (commit unknown: R1 re-check 2, finding 7); a server description
    that is not the recorded job's, or none at all for a self-hosted model; no recorded job for a self-hosted model
    (R1 re-check 3, Part 3). A kernel-sandboxed run refuses without env/sbcheck/sbsweep (finding 2): its absence is
    an error, never a skipped sweep."""
    out = []
    if sandboxed and not sbcheck_available():
        out.append(f"{SBCHECK} is missing (build it with `bash env/sbcheck/build.sh`)")
    if args.require_clean:
        if not git_info.get("commit"):
            out.append("no git commit could be read (not a git checkout?) (--require-clean)")
        elif git_info.get("dirty_harness_or_src"):
            out.append("harness/, src/ or env/ have uncommitted changes (--require-clean)")
        if server is not None and server.get("kind") == "forwarder":
            if not server["described"]:
                out.append("the course forwarder did not describe itself (start it with bash env/course/start.sh, "
                           "then source env/course/env.sh) (--require-clean)")
            elif not server["matches"]:
                out.append(f"the forwarder serves model {server['model']!r} from {server['upstream']!r}, not what "
                           "the model configuration names (--require-clean)")
        elif server is not None:
            if server["described_job"] is None:
                out.append("the model's server is not described (source env/qwen/env.sh) (--require-clean)")
            elif server["recorded_job"] is None:
                out.append("no GPU job is recorded in env/qwen/.state/job, so the server description cannot be "
                           "checked (--require-clean)")
            elif server["matches"] is False:
                out.append(f"the server description is job {server['described_job']}, but the recorded job is "
                           f"{server['recorded_job']} (source env/qwen/env.sh again) (--require-clean)")
    return out


def checkout_info() -> dict:
    """Which checkout this run comes from (R1 re-check, finding 9). The profile's allow list makes no use of the
    checkout's location: a run from a copy cannot read the main tree either, because nothing outside the allow
    list is readable. Recorded so a batch can show it ran from the checkout it says."""
    def git(*a):
        try:
            return subprocess.run(["git", "-C", str(PROJECT_ROOT), *a], capture_output=True, text=True, timeout=20).stdout.strip()
        except Exception:  # noqa: BLE001
            return ""
    top = git("rev-parse", "--show-toplevel")
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir")
    gitdir = git("rev-parse", "--path-format=absolute", "--git-dir")
    return {"project_root": str(PROJECT_ROOT), "git_toplevel": top or None,
            "linked_worktree": bool(common and gitdir and os.path.realpath(common) != os.path.realpath(gitdir))}


def analysis_environment(box: Path, settings: dict, run_token: str | None = None) -> dict:
    """The final reporting step's environment: the agent's, without the run directory (no guard on PATH, no
    import path into it, no event log)."""
    env = agent_environment(box, box / "no_run_dir", settings, run_token=run_token)
    for k in ("MDDR_EVENTS_FILE", "URSA_CACHE_HOME", "URSA_COMMAND_TIMEOUT_SECONDS", "PYTHONPATH"):
        env.pop(k, None)
    env["PATH"] = os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if "no_run_dir" not in p)
    return env


def main(argv=None) -> int:
    args = parse_args(argv)
    try:
        task = load_task(args.task)
        model_cfg = load_model_config(args.model)
    except (TaskError, ModelConfigError, FileNotFoundError, json.JSONDecodeError) as e:
        print(f"run_task: {e}", file=sys.stderr)
        return 1
    key = take_key(model_cfg)          # re-executes this process once, with an allow-listed environment
    if not key:
        print(f"run_task: environment variable {model_cfg['api_key_env']} is not set (the model key)", file=sys.stderr)
        return 1
    settings = Settings.from_overrides(
        run_budget=args.run_budget, max_revisions=args.max_revisions, lammps_timeout_s=args.lammps_timeout,
        task_timeout_s=args.task_timeout, mpi_procs=args.mpi_procs,
        summarize=True if args.summarize else None, kernel_sandbox=False if args.no_kernel_sandbox else None,
    )
    if settings.kernel_sandbox and not kernel_sandbox_available():
        print("run_task: sandbox-exec is not available here; pass --no-kernel-sandbox to run without it", file=sys.stderr)
        return 1
    if args.arm == "CC" and model_cfg["provider"] != "anthropic":
        print("run_task: arm CC needs a hosted Claude model configuration (provider 'anthropic')", file=sys.stderr)
        return 1
    hook_spec = None
    if args.arm in HOOK_ARMS:
        hook_spec = hook_spec_for(args.arm, args.hook)
    elif args.hook:
        print(f"run_task: arm {args.arm} takes no hook", file=sys.stderr)
        return 1

    # What the run is made of, checked before anything starts (R1 re-check, finding 8).
    prefix = env_prefix()
    versions = tool_versions(prefix)
    model_public = public_view(model_cfg)
    cfg_hash = config_hash(settings, model_public, versions)
    hsrc = hook_source(hook_spec, Path(args.task).resolve())
    git_info = git_commit()
    if args.expect_config_hash and args.expect_config_hash != cfg_hash:
        print(f"run_task: config_hash is {cfg_hash}, not the expected {args.expect_config_hash}; not started", file=sys.stderr)
        return 1
    expected_hook = None if args.expect_hook_hash == "none" else args.expect_hook_hash
    if args.expect_hook_hash and expected_hook != (hsrc or {}).get("hash"):
        print(f"run_task: hook_source_hash is {(hsrc or {}).get('hash')}, not the expected {args.expect_hook_hash}; not started",
              file=sys.stderr)
        return 1
    server = server_check(model_cfg, model_public)
    refusals = start_refusals(args, git_info, server, settings.kernel_sandbox)
    if refusals:
        for why in refusals:
            print(f"run_task: {why}; not started", file=sys.stderr)
        return 1

    # The baseline `changed` is computed against: hashed now, from the task's own folder, kept in memory.
    given_hashes = hash_files(task.dir, task.files)

    out = Path(args.out).resolve()
    if out.exists() and any(out.iterdir()):
        if not args.force:
            print(f"run_task: {out} exists and is not empty (use --force to replace it)", file=sys.stderr)
            return 1
        remove_tree(out)
    out.mkdir(parents=True, exist_ok=True)
    for folder in RUN_DIR_WRITE_FOLDERS:          # made here: the run may write below them, not the folders themselves
        (out / folder).mkdir()

    started = now_iso()
    t0 = time.time()
    # A random suffix: two runs of one task, arm and seed started in the same second get different boxes (finding 4).
    run_id = f"{task.id}__{args.arm}__s{args.seed}__{dt.datetime.now().strftime('%Y%m%dT%H%M%S')}__{secrets.token_hex(3)}"
    run_token = secrets.token_hex(16)
    model_health = poll_health(health_url(model_cfg))

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, _raise_stopped)
    box = make_sandbox(run_id, args.sandbox_root)
    box_id = box_identity(box)            # the sweeps act on this very folder, never on what its path may become
    box_replaced = False
    sweep_error = None
    report_box = None
    report_id = None
    events_path = out / "events.jsonl"
    proc = None
    tracker = None
    reader = None
    socket_path = None
    sandboxed = False
    members: dict = {"stopped": [], "left": []}
    report_members: dict = {"stopped": [], "left": []}
    try:
        workdir = box / "work"
        copy_public_files(task, workdir)
        copy_public_files(task, out / "given")
        make_guard_bin(out, settings.as_dict())
        append_only = set_append_only(events_path)
        extra_read = ()
        claude_exe = shutil.which("claude") if args.arm == "CC" else None
        if claude_exe:
            extra_read = (str(Path(os.path.realpath(claude_exe)).parent),)
        socket_path = result_socket_path(box)       # the worker's report channel (R1 re-check 3, finding 2)
        pol = policy(out, box, task.dir, model_public, extra_read=extra_read, result_socket=socket_path)
        profile_path = None
        if settings.kernel_sandbox:
            profile_path = out / "sandbox.sb"
            profile_path.write_text(profile_text(pol))
        wrap = wrap_command(profile_path)
        tk_cache = tiktoken_cache(box, model_cfg.get("tiktoken_model", "gpt-4o")) if settings.summarize else None
        env = agent_environment(box, out, settings.as_dict(), tk_cache, run_token=run_token)

        spec = {
            "schema": HARNESS_SCHEMA, "run_id": run_id, "arm": args.arm, "seed": args.seed, "hook": hook_spec,
            "task_id": task.id, "out_dir": str(out), "workdir": str(workdir), "given_dir": str(out / "given"),
            "settings": settings.as_dict(), "model": model_public, "deadline": t0 + settings.task_timeout_s,
            "python": str(prefix / "bin" / "python"), "guard_mpirun": str(out / "bin" / "mpirun"),
            "ursa_metrics_dir": str(out / "ursa_metrics"),
            "claude_exe": claude_exe,
        }
        (out / "spec.json").write_text(json.dumps(spec, indent=2) + "\n")
        events = EventLog(events_path)
        events.write("run_start", run_id=run_id, arm=args.arm, task_id=task.id)

        module = "harness.cc" if args.arm == "CC" else "harness.worker"
        cmd = [*wrap, spec["python"], "-P", "-m", module, str(out / "spec.json")]
        timed_out = False
        sandboxed = bool(profile_path)
        # The worker's report (its status, the hook's statement) comes back on a Unix socket; only messages whose
        # sender the kernel names as the worker process itself are kept (R1 re-check 2, finding 4; R1 re-check 3).
        # The server reads only the worker's own connections, each under a 10 s deadline (R1 re-check 4, finding A).
        reader = ResultServer(socket_path)
        env[RESULT_SOCKET_VAR] = str(socket_path)
        with open(out / "worker.log", "w") as log:
            proc = subprocess.Popen(cmd, cwd=workdir, env=env, stdout=log, stderr=subprocess.STDOUT,
                                    stdin=subprocess.PIPE, start_new_session=True)
            reader.start(proc.pid)
            # Every process the run starts (finding 6), only without the kernel sandbox: with it, the membership
            # sweep stops them all, and a pid the tracker remembers could by then be another process of the user's
            # (R1 re-check 4, finding B).
            if not sandboxed:
                tracker = DescendantTracker(proc.pid).start()
            try:
                proc.stdin.write((key + "\n").encode())
                proc.stdin.close()
            except BrokenPipeError:
                pass
            del key
            try:
                proc.wait(timeout=settings.task_timeout_s)
                reader.stop()        # the worker has exited: read what is waiting, then close
            except subprocess.TimeoutExpired:
                timed_out = True
            # The agent's process group; the guard's LAMMPS group only without the kernel sandbox (with it, the
            # membership sweep below stops LAMMPS, and .lammps_pgid, which the run can write, is not used).
            kill_tree(proc, out / ".lammps_pgid", own=(lambda g: False) if sandboxed else tracker.owns)
            reader.stop()
        # The box must still be the folder the harness made (R1 re-check 3, finding 1: the profile no longer lets a
        # run remove it, but nothing below acts on a path that is not that folder). If it is not, the run is
        # recorded as such, a link is removed without being followed, and a new, empty folder is made at the same
        # path: the marker for the sweep stays a path that only this run's profile may read.
        if not box_intact(box, box_id):
            box_replaced = True
            if os.path.islink(box) or (os.path.lexists(box) and not os.path.isdir(box)):
                os.unlink(box)
            if not os.path.lexists(box):
                box.mkdir()
            box_id = box_identity(box)
        # Every process in the run's sandbox, found and stopped by the kernel helper (R1 re-check 2, finding 2; R1
        # re-check 3, finding 2), before anything the run left is read. A sweep that cannot run is an error for the
        # run (finding 3), never "nothing left".
        # A timed-out run: the guard, stopped with the agent's group, takes its LAMMPS run down and records it as
        # interrupted (up to 10 s). The run's processes get up to 15 s to end on that SIGTERM before the stop-first
        # sweep, which would freeze the guard mid-record. Such a run is task_timeout, never counted. (Until R1
        # re-check 4 the report server's stop() happened to give the guard that time.)
        if sandboxed and timed_out:
            wait_end = time.time() + 15
            while time.time() < wait_end:
                try:
                    if not sandbox_members(box, box_id):
                        break
                except SweepError:
                    break           # the sweep below raises it again and records it
                time.sleep(0.5)
        if sandboxed:
            try:
                members = stop_sandbox_members(box, box_id)
            except SweepError as e:
                sweep_error = f"agent phase: {e}"
        descendants = []                                 # anything the run started, wherever it went (finding 6)
        if tracker is not None:
            tracker.stop()
            descendants = stop_pids(tracker.alive())     # only pids that are still the same process
        stopped = stop_token_processes(run_token)
        try:
            swept = sweep_box(box, ident=box_id)         # MPI ranks, and anything else still working in the box
        except SweepError as e:
            swept, sweep_error = [], sweep_error or f"box sweep: {e}"
        agent_seconds = round(time.time() - t0, 3)

        # The worker's report, accepted only as the worker itself sent it: exactly one result, sent before it
        # exited, agreeing with its exit status (0: it finished, 1: worker_error). A worker that exits without
        # reporting, or with another status, or with two reports, did not finish (R1 re-check 3, finding 2).
        results = reader.from_pid(proc.pid, "result")
        diagnoses = reader.from_pid(proc.pid, "diagnosis")
        rejected = reader.rejected(proc.pid)
        worker = results[0].get("result") if len(results) == 1 else {}
        if not isinstance(worker, dict):
            worker = {}
        report_problem = None
        if not timed_out:
            if len(results) > 1:
                report_problem, worker = "more than one result on the worker's pipe", {}
            elif proc.returncode not in (0, 1):
                report_problem, worker = f"the worker exited with status {proc.returncode}", {}
            elif worker and (proc.returncode == 1) != (worker.get("status") == "worker_error"):
                report_problem, worker = (f"the worker's report ({worker.get('status')}) disagrees with its exit "
                                          f"status {proc.returncode}"), {}
        hook_diag_msg = diagnoses[-1].get("diagnosis") if diagnoses else None
        # Kept for people reading the run directory; written by the harness, from the pipe, after the run's end.
        if worker:
            (out / "worker_result.json").write_text(json.dumps(worker, indent=2) + "\n")
        if isinstance(hook_diag_msg, dict):
            (out / "hook_diagnosis.json").write_text(json.dumps(hook_diag_msg, indent=2) + "\n")
        if sweep_error:
            status = "sweep_failed"
        elif box_replaced:
            status = "box_replaced"
        elif timed_out:
            status = "task_timeout"
        elif not worker:
            status = "worker_crashed"
        else:
            status = worker.get("status", "worker_error")
        events.write("agent_stopped", status=status, seconds=agent_seconds, worker_returncode=proc.returncode,
                     leftover_processes_stopped=len(swept), descendants_stopped=len(descendants),
                     run_token_processes_stopped=len(stopped), sandbox_members_stopped=len(members["stopped"]),
                     sandbox_members_left=len(members["left"]))

        # Everything the reporting step reads from the run directory is read now, before any task code runs again
        # (finding 3): the event log (hashed, still append-only). The hook's statement came on the pipe.
        event_list, unparsable = events.read_counted()
        summary = summarize_events(event_list, workdir)
        events_sha = sha256_file(events_path)
        diag = read_diagnosis(workdir, args.arm, hook_diag_msg)
        diag_matches_log = diagnosis_matches_log(diag, summary["verification"]["detail"]) if args.arm in HOOK_ARMS else None

        # The reporting step: the same for every arm, and it runs whatever happened to the agent. analyze.py runs on
        # a copy, under a profile with no run directory and no network; the submitted files come from workdir.
        report_box = make_sandbox(run_id + "__report", args.sandbox_root)
        report_id = box_identity(report_box)
        report_wrap = []
        if settings.kernel_sandbox:
            report_profile = report_box / "report.sb"          # outside the run directory, readable by the harness only
            report_profile.write_text(profile_text(policy(None, report_box, task.dir, None)))
            report_wrap = wrap_command(report_profile)
        report = finalize(task, args.arm, workdir, given_hashes, out / "final", spec["python"],
                          settings.analysis_timeout_s, status, summary["lammps"]["last_main_returncode"],
                          wrap=report_wrap, env=analysis_environment(report_box, settings.as_dict(), run_token), diag=diag,
                          analysis_dir=report_box / "work")
        if sandboxed:                 # anything the final analyze.py started (finding 2)
            try:
                report_members = stop_sandbox_members(report_box, report_id)
            except SweepError as e:
                sweep_error = sweep_error or f"reporting step: {e}"
        stopped += stop_token_processes(run_token)
        try:
            sweep_box(report_box, ident=report_id)
        except SweepError as e:
            sweep_error = sweep_error or f"reporting step box sweep: {e}"
        if sweep_error:
            status = "sweep_failed"
            report["answer"]["exit_status"] = status
            (out / "final" / "answer.json").write_text(json.dumps(report["answer"], indent=2) + "\n")
        events_unchanged = sha256_file(events_path) == events_sha
    except Stopped as s:
        if proc is not None:
            kill_tree(proc, out / ".lammps_pgid",
                      own=lambda g: not sandboxed and tracker is not None and tracker.owns(g))
        n = 0
        if sandboxed:
            for b, bid in ((box, box_id), (report_box, report_id)):
                if b is not None:
                    try:
                        n += len(stop_sandbox_members(b, bid)["stopped"])
                    except SweepError as e:
                        print(f"run_task: the sweep failed: {e}", file=sys.stderr)
        if tracker is not None:
            tracker.stop()
            n += len(stop_pids(tracker.alive()))
        n += len(stop_token_processes(run_token))
        try:
            n += len(sweep_box(box, ident=box_id))
        except SweepError:
            pass
        try:
            EventLog(events_path).write("run_task_stopped", signal=s.signum, processes_stopped=n)
        except OSError:
            pass
        clear_append_only(events_path)
        if reader is not None:
            reader.stop()
        shutil.rmtree(box, ignore_errors=True)
        if report_box is not None:
            shutil.rmtree(report_box, ignore_errors=True)
        print(f"run_task: {run_id}: stopped by signal {s.signum}; {n} process(es) of the run stopped", file=sys.stderr)
        return 128 + s.signum
    except BaseException:
        clear_append_only(events_path)
        if reader is not None:
            reader.stop()
        raise
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, signal.SIG_DFL)

    given_copy = hash_files(out / "given", task.files)
    # Links and special files the run left (R1 re-check 2, finding 4): recorded, never followed or opened.
    unusual = {"work": unusual_entries(workdir), "lammps_runs": unusual_entries(out / "lammps_runs")}
    if (out / "work").exists():
        shutil.rmtree(out / "work")
    if real_dir(workdir):                         # never through a link (box_replaced: an empty folder is copied)
        copy_tree_plain(workdir, out / "work")
    else:
        (out / "work").mkdir()
    shutil.rmtree(box, ignore_errors=True)
    shutil.rmtree(report_box, ignore_errors=True)

    # The configuration again at the end: an edit made while the run was going is visible (finding 8).
    # A hosted model's forwarder is asked again: a forwarder restarted for another model or with other code during
    # the run shows here (the self-hosted server's description comes from the environment and cannot change).
    model_public_end = public_view(model_cfg) if model_cfg.get("server_info_url") else model_public
    cfg_hash_end = config_hash(settings, model_public_end, tool_versions(prefix))     # installed files included
    hsrc_end = hook_source(hook_spec, task.dir)

    wall = round(time.time() - t0, 3)
    usd = cost_usd(model_cfg, summary["tokens"])
    snapshots = sorted(p.name for p in (out / "lammps_runs").iterdir() if real_dir(p)) if real_dir(out / "lammps_runs") else []
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "run_id": run_id,
        "task_id": task.id,
        "arm": args.arm,
        "hook": hook_spec,
        "hook_source_hash": hsrc["hash"] if hsrc else None,
        "hook_source": hsrc,
        "seed": args.seed,
        "model": model_public,
        "model_health": model_health,
        "settings": settings.as_dict(),
        "config_hash": cfg_hash,
        "config_changed_during_run": cfg_hash_end != cfg_hash or (hsrc_end or {}).get("hash") != (hsrc or {}).get("hash"),
        "arm_config_hash": sha256_text(canonical({"config": cfg_hash, "arm": args.arm, "hook": hook_spec,
                                                  "hook_source": hsrc["hash"] if hsrc else None})),
        "agent_config": summary["agent_config"],
        "start_time": started,
        "end_time": now_iso(),
        "wall_seconds": wall,
        "agent_seconds": agent_seconds,
        "exit_status": status,
        "agent_error": worker.get("error"),
        **({"model_failure": worker.get("model_failure")} if model_cfg.get("model_failure_ends_run") else {}),
        "hook_errors": worker.get("hook_errors") or [],
        "tokens": summary["tokens"],
        "cost": {
            "usd": usd,
            "priced": usd is not None,
            "gpu_minutes": round(wall / 60, 3) if model_cfg.get("self_hosted") else None,
            "note": "self-hosted model: no API price; gpu_minutes is the task's wall time, an upper bound on GPU use"
                    if model_cfg.get("self_hosted") else hosted_cost_note(model_public),
            **({"listed_pricing": listed_pricing(model_public)} if model_cfg.get("server_info_url") else {}),
        },
        "lammps": summary["lammps"],
        "verification": summary["verification"],
        "answer": {k: report["answer"][k] for k in ("exit_status", "last_lammps_returncode", "metric", "metric_status",
                                                    "changed", "changed_files", "declared_broken", "fault_family")},
        "records": {
            "given_hashes": given_hashes,
            "given_copy_intact": given_copy == given_hashes,
            "events_append_only": append_only,
            "events_unchanged_by_reporting_step": events_unchanged,
            # the log as the manifest read it; it keeps its append-only flag until this manifest is written, and
            # nothing of the run is alive by then, so a later change to it shows against this hash
            "events_sha256": events_sha,
            "events_unparsable_lines": unparsable,
            "worker_report_received": bool(worker),
            "worker_report_rejected_messages": rejected,     # connections from another process: closed unread
            "worker_report_problem": report_problem,
            "worker_returncode": proc.returncode if proc is not None else None,
            "links_or_special_files": unusual,
            "diagnosis_matches_event_log": diag_matches_log,
            "run_snapshots": len(snapshots),
            "run_events_match_snapshots": len(snapshots) == summary["lammps"]["runs"],
            "run_snapshots_match_event_hashes": snapshots_match_events(out, summary["lammps"]["detail"]),
        },
        "processes": {"stopped_after_run": len(set(descendants) | set(stopped) | set(swept) | set(members["stopped"])
                                               | set(report_members["stopped"])),
                      "sandbox_members_stopped": len(members["stopped"]),
                      "reporting_step_members_stopped": len(report_members["stopped"]),
                      "sandbox_members_left": len(members["left"]) + len(report_members["left"]),
                      "descendants_stopped": len(descendants), "run_token_processes_stopped": len(stopped),
                      "box_processes_stopped": len(swept),
                      "found_by": "kernel sandbox membership (env/sbcheck, stop-first)" if sandboxed
                                  else "descendant tracking, run token and box (no kernel sandbox)",
                      "sweep_error": sweep_error},
        "isolation": {
            "box_outside_repository": True,
            "kernel_sandbox": bool(profile_path),
            "policy": pol if profile_path else None,
            "reporting_step": "analyze.py on a copy of the working directory, in a session of its own; no run directory, "
                              "no network" if profile_path else "analyze.py on a copy of the working directory; no kernel sandbox",
            "checkout": checkout_info(),
            "sbcheck": {"path": str(SBCHECK), "sha256": sbcheck_sha256()} if profile_path else None,
            "box_intact": not box_replaced,
            "server_check": server,
        },
        "versions": versions,
        "git": git_info,
        "command": [sys.executable, "-m", "harness.run_task", *(argv if argv is not None else sys.argv[1:])],
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str) + "\n")
    clear_append_only(events_path)              # only now (R1 re-check 2, finding 2)
    m = report["answer"]["metric"]
    print(f"run_task: {run_id}: {status}; {m['name']} = {m['value']} ({report['answer']['metric_status']}); "
          f"{summary['lammps']['runs']} LAMMPS run(s), {summary['tokens']['total_tokens']} tokens, {wall:.0f} s -> {out}")
    if sweep_error:
        print(f"run_task: {run_id}: the end-of-run sweep failed: {sweep_error}", file=sys.stderr)
        return 1
    return 0 if status == "completed" else 2


if __name__ == "__main__":
    sys.exit(main())
