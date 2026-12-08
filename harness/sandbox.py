"""Isolation of the agent under test.

Three layers, all built per run by harness.run_task:

  1. The working directory is a fresh directory OUTSIDE the repository (the "box") that holds only the task's
     public files.
  2. On macOS the whole agent process tree (LammpsAgent, LAMMPS, analyze.py, a hook, or Claude Code in arm CC) runs
     under `sandbox-exec` with a profile (profile_text) that
       - allows READS only from a list (since the R1 re-check, finding 7): the system's own folders, the conda
         environment, the harness's and the implementer's code (harness/ minus its scratch, evidence and
         measurement folders; src/), the LAMMPS potentials library, the run's box, the run directory and the public
         folder of the task being run. Everything else is unreadable: the rest of the repository (PLAN.md, suite/,
         runs/, tests/, .git, the session archives, other checkouts of it), the home directory (shell history,
         .netrc, ~/.ssh, the agent tools' stores), other runs' boxes and every agent session's scratch area. Inside
         the allowed code folders the protected ones stay denied (any `private/` folder, harness/_scratch/). Only
         file metadata (stat) is allowed everywhere else, as path resolution needs it; no listing, no contents;
       - denies WRITES everywhere (since the R1 re-check, finding 1) except the run's box, a few /dev nodes, and,
         in the run directory, exactly the files and folders the agent process must write: the event log (append
         only, and only its data: no rename, no flag change), worker_result.json, hook_diagnosis.json (and its .tmp),
         the guard's .lammps_pgid, the LAMMPS snapshots (lammps_runs/), URSA's telemetry and cache, and arm CC's
         output files. The run directory itself cannot be renamed, so the event log and given/ stay where the
         harness reads them (finding 2);
       - denies reading other processes' records (arguments, starting environment, open files) (finding 5 in
         part);
       - denies signals to any process outside the run's own sandbox (R1 re-check 2, finding 5);
       - denies LaunchServices and Apple Events, so a run cannot have launchd start a program for it outside the
         sandbox (`open` of an app bundle or a URL; R1 re-check 2, finding 1);
       - denies outbound NETWORK connections except to the model endpoint's port and to a small pool of loopback
         ports for MPI's PMIx server (the guard picks a free one for each launch; ranks use shared memory), and
         listening on the model endpoint's port (R1 re-check 2, finding 10).
     The final reporting step (analyze.py) runs on a copy of the working directory under a second profile built
     the same way, with no run directory and no network (finding 3).
     Every process of a run stays in its sandbox for life (a sandboxed process cannot apply another), so at the end
     the harness finds them all by asking the kernel (env/sbcheck) and stops them (R1 re-check 2, finding 2).
  3. The LAMMPS guard (harness/guard.py) is reached through the run's own `bin/` directory, first on PATH, and
     reads its settings from `bin/guard.json`, which the agent cannot change.

Without the kernel sandbox (--no-kernel-sandbox, or not macOS) only layers 1 and 3 hold; the manifest says so.
"""
from __future__ import annotations

import json
import os
import pwd
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from .settings import ENV_DIR, HARNESS_DIR, PROJECT_ROOT, SRC_DIR

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
REAL_HOME = Path(pwd.getpwuid(os.getuid()).pw_dir)
SESSION_SCRATCH = Path(f"/private/tmp/claude-{os.getuid()}")
SHIM_NAMES = ("mpirun", "mpiexec", "lmp", "lmp_mpi")
PMIX_PORT_BASE, PMIX_PORT_COUNT = 41800, 64            # loopback ports MPI's PMIx server may listen on
MPI_ENV = {"OMPI_MCA_btl": "self,sm"}                 # ranks on one machine talk through shared memory


def kernel_sandbox_available() -> bool:
    return sys.platform == "darwin" and os.path.exists(SANDBOX_EXEC)


def default_sandbox_root() -> Path:
    """The per-user temporary directory (/var/folders/.../T), not $TMPDIR: an agent session's TMPDIR may be in the
    session scratch area, which the profile denies."""
    try:
        out = subprocess.run(["getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True, text=True, timeout=10).stdout.strip()
        if out:
            return Path(out) / "mddr-sandbox"
    except (OSError, subprocess.SubprocessError):
        pass
    return Path(tempfile.gettempdir()) / "mddr-sandbox"


def _both(p) -> list[str]:
    """The path as given and as the kernel resolves it (/var -> /private/var, /tmp -> /private/tmp)."""
    p = str(p)
    real = os.path.realpath(p)
    return [p] if real == p else [p, real]


def _rx(text: str) -> str:
    return "".join("\\" + c if c in ".^$*+?()[]{}|\\" else c for c in text)


def model_endpoint(model_public: dict) -> dict:
    """What the model client must reach: {"loopback": bool, "port": int} from the resolved base URL."""
    url = urlparse(model_public.get("base_url") or "https://api.anthropic.com")
    port = url.port or (443 if url.scheme == "https" else 80)
    loopback = (url.hostname or "") in ("127.0.0.1", "localhost", "::1")
    return {"loopback": loopback, "port": port, "host": url.hostname}


# Folders every run may read: the operating system's own (dyld's shared cache, frameworks, the time zone database,
# fonts, certificates) and /dev. Nothing of the user's.
SYSTEM_READ = ("/System", "/usr", "/bin", "/sbin", "/Library", "/private/etc", "/private/var/db/timezone",
               "/private/var/db/dyld", "/private/preboot", "/dev")
# /dev nodes a process may write: the null and zero devices, its own controlling terminal (not the user's other
# terminals, /dev/ttys*: R1 re-check 2, finding 10), dtrace's helper, its own descriptors.
DEV_WRITE_LITERALS = ("/dev/null", "/dev/zero", "/dev/tty", "/dev/dtracehelper", "/dev/stdout", "/dev/stderr")
DEV_WRITE_REGEX = ("^/dev/fd/[0-9]+$",)
# In the run directory: what the agent's processes must write (everything else there is the harness's). Since R1
# re-check 2 (finding 4) the worker reports its result and the hook's statement on a pipe, not in files here.
RUN_DIR_WRITE_FILES = (".lammps_pgid", "cc_stdout.json", "cc_stderr.txt")
RUN_DIR_WRITE_FOLDERS = ("lammps_runs", "ursa_metrics", "ursa_cache")
# The box's folders. A run may write anything inside its box, but the box itself, these folders and the run
# directory's writable folders can be neither removed, renamed, nor have their mode, owner or flags changed
# (R1 re-check 3, finding 1: a run removed its box and put a link in its place; the end-of-run sweeps then acted on
# the link's target). The reviewer's tested rule allowed writes only below the folders; that also made
# access(folder, W_OK) false, so matplotlib refused its MPLCONFIGDIR. This form denies exactly the operations that
# remove or replace a folder (measured 2026-11-27: rmdir, rename, chmod, chflags denied; everything inside allowed).
BOX_FOLDERS = ("work", "home", "tmp", "mplconfig", "tiktoken")
PROTECTED_FOLDER_OPS = ("file-write-unlink", "file-write-create", "file-write-mode", "file-write-flags",
                        "file-write-owner", "file-write-setugid")
EVENTS_NAME = "events.jsonl"
SENTINEL_NAME = "_sentinel"           # <sandbox root>/_sentinel: no run's profile allows reading it (sandbox_members)
# <sandbox root>/_fontcache: matplotlib's font cache, built by the harness alone. (Not the old _mplconfig, which
# harnesses before R1 re-check 2 filled from a run's box.)
FONT_CACHE_NAME = "_fontcache"
# Mach services behind LaunchServices: with them a sandboxed process can ask launchd to start a program outside its
# sandbox (`open` of an app bundle it wrote). Tested by the reviewer (R1 re-check 2, ls_rule_test.json).
LAUNCHSERVICES_PREFIXES = ("com.apple.coreservices.", "com.apple.lsd.")


def protected_read_deny(box: Path | None) -> list[str]:
    """Places inside the allowed code folders that stay unreadable, plus, as a second layer under the allow list,
    the repository's protected folders (they are outside the allow list already)."""
    repo = PROJECT_ROOT.parent
    out = [PROJECT_ROOT / "suite", PROJECT_ROOT / "runs", PROJECT_ROOT / "analysis", PROJECT_ROOT / "reviews",
           PROJECT_ROOT / "harness" / "_scratch", PROJECT_ROOT / "harness" / "evidence",
           PROJECT_ROOT / "harness" / "measure", repo / ".git", REAL_HOME / ".ssh", REAL_HOME / ".claude",
           REAL_HOME / ".codex", REAL_HOME / ".cursor", REAL_HOME / "Library" / "Application Support" / "Claude",
           SESSION_SCRATCH]
    if box is not None:
        out.append(Path(box).parent)                       # other runs' boxes
    return [str(p) for p in out]


def code_read() -> list[str]:
    """The code and data a run needs from this checkout and from the machine: the conda environment, harness/,
    src/ and the LAMMPS potentials library. Not the project root, not env/ as a whole, not the home directory."""
    return [os.path.realpath(sys.prefix), str(HARNESS_DIR), str(SRC_DIR), str(ENV_DIR / "lammps-src" / "potentials")]


def policy(out_dir: Path | None, box: Path, task_dir: Path, model_public: dict | None,
           extra_read: tuple = (), result_socket: Path | None = None) -> dict:
    """Everything the profile denies and allows, as data (recorded in the manifest).

    out_dir None: no run directory at all (the final reporting step, which runs on a copy). model_public None: no
    model endpoint is reachable (harness.rerun, the reporting step). extra_read: further folders to read (arm CC's
    executable)."""
    repo = PROJECT_ROOT.parent
    box = Path(box)
    suite_tasks = PROJECT_ROOT / "suite" / "tasks"
    task_dir = Path(task_dir).resolve()
    read_allow_back = [str(box)]
    if out_dir is not None:
        read_allow_back.insert(0, str(out_dir))
    if task_dir.parent == suite_tasks.resolve():
        read_allow_back.append(str(task_dir))
    endpoint = model_endpoint(model_public) if model_public is not None else None
    if endpoint is None:
        net = []
    elif endpoint["loopback"]:
        net = [f"localhost:{endpoint['port']}"]
    else:
        net = [f"*:{endpoint['port']}", "unix-socket /private/var/run/mDNSResponder (DNS)"]
    run_files = [str(Path(out_dir) / n) for n in RUN_DIR_WRITE_FILES] if out_dir is not None else []
    run_folders = [str(Path(out_dir) / n) for n in RUN_DIR_WRITE_FOLDERS] if out_dir is not None else []
    return {
        "read_allow": [*SYSTEM_READ, *code_read(), *[str(p) for p in extra_read]],
        "read_allow_literal": ["/"],          # the root folder's own listing: every program's start-up reads it
        "read_deny": protected_read_deny(box),
        "read_deny_regex": [
            "^" + _rx(str(PROJECT_ROOT)) + "/.*/private(/|$)",          # any private/ directory in the project
            "^" + _rx(str(repo)) + "/[^/]*sessions[^/]*\\.tar\\.gz$",    # packaged agent session logs
        ],
        "read_allow_back": read_allow_back,
        "write_allow": [str(box)],
        # neither removed, renamed nor changed in mode or flags: the box, its folders, the run directory's folders
        "write_protected_folders": [str(box), *[str(box / f) for f in BOX_FOLDERS],
                                    *([str(Path(out_dir) / n) for n in RUN_DIR_WRITE_FOLDERS] if out_dir is not None else [])],
        "write_allow_dev": [*DEV_WRITE_LITERALS, *DEV_WRITE_REGEX],
        "write_allow_in_run_dir": run_files + run_folders,
        "append_only": [str(Path(out_dir) / EVENTS_NAME)] if out_dir is not None else [],
        "process_info": "other processes' arguments, environment and open files are unreadable",
        "signals": "only to processes in the same sandbox (the run's own)",
        "launchservices": "denied (mach-lookup " + ", ".join(p + "*" for p in LAUNCHSERVICES_PREFIXES) + "; Apple Events)",
        "network_outbound_allow": net + [f"localhost:{PMIX_PORT_BASE}-{PMIX_PORT_BASE + PMIX_PORT_COUNT - 1} (MPI PMIx server)"],
        "network_bind_deny": [f"*:{endpoint['port']}"] if endpoint else [],
        "result_socket": str(result_socket) if result_socket else None,
        "model_endpoint": endpoint,
    }


def profile_text(pol: dict) -> str:
    """The sandbox-exec profile for a policy. Later rules win over earlier ones for the same operation."""
    lines = ["(version 1)", "(allow default)"]
    # Reads: nothing, then metadata everywhere (path resolution), then the allow list, then the protected places
    # inside it, then the run's own folders back.
    lines.append("(deny file-read*)")
    lines.append("(allow file-read-metadata)")
    for p in pol["read_allow"]:
        for q in _both(p):
            lines.append(f'(allow file-read* (subpath "{q}"))')
    for p in pol.get("read_allow_literal", []):
        lines.append(f'(allow file-read* (literal "{p}"))')
    for p in pol["read_deny"]:
        for q in _both(p):
            lines.append(f'(deny file-read* (subpath "{q}"))')
    for r in pol["read_deny_regex"]:
        lines.append(f'(deny file-read* (regex #"{r}"))')
    for p in pol["read_allow_back"]:
        for q in _both(p):
            lines.append(f'(allow file-read* (subpath "{q}"))')
    # Metadata only (stat, no listing, no contents) on the ancestors of what is allowed back, where a protected
    # folder above them denies it: path resolution in some libraries (SQLite, for one) stats each parent.
    ancestors = set()
    for p in pol["read_allow_back"]:
        for q in _both(p):
            ancestors.update(str(a) for a in Path(q).parents)
    for a in sorted(ancestors):
        lines.append(f'(allow file-read-metadata (literal "{a}"))')
    # Writes: nowhere, then the box, the /dev nodes and the listed parts of the run directory.
    lines.append("(deny file-write*)")
    for p in pol["write_allow"]:
        for q in _both(p):
            lines.append(f'(allow file-write* (subpath "{q}"))')
    for p in pol["write_allow_dev"]:
        if p.startswith("^"):
            lines.append(f'(allow file-write* (regex #"{p}"))')
        else:
            lines.append(f'(allow file-write* (literal "{p}"))')
    for p in pol["write_allow_in_run_dir"]:
        for q in _both(p):
            kind = "subpath" if Path(q).name in RUN_DIR_WRITE_FOLDERS else "literal"
            lines.append(f'(allow file-write* ({kind} "{q}"))')
    # The box, its folders and the run directory's folders stay where the harness made them (R1 re-check 3).
    protected = [q for p in pol.get("write_protected_folders", []) for q in _both(p)]
    if protected:
        lines.append(f"(deny {' '.join(PROTECTED_FOLDER_OPS)} " + " ".join(f'(literal "{q}")' for q in protected) + ")")
    for p in pol["append_only"]:          # the file also carries the append-only flag (harness.records)
        for q in _both(p):
            lines.append(f'(allow file-write-data (literal "{q}"))')
    # Other processes: no reading of their records (the two rules work together: neither alone stops a
    # KERN_PROCARGS2 read, measured 2026-11-27).
    lines.append("(deny process-info* (target others))")
    lines.append('(deny sysctl-read (sysctl-name-prefix "kern.procargs"))')
    # Signals only within the run's own sandbox: the guard can still stop its LAMMPS group, a run cannot signal
    # the user's processes or another run (R1 re-check 2, finding 5; the reviewer's rule, signal_rule_test.json).
    lines.append("(deny signal)")
    lines.append("(allow signal (target same-sandbox))")
    # No LaunchServices, no Apple Events: launchd would start the program outside the sandbox (finding 1).
    lines.append("(deny mach-lookup " + " ".join(f'(global-name-prefix "{p}")' for p in LAUNCHSERVICES_PREFIXES) + ")")
    lines.append("(deny appleevent-send)")
    ep = pol["model_endpoint"]
    lines.append("(deny network-outbound)")
    if ep is None:
        pass
    elif ep["loopback"]:
        lines.append(f'(allow network-outbound (remote ip "localhost:{ep["port"]}"))')
    else:   # a hosted endpoint: its port on any address, and the DNS resolver (unverified: no hosted path yet)
        lines.append(f'(allow network-outbound (remote ip "*:{ep["port"]}"))')
        lines.append('(allow network-outbound (remote unix-socket (path-literal "/private/var/run/mDNSResponder")))')
    for port in range(PMIX_PORT_BASE, PMIX_PORT_BASE + PMIX_PORT_COUNT):
        lines.append(f'(allow network-outbound (remote ip "localhost:{port}"))')
    if pol.get("result_socket"):          # the worker's report channel (harness.events.ResultServer)
        for q in _both(pol["result_socket"]):
            lines.append(f'(allow network-outbound (remote unix-socket (path-literal "{q}")))')
    # No listening on the model's port: a run (or anything it left behind) could otherwise take it while the tunnel
    # is down, and later runs would talk to it (finding 10). A blanket bind rule breaks MPI's out-of-band channel.
    for spec in pol.get("network_bind_deny", []):
        lines.append(f'(deny network-bind (local ip "{spec}"))')
    return "\n".join(lines) + "\n"


def wrap_command(profile_path: Path | None) -> list[str]:
    """Command prefix that runs a program under the kernel sandbox (empty when the sandbox is off)."""
    return [SANDBOX_EXEC, "-f", str(profile_path)] if profile_path else []


def make_sandbox(run_id: str, root: str | None = None) -> Path:
    """Create the box outside the repository; returns <root>/<run_id> with work/, home/, tmp/ and mplconfig/."""
    base = Path(os.path.realpath(Path(root) if root else default_sandbox_root()))
    for forbidden in (PROJECT_ROOT.parent, SESSION_SCRATCH):
        try:
            base.relative_to(os.path.realpath(forbidden))
        except ValueError:
            continue
        raise ValueError(f"the sandbox root {base} is inside {forbidden}; choose a directory outside it")
    box = base / run_id
    base.mkdir(parents=True, exist_ok=True)
    (base / SENTINEL_NAME).mkdir(exist_ok=True)
    cache = ensure_font_cache(base)
    # Never reuse or delete an existing box: two runs given one name is an error, not a shared folder (R1 re-check,
    # finding 4; run ids carry a random suffix, so this should not happen).
    box.mkdir()
    for sub in BOX_FOLDERS:
        (box / sub).mkdir()
    # matplotlib's font cache: built by the harness (ensure_font_cache), never by a run, and only matplotlib's own
    # file name is copied, so nothing passes from one run to the next (R1 re-check 2, finding 9)
    for f in font_cache_files(cache):
        shutil.copy2(f, box / "mplconfig" / f.name)
    return box


FONT_CACHE_RE = r"^fontlist-v[0-9][0-9.]*\.json$"     # matplotlib 3.11 writes fontlist-v3.11.0.json


def font_cache_files(cache: Path) -> list[Path]:
    import re

    if not cache.is_dir():
        return []
    return sorted(f for f in cache.iterdir() if re.match(FONT_CACHE_RE, f.name) and not f.is_symlink() and f.is_file())


def ensure_font_cache(base: Path) -> Path:
    """<sandbox root>/_fontcache with matplotlib's font cache, built once per sandbox root by a process the harness
    starts for that alone (under the same kind of profile as a run, so the cache lists the fonts a run can read).
    Until R1 re-check 2 the first run's own cache was kept, which let a run plant a file for every later run
    (finding 9). Never fatal: without a cache, matplotlib builds one in each box, as before."""
    cache = Path(base) / FONT_CACHE_NAME
    if font_cache_files(cache):
        return cache
    import secrets

    build = Path(base) / f"_mplconfig_build_{secrets.token_hex(3)}"
    try:
        build.mkdir()
        for sub in BOX_FOLDERS:                # the build folder is a box like any other (writable below these)
            (build / sub).mkdir()
        cmd = [sys.executable, "-I", "-c", "import matplotlib.font_manager"]
        if kernel_sandbox_available():
            (build / "build.sb").write_text(profile_text(policy(None, build, build, None)))
            cmd = [*wrap_command(build / "build.sb"), *cmd]
        env = {"PATH": "/usr/bin:/bin", "HOME": str(build / "home"), "TMPDIR": str(build / "tmp"),
               "MPLCONFIGDIR": str(build / "mplconfig"),
               "MPLBACKEND": "Agg", "LANG": "en_US.UTF-8"}
        subprocess.run(cmd, env=env, cwd=build / "work", capture_output=True, timeout=300, stdin=subprocess.DEVNULL,
                       start_new_session=True)
        made = font_cache_files(build / "mplconfig")
        if made:
            cache.mkdir(exist_ok=True)
            for f in made:
                tmp = cache / f".{f.name}.{secrets.token_hex(3)}"
                shutil.copy2(f, tmp)
                os.replace(tmp, cache / f.name)          # two first runs at once: each copy is whole
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        shutil.rmtree(build, ignore_errors=True)
    return cache


def env_prefix() -> Path:
    """The conda environment that runs the harness (LAMMPS and URSA live in it)."""
    return Path(sys.prefix)


def make_guard_bin(out_dir: Path, settings: dict) -> Path:
    """The run's bin/ directory: mpirun, mpiexec, lmp, lmp_mpi as links to the guard, and guard.json beside them.
    It is read-only inside the sandbox, so its settings cannot be changed by the agent."""
    bin_dir = Path(out_dir) / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    for name in SHIM_NAMES:
        link = bin_dir / name
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(HARNESS_DIR / "guard.py")
    prefix = env_prefix()
    (bin_dir / "guard.json").write_text(json.dumps({
        "events_file": str(Path(out_dir) / "events.jsonl"),
        "runs_dir": str(Path(out_dir) / "lammps_runs"),
        "pgid_file": str(Path(out_dir) / ".lammps_pgid"),
        "run_budget": settings["run_budget"],
        "lammps_timeout_s": settings["lammps_timeout_s"],
        "real_mpirun": str(prefix / "bin" / "mpirun"),
        "real_lmp": str(prefix / "bin" / "lmp"),
        "pmix_ports": [PMIX_PORT_BASE, PMIX_PORT_BASE + PMIX_PORT_COUNT],
        "mpi_env": MPI_ENV,
    }, indent=2) + "\n")
    return bin_dir


def make_pylib(out_dir: Path) -> Path:
    """<run dir>/pylib/harness -> harness/: the import path of the agent's Python. The project root itself is not
    readable inside the sandbox (Python lists each import-path folder), so the harness package is reached through
    this link (read-only inside the sandbox, like everything in the run directory the agent does not write)."""
    lib = Path(out_dir) / "pylib"
    lib.mkdir(parents=True, exist_ok=True)
    link = lib / "harness"
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(HARNESS_DIR)
    return lib


def agent_environment(box: Path, out_dir: Path, settings: dict, tiktoken_cache: Path | None = None,
                      run_token: str | None = None) -> dict:
    """The environment of the agent process: a short PATH with the run's guard first, a private HOME and TMPDIR,
    the LAMMPS potentials library and MPI's shared-memory settings. Nothing is inherited from the caller, and no
    key: the worker gets the model key on a pipe. MDDR_TOKEN marks every process started in the run, so the
    harness can find and stop the ones that outlive it (R1 re-check, finding 6)."""
    prefix = env_prefix()
    env = {
        "PATH": os.pathsep.join([str(Path(out_dir) / "bin"), str(prefix / "bin"), "/usr/bin", "/bin", "/usr/sbin", "/sbin"]),
        "HOME": str(box / "home"),
        "TMPDIR": str(box / "tmp"),
        "LANG": "en_US.UTF-8",
        "PYTHONPATH": os.pathsep.join([str(make_pylib(out_dir)), str(SRC_DIR)]),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
        "MPLBACKEND": "Agg",
        "MPLCONFIGDIR": str(box / "mplconfig"),
        "OMP_NUM_THREADS": "1",
        "LAMMPS_POTENTIALS": str(ENV_DIR / "lammps-src" / "potentials"),
        "URSA_CACHE_HOME": str(Path(out_dir) / "ursa_cache"),
        "URSA_COMMAND_TIMEOUT_SECONDS": str(settings["lammps_timeout_s"]),
        "MDDR_EVENTS_FILE": str(Path(out_dir) / "events.jsonl"),
        **MPI_ENV,
    }
    if tiktoken_cache:
        env["TIKTOKEN_CACHE_DIR"] = str(tiktoken_cache)
    if run_token:
        env["MDDR_TOKEN"] = run_token
    return env


# -- processes that outlive a run (R1 re-check, finding 6) --------------------------------------------------------
def _procargs(pid: int) -> bytes | None:
    """The kernel's record of a process's arguments and starting environment (KERN_PROCARGS2), or None. Read by
    the harness, outside the sandbox; never logged."""
    import ctypes
    import ctypes.util

    libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    argmax = ctypes.c_int(0)
    size = ctypes.c_size_t(ctypes.sizeof(argmax))
    if libc.sysctl((ctypes.c_int * 2)(1, 8), 2, ctypes.byref(argmax), ctypes.byref(size), None, 0) != 0:
        return None
    buf = ctypes.create_string_buffer(argmax.value)
    size = ctypes.c_size_t(argmax.value)
    if libc.sysctl((ctypes.c_int * 3)(1, 49, int(pid)), 3, buf, ctypes.byref(size), None, 0) != 0:
        return None
    return buf.raw[: size.value]


def _all_pids() -> list[int]:
    import ctypes

    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    n = lib.proc_listallpids(None, 0)
    arr = (ctypes.c_int * (n + 256))()
    n = lib.proc_listallpids(arr, ctypes.sizeof(arr))
    return [arr[i] for i in range(max(n, 0)) if arr[i] > 0]


def token_processes(token: str) -> list[int]:
    """This user's processes whose starting environment carries MDDR_TOKEN=<token>. The kernel does not show the
    environment of the system's own programs (/bin/sh, /bin/sleep) to other processes, so those are found by
    DescendantTracker instead."""
    if sys.platform != "darwin" or not token:
        return []
    needle = f"MDDR_TOKEN={token}".encode() + b"\0"
    me, out = os.getpid(), []
    for pid in _all_pids():
        if pid == me:
            continue
        rec = _procargs(pid)
        if rec and needle in rec + b"\0":
            out.append(pid)
    return sorted(out)


def stop_token_processes(token: str, grace_s: float = 5.0) -> list[int]:
    """SIGTERM, then SIGKILL after grace_s, every process carrying the run's token; returns the pids signalled."""
    import signal
    import time

    signalled: list[int] = []
    t0, sig = time.time(), signal.SIGTERM
    while True:
        pids = token_processes(token)
        if not pids or time.time() - t0 > grace_s + 5:
            return signalled
        if time.time() - t0 > grace_s:
            sig = signal.SIGKILL
        for pid in pids:
            try:
                os.kill(pid, sig)
                if pid not in signalled:
                    signalled.append(pid)
            except (ProcessLookupError, PermissionError):
                pass
        time.sleep(0.3)


def free_loopback_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class DescendantTracker:
    """Every process descended from the agent process, seen while the run goes on (R1 re-check, finding 6).

    A process the run starts in a new session is re-parented to launchd once its parent exits, and then nothing
    links it to the run. So run_task polls the process table (every 0.5 s, `ps`) and remembers every descendant of
    the agent process, and of any process it already remembers, with its command name. At the end, the ones
    still alive with the same name are stopped. A process that detaches within one polling interval of being
    started (a double fork) can be missed; the token and the box sweep may still find it.

    Since R1 re-check 4 (finding B) a remembered pid counts only while it is the same process: its parent when first
    seen and its start time (to the microsecond, from the kernel) are recorded, and alive() and owns() compare the
    start time. A run can recycle every pid in about 20 s, so a pid alone could name an unrelated process of the
    user. run_task uses the tracker only without the kernel sandbox; with it, the membership sweep stops the run's
    processes and the tracker is not started."""

    def __init__(self, root_pid: int, interval_s: float = 0.5):
        import threading

        self.root, self.interval = int(root_pid), interval_s
        self.seen: dict[int, str] = {}
        self.started: dict[int, int] = {}          # pid -> start time in microseconds, when first seen
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    @staticmethod
    def table() -> dict[int, tuple[int, str]]:
        try:
            out = subprocess.run(["/bin/ps", "-A", "-o", "pid=,ppid=,comm="], capture_output=True, text=True, timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            return {}
        rows = {}
        for line in out.splitlines():
            parts = line.split(None, 2)
            if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
                rows[int(parts[0])] = (int(parts[1]), parts[2])
        return rows

    def poll(self) -> None:
        rows = self.table()
        known = {self.root, *self.seen}
        changed = True
        while changed:
            changed = False
            for pid, (ppid, comm) in rows.items():
                if ppid in known and pid not in known:
                    info = process_identity(pid)
                    if info is None or info[0] != ppid:      # gone, or no longer the process ps listed
                        continue
                    known.add(pid)
                    self.seen[pid] = comm
                    self.started[pid] = info[1]
                    changed = True

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.poll()
            self._stop.wait(self.interval)

    def start(self) -> "DescendantTracker":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=30)
        self.poll()

    def same(self, pid: int) -> bool:
        """pid is still the process seen then: same start time."""
        info = process_identity(pid)
        return pid in self.started and info is not None and info[1] == self.started[pid]

    def alive(self) -> list[int]:
        rows = self.table()
        return sorted(pid for pid, comm in self.seen.items() if pid in rows and rows[pid][1] == comm and self.same(pid))

    def owns(self, pgid: int) -> bool:
        """A process group the run made: its leader was seen and is still the same process."""
        return pgid in self.seen and self.same(pgid)


def process_identity(pid: int) -> tuple[int, int] | None:
    """(parent pid, start time in microseconds) from proc_pidinfo(PROC_PIDTBSDINFO), or None when the process is
    gone or cannot be read. Offsets from <sys/proc_info.h>, struct proc_bsdinfo (136 bytes)."""
    import ctypes
    import struct

    global _libproc
    if _libproc is None:
        _libproc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        _libproc.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
        _libproc.proc_pidinfo.restype = ctypes.c_int
    buf = ctypes.create_string_buffer(136)
    if _libproc.proc_pidinfo(int(pid), 3, 0, buf, 136) != 136:
        return None
    ppid = struct.unpack_from("I", buf.raw, 16)[0]
    sec, usec = struct.unpack_from("QQ", buf.raw, 120)
    return ppid, sec * 1_000_000 + usec


_libproc = None


def stop_pids(pids, grace_s: float = 5.0) -> list[int]:
    """SIGTERM, then SIGKILL after grace_s, each pid still alive; returns those signalled."""
    import signal
    import time

    signalled: list[int] = []
    pids = list(pids)
    t0, sig = time.time(), signal.SIGTERM
    while pids and time.time() - t0 <= grace_s + 5:
        if time.time() - t0 > grace_s:
            sig = signal.SIGKILL
        still = []
        for pid in pids:
            try:
                os.kill(pid, sig)
                still.append(pid)
                if pid not in signalled:
                    signalled.append(pid)
            except ProcessLookupError:
                pass
            except PermissionError:
                pass
        pids = still
        time.sleep(0.3)
    return signalled


# -- every process of a run, by its kernel sandbox (R1 re-check 2, finding 2; R1 re-check 3) -----------------------
SBCHECK = ENV_DIR / "sbcheck" / "sbsweep"          # (the name SBCHECK is kept for the reviewer's probes)


class SweepError(RuntimeError):
    """The sweep could not run, or was refused: never read as "no process left" (R1 re-check 3, finding 3)."""


def sbcheck_available() -> bool:
    return SBCHECK.is_file() and os.access(SBCHECK, os.X_OK)


def sbcheck_sha256() -> str | None:
    if not SBCHECK.is_file():
        return None
    import hashlib

    return hashlib.sha256(SBCHECK.read_bytes()).hexdigest()


def result_socket_path(box: Path) -> Path:
    """Where the worker's report socket goes: <sandbox root>/_s/<random>.sock (the sandbox root is not writable by
    any run, so no run can replace it). A Unix socket path must be short (104 bytes on macOS); with a sandbox root
    whose path is too long, a folder of its own under /private/tmp is used instead."""
    import secrets
    import tempfile

    name = f"{secrets.token_hex(6)}.sock"
    folder = Path(os.path.realpath(Path(box).parent)) / "_s"
    if len(str(folder / name)) > 100:
        return Path(tempfile.mkdtemp(prefix="mddr-s-", dir="/private/tmp")) / name
    folder.mkdir(exist_ok=True)
    return folder / name


def box_identity(box: Path) -> str:
    """"<device>:<inode>" of the box folder as the harness created it (lstat: never through a link)."""
    st = os.lstat(box)
    return f"{st.st_dev}:{st.st_ino}"


def box_intact(box: Path, ident: str | None) -> bool:
    """The box is a real folder (not a link) and, when ident is given, the very folder the harness created."""
    import stat as stat_

    try:
        st = os.lstat(box)
    except OSError:
        return False
    return stat_.S_ISDIR(st.st_mode) and (ident is None or f"{st.st_dev}:{st.st_ino}" == ident)


def _helper(args: list[str], timeout_s: float) -> tuple[dict, int]:
    """Run env/sbcheck/sbsweep; fail closed: anything but exit 0 or 1 with one JSON object is a SweepError."""
    if not sbcheck_available():
        raise SweepError(f"{SBCHECK} is missing: build it with `bash env/sbcheck/build.sh`")
    try:
        p = subprocess.run([str(SBCHECK), *args], capture_output=True, text=True, timeout=timeout_s,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        raise SweepError(f"sbcheck could not run: {type(e).__name__}: {e}") from e
    lines = [ln for ln in (p.stdout or "").splitlines() if ln.strip()]
    if p.returncode not in (0, 1) or not lines:
        raise SweepError(f"sbcheck exit {p.returncode}: {(p.stderr or '').strip()[-300:] or 'no output'}")
    try:
        obj = json.loads(lines[-1])
    except json.JSONDecodeError as e:
        raise SweepError(f"sbcheck printed no result: {lines[-1][:200]!r}") from e
    if not isinstance(obj, dict):
        raise SweepError("sbcheck printed no result")
    return obj, p.returncode


def _paths(box: Path, ident: str | None) -> list[str]:
    box = Path(box)
    if not box_intact(box, ident):
        raise SweepError(f"{box} is not the box the harness created (a link, missing, or another folder); "
                         "no process was looked at")
    return [str(box), str(box.parent / SENTINEL_NAME)]


def sandbox_members(box: Path, ident: str | None = None) -> list[int]:
    """The processes in this run's sandbox (list only; nothing is signalled): sandboxed, allowed to read the run's
    box (only this run's profile allows that: every profile denies the other boxes) and not allowed to read the
    sandbox root's sentinel folder (every run's profile denies it; other applications' sandboxes, which may read
    both, are left out). The reviewer's test (R1 re-check 2). A process cannot leave its sandbox or apply another
    (sandbox_apply is refused inside one), so nothing the run starts escapes this, whatever its ancestry,
    environment or working directory.

    The helper refuses (SweepError) unless the box is a real folder directly inside the sandbox root (and, with
    ident, the folder the harness created): a path that ordinary programs of the user may read is never a marker."""
    box_s, sentinel = _paths(box, ident)
    obj, _ = _helper(["list", box_s, sentinel, *([ident] if ident else [])], timeout_s=60)
    return [int(x) for x in obj.get("members", [])]


def stop_sandbox_members(box: Path, ident: str | None = None, limit_s: float = 15.0, attempts: int = 3) -> dict:
    """Stop every process in the run's sandbox: the helper lists processes itself (no `ps`), sends SIGSTOP to each
    member the moment it finds it, so a process that changes its pid by forking cannot outrun it, and SIGKILLs them
    all once three passes find nothing new (R1 re-check 3, finding 2; the reviewer's method). Returns
    {"stopped": [pids], "left": [pids], "passes": n}. A sweep that cannot run, prints nothing or is refused is
    tried again `attempts` times and then raises SweepError: it is never taken as "nothing left" (finding 3)."""
    import time

    last = None
    for i in range(max(1, attempts)):
        try:
            box_s, sentinel = _paths(box, ident)
            obj, _ = _helper(["stop", box_s, sentinel, str(limit_s), *([ident] if ident else [])],
                             timeout_s=limit_s + 30)
            return {"stopped": [int(x) for x in obj.get("stopped", [])], "left": [int(x) for x in obj.get("left", [])],
                    "passes": obj.get("passes")}
        except SweepError as e:
            last = e
            if i + 1 < attempts:
                time.sleep(1.0)
    raise last
