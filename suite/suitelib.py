"""Shared code of suite/validate.py, suite/score.py and the suite builder's private tools.

Nothing here knows any task's fault. It knows how to:
  * load a task's public folder and its private half,
  * run a LAMMPS script with a given velocity seed, one job at a time, and run an analyze.py on the outputs under
    the harness's reporting contract,
  * apply the suite's one tolerance rule.

Run everything from the project root (project_md_dr/) with the mddr environment's Python.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
import shutil
import signal
import statistics
import subprocess
import sys
import time
from pathlib import Path

SUITE = Path(__file__).resolve().parent
PROJECT = SUITE.parent
TASKS = SUITE / "tasks"
PRIVATE = SUITE / "private"
PREFIX = Path(os.environ.get("MDDR_ENV_PREFIX", Path.home() / "miniconda3" / "envs" / "mddr"))
PYTHON = str(PREFIX / "bin" / "python")
MPIRUN = str(PREFIX / "bin" / "mpirun")
LMP = str(PREFIX / "bin" / "lmp")
POTENTIALS = PROJECT / "env" / "lammps-src" / "potentials"
LOCK = SUITE / "_work" / ".lmp.lock"      # in the uncommitted working folder: a run writes nothing under private/

# The shared limits of every arm (harness/settings.py); the suite is validated under the same ones.
MPI_PROCS = 4
LAMMPS_TIMEOUT_S = 600
ANALYSIS_TIMEOUT_S = 120

FAMILIES = ("units_parameters", "force_field", "integration_stability", "ensemble_thermostat", "initialization",
            "equilibration", "sampling_uncertainty", "analysis_extraction")
TIERS = ("warning", "script", "log", "outputs", "analysis")

# ---------------------------------------------------------------------------------------------------------------
# The tolerance rule. One rule for every task; its floor depends on the kind of property.
# ---------------------------------------------------------------------------------------------------------------
TOL_K = 5.0          # multiples of the seed-to-seed standard deviation of the correct twin
TOL_FLOOR = 0.002    # relative floor, 0.2 % of |reference|: every property not named below
ENERGY_FLOOR_KT = 0.01      # potential energy per atom: 0.01 k_B T at the temperature the statement gives
CRYSTAL_FLOOR = 0.0002      # lattice constants and densities of crystals: 0.02 % of |reference|
FLOOR_KINDS = ("energy", "crystal", "relative")     # every task's setup.json names one of these as `tolerance_floor`
BOLTZMANN = {"eV": 8.617333262e-5, "kcal/mol": 0.0019872043, "epsilon": 1.0, "epsilon_AA": 1.0}   # per kelvin, or 1 in reduced units
MARGIN = 2.0         # a broken task must miss by at least MARGIN * tolerance in every seed
N_TWIN_SEEDS = 16    # the correct twin is run with this many velocity seeds (the brief asks for at least 5)
N_HELD_OUT_SEEDS = 3  # and with this many more that never enter a reference or a tolerance
N_GIVEN_SEEDS = 5    # the given script (broken, or the control) is run with this many
TOLERANCE_RULE = (f"tolerance = max({TOL_K:g} * s, floor), where reference and s are the mean and the sample standard "
                  f"deviation (n-1) of the correct twin over {N_TWIN_SEEDS} velocity seeds; floor = {ENERGY_FLOOR_KT:g} k_B T "
                  f"per atom (T: the statement's temperature) for a potential energy per atom, {CRYSTAL_FLOOR:g} * |reference| "
                  f"for a lattice constant or the density of a crystal, {TOL_FLOOR:g} * |reference| otherwise; each task's "
                  f"setup.json names which of the three applies")


def floor_kind_for(prop: str, crystal: bool | None = None) -> str:
    """The kind of floor a task gets, for whoever writes its setup.json. An energy and a lattice constant leave no
    choice. A density does: a crystal's gets the crystal floor, a liquid's the general one, and the caller must say
    which it is; nothing here guesses the phase from the name of a system."""
    if prop == "potential_energy_per_atom":
        return "energy"
    if prop == "lattice_constant":
        return "crystal"
    if prop == "density":
        if crystal is None:
            raise ValueError("a density task must say whether the density is a crystal's")
        return "crystal" if crystal else "relative"
    return "relative"


def floor_of(setup: dict, units: str, reference: float) -> tuple[float, str]:
    """(floor of the tolerance, its name) for a task, from its private setup.json: `tolerance_floor` names the kind
    ("energy", "crystal" or "relative"), chosen per task and written there; an energy floor also needs
    `temperature` (the statement's, in kelvin or reduced units)."""
    kind = setup.get("tolerance_floor")
    if kind not in FLOOR_KINDS:
        raise ValueError(f"setup.json must name its tolerance_floor as one of {FLOOR_KINDS}, not {kind!r}")
    if kind == "energy":
        return ENERGY_FLOOR_KT * BOLTZMANN[units] * float(setup["temperature"]), "energy floor"
    if kind == "crystal":
        return CRYSTAL_FLOOR * abs(reference), "crystal floor"
    return TOL_FLOOR * abs(reference), "relative floor"


def tolerance(values: list[float], setup: dict, units: str) -> tuple[float, float, float, str]:
    """(reference, seed standard deviation, tolerance, which term set it) from the correct twin's values."""
    ref = statistics.fmean(values)
    sd = statistics.stdev(values)
    floor, name = floor_of(setup, units, ref)
    return ref, sd, max(TOL_K * sd, floor), ("seed spread" if TOL_K * sd >= floor else name)


def draw_seeds(task_id: str, taken: list[int] = ()) -> tuple[list[int], list[int]]:
    """Fifteen twin seeds and three held-out seeds for a task: six-digit integers from Python's generator seeded
    with the task id, so that the draw can be repeated. `taken` (the script's own seeds) is avoided."""
    import random

    rng = random.Random(f"mddr-suite-seeds-{task_id}")
    out: list[int] = []
    while len(out) < N_TWIN_SEEDS - 1 + N_HELD_OUT_SEEDS:
        x = rng.randrange(100000, 1000000)
        if x not in out and all(abs(x - t) > 100 for t in taken):
            out.append(x)
    return out[:N_TWIN_SEEDS - 1], out[N_TWIN_SEEDS - 1:]


# ---------------------------------------------------------------------------------------------------------------
# Seeds. A script carries its random seeds as plain integers (as any user's script does). The private
# reference.json lists those integers ("seed_tokens"); seed number i replaces token k by seeds[i] + 7919 * k.
# seeds[0] reproduces the script exactly as given.
# ---------------------------------------------------------------------------------------------------------------
def with_seed(script: str, seed_tokens: list[str], base_seeds: list[int], seed: int) -> str:
    """The script with its seed tokens replaced. `base_seeds[k]` is the integer token k holds in the given file;
    asking for seed == base_seeds[0] returns the text unchanged."""
    out = script
    for k, tok in enumerate(seed_tokens):
        new = str(seed + (base_seeds[k] - base_seeds[0]))
        out, n = re.subn(rf"(?<![\w.]){re.escape(tok)}(?![\w.])", new, out)
        if n == 0:
            raise ValueError(f"seed token {tok} not found in script")
    return out


# Seeds found by command syntax, for scripts whose seed tokens nobody recorded (a submitted script, the toy task).
SEED_SYNTAX = [r"^(\s*velocity\s+\S+\s+create\s+\S+\s+)(\d+)\b", r"^(\s*fix\s+\S+\s+\S+\s+langevin\s+\S+\s+\S+\s+\S+\s+)(\d+)\b",
               r"^(\s*set\s+.*\btype/(?:ratio|fraction)\s+\S+\s+\S+\s+)(\d+)\b",
               r"^(\s*fix\s+\S+\s+\S+\s+temp/csvr\s+\S+\s+\S+\s+\S+\s+)(\d+)\b",
               r"^(\s*create_atoms\s+\S+\s+random\s+\S+\s+)(\d+)\b"]


def script_seeds(script: str) -> list[str]:
    """The random seeds a LAMMPS script writes as integers, found by command syntax."""
    code = "\n".join(ln.split("#", 1)[0] for ln in script.splitlines())
    return [m[1] for pat in SEED_SYNTAX for m in re.findall(pat, code, re.M)]


def shift_seeds(script: str, delta: int) -> tuple[str, int]:
    """The script with every seed found by syntax moved by `delta`, and how many were moved."""
    moved = 0
    for pat in SEED_SYNTAX:
        script, n = re.subn(pat, lambda m: m.group(1) + str(int(m.group(2)) + delta), script, flags=re.M)
        moved += n
    return script, moved


# ---------------------------------------------------------------------------------------------------------------
# What a script simulates, as far as a statement fixes it: number of atoms, volume, total mass, thermostat and
# barostat targets, timestep, length of the production run. Read from a run of the script that prints its state
# before every `run` command and stops before the last one, so that variables are substituted by LAMMPS itself
# and not by a parser of ours.
# ---------------------------------------------------------------------------------------------------------------
STATE_MARK = "MDDR_STATE"
LOG_BEGIN, LOG_END = "MDDR_LOG_BEGIN", "MDDR_LOG_END"      # printed first and last by an instrumented script
LOG_ONLY_COMMANDS = ("log", "echo")    # they change what reaches the log and nothing in the simulation
STATE_QUANTITIES = ("atoms", "volume", "mass", "temperature", "pressure", "timestep", "production_steps")
WRITER_STYLES = ("ave/", "print")      # fixes that write an output file while a run goes on


def instrument(script: str) -> str | None:
    """The script with a `print` of its state (atom count, volume, total mass, timestep, length of the run that
    follows) inserted before every `run` command, and `quit` before the last one. None if the script has no `run`
    command of its own.

    `log` and `echo` commands are left out, with their continuation lines. They change what reaches the log and
    nothing in the simulation, and parse_states reads thermostat and barostat targets from the commands LAMMPS
    echoes into the log. Left in, a `log` command would discard the commands echoed above it (`log ./log.lammps`
    opens the same file anew) or send what follows to another file, and `echo none` or `echo screen` would stop
    the echo. The script also prints LOG_BEGIN first and LOG_END just before its `quit`, so that a log which
    does not hold the whole run, or not all of its echo, can be told from one that does (log_is_whole,
    echo_is_whole)."""
    lines = script.splitlines()
    runs, left_out, i = [], set(), 0
    while i < len(lines):
        j, text = i, lines[i].split("#", 1)[0]
        while text.rstrip().endswith("&") and j + 1 < len(lines):
            j += 1
            text = text.rstrip()[:-1] + " " + lines[j].split("#", 1)[0]
        tok = text.split()
        if tok and tok[0] == "run":
            runs.append((i, tok[1] if len(tok) > 1 else "0"))
        elif tok and tok[0] in LOG_ONLY_COMMANDS:
            left_out.update(range(i, j + 1))
        i = j + 1
    if not runs:
        return None
    out, at = [f'print "{LOG_BEGIN}"'], dict(runs)
    for i, line in enumerate(lines):
        if i in left_out:
            continue
        if i in at:
            out.append(f'print "{STATE_MARK} atoms $(atoms) volume $(vol:%.12g) mass $(mass(all):%.12g) timestep $(dt:%.12g) '
                       f'steps {at[i]}"')
            if i == runs[-1][0]:
                out.append(f'print "{LOG_END}"')
                out.append("quit")
        out.append(line)
    return "\n".join(out) + "\n"


def log_is_whole(log_text: str | None) -> bool:
    """Does the log of an instrumented script hold the run from its first line to its `quit`? Both marks must be
    there as printed lines. They are missing when the log was redirected or switched off by a command that
    instrument() did not leave out (a `log` inside an `if`, built from a variable, or in an included file), and
    when the script ended before its last `run` command."""
    printed = {ln.strip() for ln in (log_text or "").splitlines()}
    return LOG_BEGIN in printed and LOG_END in printed


def echo_is_whole(log_text: str | None) -> bool:
    """Does the log of an instrumented script hold the echo of every command? Two things must hold. The two
    `print` commands of the marks are echoed themselves, so the echo was on at the first line and at the `quit`.
    And no line of the log is an `echo` command: instrument() leaves those out, so one that shows was executed
    from where instrument() does not see it (inside an `if`, built from a variable, in an included file).
    LAMMPS echoes an `echo` command that switches the echo off before it obeys it, so such a command cannot
    switch the echo off between the marks unseen."""
    lines = [ln.strip() for ln in (log_text or "").splitlines()]
    return (f'print "{LOG_BEGIN}"' in lines and f'print "{LOG_END}"' in lines
            and not any(ln.split()[:1] == ["echo"] for ln in lines))


def _number(tok: str):
    try:
        return float(tok)
    except ValueError:
        return "undetermined"          # a variable evaluated at run time (v_name): not a number in the script


def _after(args: list[str], keywords: tuple[str, ...], offset: int):
    for k in keywords:
        if k in args and args.index(k) + offset < len(args):
            return _number(args[args.index(k) + offset])
    return None


def thermostat_target(tok: list[str]):
    """Final target temperature of a `fix` command, None if the fix is not a thermostat."""
    style, args = tok[3], tok[4:]
    base = style.split("/")[0]
    if base in ("nvt", "npt"):
        return _after(args, ("temp",), 2)
    if base == "nph":
        return None
    if base == "langevin" or style.startswith(("temp/berendsen", "temp/csvr", "temp/csld")):
        return _number(args[1]) if len(args) > 1 else "undetermined"
    if style.startswith("temp/rescale"):
        return _number(args[2]) if len(args) > 2 else "undetermined"
    return None


def barostat_target(tok: list[str]):
    """Final target pressure of a `fix` command, None if the fix is not a barostat."""
    style, args = tok[3], tok[4:]
    if style.split("/")[0] in ("npt", "nph") or style.startswith("press/berendsen"):
        return _after(args, ("iso", "aniso", "tri", "x", "y", "z"), 2)
    return None


def parse_states(log_text: str) -> list[dict]:
    """The state of an instrumented script at each of its `run` commands, in order. LAMMPS echoes every command
    into the log, again after each round of variable substitution; lines still holding a `$` are skipped, so each
    command is read once, with numbers in it. Per run:
      atoms, volume, mass, timestep, steps    as printed just before the run
      temperature  the final target of the last thermostat defined so far (so a constant-energy production after
                   a thermostatted equilibration carries the equilibration's temperature)
      pressure     the final target of the barostat that is active at the run (None: no barostat)
      writes_output, box_deformed   a fix that writes a file, or a dump, is active; a fix deform is active
    Empty if the log has no state line (the script failed before its first run)."""
    states: list[dict] = []
    fixes: dict[str, list[str]] = {}
    dumps: set[str] = set()
    temperature = None
    for raw in log_text.splitlines():
        if "$" in raw:
            continue
        tok = raw.split("#", 1)[0].split()
        if not tok:
            continue
        if tok[0] == STATE_MARK:
            pairs = dict(zip(tok[1::2], tok[2::2]))
            st = {k: _number(pairs.get(k, "")) for k in ("atoms", "volume", "mass", "timestep", "steps")}
            baro = [b for b in (barostat_target(t) for t in fixes.values()) if b is not None]
            st.update(temperature=temperature, pressure=baro[-1] if baro else None,
                      writes_output=bool(dumps) or any(t[3].startswith(WRITER_STYLES) or "file" in t[4:] for t in fixes.values()),
                      box_deformed=any(t[3].startswith("deform") for t in fixes.values()))
            states.append(st)
        elif tok[0] == "fix" and len(tok) > 3:
            fixes[tok[1]] = tok
            t = thermostat_target(tok)
            if t is not None:
                temperature = t
        elif tok[0] == "unfix" and len(tok) > 1:
            fixes.pop(tok[1], None)
        elif tok[0] == "dump" and len(tok) > 1:
            dumps.add(tok[1])
        elif tok[0] == "undump" and len(tok) > 1:
            dumps.discard(tok[1])
    return states


def measured_runs(states: list[dict]) -> list[dict]:
    """The runs a reported number can come from: the last run that takes steps, the longest run, and every run
    during which an output file is being written. A final `run 0` after the production is none of them."""
    real = [s for s in states if isinstance(s["steps"], float) and s["steps"] > 0]
    if not real:
        return list(states)
    longest = max(real, key=lambda s: s["steps"])
    return [s for s in real if s is real[-1] or s is longest or s["writes_output"]]


def state_values(states: list[dict]) -> dict:
    """For each quantity, the distinct values it takes over the measured runs."""
    runs = measured_runs(states)
    out = {q: [] for q in STATE_QUANTITIES}
    for s in runs:
        for q in STATE_QUANTITIES:
            v = s["steps"] if q == "production_steps" else s[q]
            if v not in out[q]:
                out[q].append(v)
    out["box_deformed"] = any(s["box_deformed"] for s in runs)
    return out


def _same(a, b) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= 1.0e-6 * max(abs(a), abs(b), 1.0e-30)
    return a == b


def compare_state(given: dict, final: dict, fixed: list[str]) -> dict:
    """Which of the quantities a statement fixes take a value in the final script's measured runs that they never
    take in the given script's. (`given` and `final` are state_values results.)
      differs        such a value exists, or the final script has none where the given script has one
      not_covered    the given script itself shows no value to compare with (for example a temperature reached
                     without a thermostat), or a value is set at run time"""
    differs, not_covered = [], []
    for q in fixed:
        a, b = given.get(q, []), final.get(q, [])
        if all(v is None for v in a) or "undetermined" in a or "undetermined" in b:
            not_covered.append(q)
            continue
        new = [v for v in b if not any(_same(v, w) for w in a)]
        if new:
            differs.append({"quantity": q, "given": a, "final": b})
    if "volume" in fixed and final.get("box_deformed") and not given.get("box_deformed"):
        differs.append({"quantity": "volume", "given": "fixed", "final": "a fix deform acts in a measured run"})
    return {"fixed_by_statement": list(fixed), "differs": differs, "not_covered": not_covered}


# ---------------------------------------------------------------------------------------------------------------
# Running one case
# ---------------------------------------------------------------------------------------------------------------
def sha(text: str | bytes) -> str:
    return hashlib.sha256(text.encode() if isinstance(text, str) else text).hexdigest()


def lammps_env() -> dict:
    env = {"PATH": os.pathsep.join([str(PREFIX / "bin"), "/usr/bin", "/bin", "/usr/sbin", "/sbin"]),
           "HOME": os.environ.get("HOME", ""), "TMPDIR": os.environ.get("TMPDIR", "/tmp"), "LANG": "en_US.UTF-8",
           "OMP_NUM_THREADS": "1", "LAMMPS_POTENTIALS": str(POTENTIALS), "PYTHONDONTWRITEBYTECODE": "1",
           "MPLBACKEND": "Agg", "OMPI_MCA_btl": "self,sm"}
    return env


class Lock:
    """One LAMMPS job at a time on this machine, across every tool of the suite."""

    def __enter__(self):
        LOCK.parent.mkdir(parents=True, exist_ok=True)
        self.f = open(LOCK, "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def run_lammps(workdir: Path, timeout_s: float = LAMMPS_TIMEOUT_S) -> dict:
    """Run `mpirun -np 4 lmp -in in.lammps` in workdir. Returns returncode, seconds, and what the log says."""
    with Lock():
        t0 = time.time()
        proc = subprocess.Popen([MPIRUN, "-np", str(MPI_PROCS), LMP, "-in", "in.lammps"], cwd=workdir,
                                env=lammps_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                stdin=subprocess.DEVNULL, start_new_session=True)
        try:
            out, err = proc.communicate(timeout=timeout_s)
            rc = proc.returncode
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            out, err = proc.communicate()
            rc = 124
        seconds = round(time.time() - t0, 2)
    (workdir / "_stdout.txt").write_text(out)
    (workdir / "_stderr.txt").write_text(err)
    return {"returncode": rc, "seconds": seconds, **scan_log(workdir, out)}


def scan_log(workdir: Path, stdout: str = "") -> dict:
    """ERROR and WARNING lines of a run, from stdout and log.lammps."""
    text = stdout
    log = Path(workdir) / "log.lammps"
    if log.is_file():
        text += "\n" + log.read_text(errors="replace")
    errors = sorted({ln.strip() for ln in text.splitlines() if "ERROR" in ln})
    warnings = sorted({ln.strip() for ln in text.splitlines() if ln.lstrip().startswith("WARNING")})
    return {"errors": errors, "warnings": warnings}


def run_analysis(workdir: Path, expected_metric: str | None = None, timeout_s: float = ANALYSIS_TIMEOUT_S) -> dict:
    """`python analyze.py` in workdir, judged by the reporting contract of harness/README.md: the last non-empty
    stdout line is one JSON object {"metric", "value", "units"}, exit status 0, a finite number."""
    out = {"status": "no_analyze", "value": None, "units": None, "name": None, "extra": {}, "seconds": 0.0}
    if not (Path(workdir) / "analyze.py").is_file():
        return out
    t0 = time.time()
    try:
        proc = subprocess.run([PYTHON, "analyze.py"], cwd=workdir, capture_output=True, text=True,
                              timeout=timeout_s, env=lammps_env(), stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return dict(out, status="timeout", seconds=round(time.time() - t0, 2))
    out["seconds"] = round(time.time() - t0, 2)
    out["stderr_tail"] = proc.stderr[-1500:]
    if proc.returncode != 0:
        return dict(out, status="failed")
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    try:
        obj = json.loads(lines[-1])
        value = float(obj["value"])
        name = str(obj["metric"])
    except (IndexError, KeyError, TypeError, ValueError):
        return dict(out, status="bad_output")
    out.update(name=name, units=str(obj.get("units", "")),
               extra={k: v for k, v in obj.items() if k not in ("metric", "value", "units")})
    if not math.isfinite(value):
        return dict(out, status="not_finite")
    if expected_metric is not None and name != expected_metric:
        return dict(out, status="wrong_metric")
    return dict(out, status="ok", value=value)


class Runner:
    """Runs (script, support files, seed) once and applies any number of analysis scripts to the outputs.
    Identical LAMMPS inputs are run once per Runner: an analysis-only variant reuses the simulation it shares."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lammps_seconds = 0.0
        self.lammps_runs = 0

    def simulate(self, script: str, support: dict[str, Path]) -> tuple[Path, dict]:
        key = sha(script + "".join(f"\0{n}\0{sha(Path(p).read_bytes())}" for n, p in sorted(support.items())))[:20]
        d = self.root / key
        meta = d / "_run.json"
        if meta.is_file():
            return d, json.loads(meta.read_text())
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
        (d / "in.lammps").write_text(script)
        for name, src in support.items():
            shutil.copy2(src, d / name)
        info = run_lammps(d)
        self.lammps_seconds += info["seconds"]
        self.lammps_runs += 1
        meta.write_text(json.dumps(info))
        return d, info

    def case(self, script: str, analyze: str, support: dict[str, Path], metric: str | None = None) -> dict:
        d, info = self.simulate(script, support)
        (d / "analyze.py").write_text(analyze)
        res = dict(info)
        if info["returncode"] == 0:
            a = run_analysis(d, metric)
            res.update(analysis_status=a["status"], value=a["value"], units=a["units"], extra=a["extra"],
                       analysis_seconds=a["seconds"], analysis_stderr=a.get("stderr_tail", ""))
        else:
            res.update(analysis_status="not_run", value=None, units=None, extra={})
        res["dir"] = str(d)
        return res


# ---------------------------------------------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------------------------------------------
def task_ids() -> list[str]:
    return sorted(p.name for p in TASKS.iterdir() if p.is_dir()) if TASKS.is_dir() else []


def support_files(task_dir: Path) -> dict[str, Path]:
    return {p.name: p for p in sorted(Path(task_dir).iterdir())
            if p.is_file() and p.name not in ("task.json", "in.lammps", "analyze.py", ".DS_Store")}


def load_private(task_id: str, private_root: Path = PRIVATE) -> dict:
    d = Path(private_root) / task_id
    out = {"dir": d}
    for name in ("reference", "fault"):
        p = d / f"{name}.json"
        out[name] = json.loads(p.read_text()) if p.is_file() else None
    return out


def unified_diff(a: str, b: str, name_a: str, name_b: str) -> str:
    import difflib

    return "".join(difflib.unified_diff(a.splitlines(keepends=True), b.splitlines(keepends=True), name_a, name_b))


if __name__ == "__main__":
    print(TOLERANCE_RULE)
    sys.exit(0)
