"""Settings shared by every arm, and the hashes that prove two runs used the same configuration.

The settings are deliberately few. They are the same for B0, B1, B2, D1, D2 and CC within a run of record; the
only thing that differs between B1, B2, D1 and D2 is the verification hook.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent          # project_md_dr/
HARNESS_DIR = Path(__file__).resolve().parent
SRC_DIR = PROJECT_ROOT / "src"                                 # holds md_doctor/, the implementer's package
ENV_DIR = PROJECT_ROOT / "env"

ARMS = ("B0", "B1", "B2", "D1", "D2", "CC")
HOOK_ARMS = ("B1", "B2", "D1", "D2")                            # the arms that go through the verbatim entry + hook

# The fault-family vocabulary an agent may name in its diagnosis (PLAN.md section 3), plus "none".
FAULT_FAMILIES = (
    "units_parameters",
    "force_field",
    "integration_stability",
    "ensemble_thermostat",
    "initialization",
    "equilibration",
    "sampling_uncertainty",
    "analysis_extraction",
    "none",
)


@dataclasses.dataclass(frozen=True)
class Settings:
    """Everything about a run that is not the task, the arm, the model or the seed."""

    run_budget: int = 6              # LAMMPS runs allowed per task, whoever starts them (first run included)
    max_revisions: int = 3           # verification rounds that may change files (the hook is called once more after)
    lammps_timeout_s: int = 600      # wall-clock limit of one LAMMPS run
    task_timeout_s: int = 3600       # wall-clock limit of the whole task (agent part)
    analysis_timeout_s: int = 120    # wall-clock limit of one `python analyze.py`
    mpi_procs: int = 4               # mpirun -np
    summarize: bool = False          # run LammpsAgent's summary step (an embedded execution agent); see README
    kernel_sandbox: bool = True      # run the agent under sandbox-exec with the private paths unreadable

    def as_dict(self) -> dict:
        return dataclasses.asdict(self)

    @classmethod
    def from_overrides(cls, **overrides) -> "Settings":
        clean = {k: v for k, v in overrides.items() if v is not None}
        return cls(**clean)


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def tree_hash(root: Path, suffixes=(".py", ".json", ".sh", ".txt", ".lammps"), skip=()) -> str | None:
    """Hash of the source files under root (relative path + content), ignoring caches and scratch output."""
    if not root.exists():
        return None
    h = hashlib.sha256()
    skip_parts = {"__pycache__", "_scratch", ".state", *skip}
    for p in sorted(root.rglob("*")):
        if not p.is_file() or skip_parts & set(p.parts):
            continue
        if p.suffix not in suffixes and p.name not in ("mpirun", "lmp", "lmp_mpi"):
            continue
        h.update(str(p.relative_to(root)).encode() + b"\0")
        h.update(p.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


CACHE_PARTS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".ipynb_checkpoints"}
CACHE_NAMES = {".DS_Store"}


def source_tree(root: Path) -> dict | None:
    """Every file under root except caches (review R1, finding 10): {"hash", "files": [{"path", "sha256"}]}.
    Any file type counts, so a prompt kept in a .md or .yaml file is covered."""
    root = Path(root)
    if not root.exists():
        return None
    files = []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if not p.is_file() or CACHE_PARTS & set(rel.parts) or p.name in CACHE_NAMES or p.suffix in (".pyc", ".pyo"):
            continue
        files.append({"path": str(rel), "sha256": sha256_file(p)})
    return {"hash": sha256_text(canonical(files)), "files": files}


def harness_source_hash() -> str:
    """Hash of the harness's own code: the Python files of the package and the guard's shims. The toy task, the
    model configurations (hashed separately as part of the model), test fixtures, saved evidence, measurement
    drivers (harness/measure/, since the R1 re-check) and scratch output are not part of it."""
    return tree_hash(HARNESS_DIR, suffixes=(".py",), skip=("toy", "models", "testing", "evidence", "measure"))


def git_commit(path: Path = PROJECT_ROOT) -> dict:
    """The repository commit and whether harness/ or src/ have uncommitted changes (for the manifest)."""
    def git(*args):
        try:
            return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, timeout=20).stdout.strip()
        except Exception:
            return ""
    return {
        "commit": git("rev-parse", "HEAD") or None,
        "branch": git("rev-parse", "--abbrev-ref", "HEAD") or None,
        "dirty_harness_or_src": bool(git("status", "--porcelain", "--", "harness", "src", "env")),
    }


# Packages whose installed files decide what a run does: their versions are recorded, and every installed file of
# theirs is hashed (packages_sha256), so an edit inside site-packages or a reinstall shows (R1 re-check 2, Part 3).
# Any installed distribution whose name starts with langchain or langgraph is added to these.
VERSIONED_PACKAGES = ("ursa-ai", "langchain", "langchain-core", "langchain-openai", "langchain-anthropic", "langgraph",
                      "openai", "httpx", "httpcore", "tiktoken", "pydantic", "pydantic-core", "atomman", "numpy",
                      "scipy", "pandas", "matplotlib")


def _packages() -> list[str]:
    from importlib import metadata

    names = set(VERSIONED_PACKAGES)
    for d in metadata.distributions():
        n = (d.metadata["Name"] or "").lower().replace("_", "-")
        if n.startswith(("langchain", "langgraph")):
            names.add(n)
    return sorted(names)


def packages_fingerprint(names) -> str:
    """sha256 over every installed file (code and libraries) of the named distributions, path and content."""
    from importlib import metadata

    h = hashlib.sha256()
    for name in names:
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            h.update(f"{name}:absent\0".encode())
            continue
        h.update(f"{name}=={dist.version}\0".encode())
        for f in sorted(dist.files or [], key=str):
            if f.suffix not in (".py", ".so", ".dylib", ".pyd"):
                continue
            path = Path(dist.locate_file(f))
            if path.is_file():
                h.update(str(f).encode() + b"\0")
                h.update(hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()


def lammps_fingerprint(env_prefix: Path) -> str | None:
    """sha256 of the LAMMPS executable and its libraries (a rebuild of the same version shows)."""
    files = [Path(env_prefix) / "bin" / "lmp", *sorted((Path(env_prefix) / "lib").glob("liblammps*"))]
    files = [f for f in files if f.is_file()]
    if not files:
        return None
    h = hashlib.sha256()
    for f in files:
        h.update(f.name.encode() + b"\0" + hashlib.sha256(f.resolve().read_bytes()).digest())
    return h.hexdigest()


def tool_versions(env_prefix: Path) -> dict:
    """Versions of the pieces that decide what a run does, and fingerprints of what is installed."""
    from importlib import metadata

    out = {}
    names = _packages()
    for pkg in names:
        try:
            out[pkg] = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            out[pkg] = None
    out["packages_sha256"] = packages_fingerprint(names)
    out["lammps_sha256"] = lammps_fingerprint(env_prefix)
    pot = ENV_DIR / "lammps-src" / "potentials"
    out["potentials_sha256"] = source_tree(pot)["hash"] if pot.is_dir() else None
    helper = ENV_DIR / "sbcheck" / "sbsweep"         # the end-of-run sweep (R1 re-check 3: in config_hash)
    out["sbcheck_sha256"] = sha256_file(helper) if helper.is_file() else None
    try:
        head = subprocess.run([str(env_prefix / "bin" / "lmp"), "-h"], capture_output=True, text=True, timeout=30).stdout
        out["lammps"] = next((ln.strip() for ln in head.splitlines() if "Large-scale Atomic" in ln), None)
    except Exception:
        out["lammps"] = None
    try:
        out["mpirun"] = subprocess.run([str(env_prefix / "bin" / "mpirun"), "--version"], capture_output=True, text=True, timeout=30).stdout.splitlines()[0]
    except Exception:
        out["mpirun"] = None
    import platform
    import sys

    out["python"] = sys.version.split()[0]
    out["platform"] = platform.platform()
    out["cpu_count"] = os.cpu_count()
    return out


# Fields of the server description (model.server) that name one GPU job, not what the server does: kept in the
# manifest, left out of config_hash (R1 re-check, finding 8). What stays in: SGLang commit and dirty files, the flags
# file's hash, the engine description and weights revision, the served model id, and any script hashes.
SERVER_INSTANCE_FIELDS = ("recorded", "job_id", "node", "remote_port", "sglang_clone", "flags_file", "submitted",
                          "started", "host", "hostname", "pid")


def hashed_model(model_public: dict) -> dict:
    """The model configuration as config_hash sees it: the server description without its instance fields."""
    out = dict(model_public)
    if isinstance(out.get("server"), dict):
        out["server"] = {k: v for k, v in out["server"].items() if k not in SERVER_INSTANCE_FIELDS}
    return out


def config_hash(settings: Settings, model_public: dict, versions: dict) -> str:
    """One hash for everything the arms share: settings, model configuration, tool versions, harness source.

    Two runs with the same config_hash differ only in arm, hook, task and seed. The hook's own source is hashed
    separately (hook_source_hash) so B1, B2, D1 and D2 can be shown to share this hash.
    """
    shared_versions = {k: v for k, v in versions.items() if k not in ("platform", "cpu_count")}
    return sha256_text(canonical({
        "settings": settings.as_dict(),
        "model": hashed_model(model_public),
        "versions": shared_versions,
        "harness_source": harness_source_hash(),
    }))
