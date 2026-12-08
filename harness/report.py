"""The reporting step: how the metric gets from a run into answer.json. The same code for every arm.

Contract (README.md, "Reporting contract"):

  * every task carries `analyze.py`. Run as `python analyze.py` in the working directory, with no arguments, it
    reads the files the LAMMPS run wrote and prints, as the LAST non-empty line of stdout, one JSON object:
        {"metric": "<name from task.json>", "value": <number>, "units": "<units>"}
    Extra keys are kept. Exit status 0. Standard library, numpy, scipy and pandas only. No network.
  * the harness, not the agent, runs the final analyze.py on the final working directory and writes the value
    into answer.json. An agent influences the result only through the files it leaves (in.lammps, analyze.py and
    the simulation outputs), never by typing a number.
  * `changed` is computed by comparing the final files, byte for byte, with hashes of the task's files taken
    before the agent started (held by the harness, never a copy the agent can reach).
  * `exit_status` (how the agent's run ended) and `last_lammps_returncode` (the last LAMMPS run in the working
    directory) are part of answer.json. A value from a timed-out or partial run carries its status with it; the
    scorer counts only exit_status "completed".
  * what the agent says about the task (broken or not, fault family, free-text diagnosis) comes from the hook's
    decisions in B1, B2, D1 and D2 (sent by the worker on its own pipe, never read from a file), and from a
    `diagnosis.json` the agent leaves in the working directory in arm CC (read only if it is a plain file, never
    through a link). Unmodified LammpsAgent (B0) has no way to say it, so the fields stay null there, as they do
    in B1; a `diagnosis.json` in a B0 run is ignored (R1 re-check 2, finding 4).
  * the harness reads, copies and hashes only plain files the run left, never through a link out of the working
    directory, and never a FIFO or a device.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

from .records import copy_tree_plain, read_regular, regular_file
from .settings import FAULT_FAMILIES, HOOK_ARMS, sha256_file
from .task import ANALYZE_NAME, DIAGNOSIS_NAME, SCRIPT_NAME, TASK_JSON, Task

ANSWER_SCHEMA = "mddr.answer/2"
EXTRA_LIMIT = 16384          # characters of JSON: extra keys analyze.py prints beyond the metric, kept up to this


def run_analysis(workdir: Path, python: str, timeout_s: float, expected_metric: str | None = None,
                 wrap: list[str] | None = None, env: dict | None = None) -> dict:
    """Run `python analyze.py` in workdir and parse its last stdout line.

    Returns {"status": ..., "value": float|None, "name": ..., "units": ..., "extra": {...}, "seconds": ...,
    "stdout_tail": ..., "stderr_tail": ...}. status is one of: ok, no_analyze, failed (non-zero exit), timeout,
    bad_output (last line is not the JSON object the contract asks for), wrong_metric (the name differs from
    task.json), not_finite. `wrap` is a command prefix (the kernel sandbox) put in front of the interpreter.
    """
    out = {"status": "no_analyze", "value": None, "name": None, "units": None, "extra": {}, "seconds": 0.0,
           "stdout_tail": "", "stderr_tail": ""}
    script = Path(workdir) / ANALYZE_NAME
    if not script.is_file():
        return out
    t0 = time.time()
    # A session of its own (R1 re-check 2, finding 3): in the caller's process group, the sandboxed analyze.py could
    # read the starting environment of whatever started run_task (the profile hides only other groups' records).
    proc = subprocess.Popen([*(wrap or []), python, ANALYZE_NAME], cwd=workdir, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, env=env, stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        stdout, stderr = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        stdout, _ = proc.communicate()
        out.update(status="timeout", seconds=round(time.time() - t0, 3), stdout_tail=(stdout or "")[-2000:])
        return out
    out.update(seconds=round(time.time() - t0, 3), stdout_tail=stdout[-2000:], stderr_tail=stderr[-2000:])
    if proc.returncode != 0:
        out["status"] = "failed"
        out["returncode"] = proc.returncode
        return out
    lines = [ln for ln in stdout.splitlines() if ln.strip()]
    try:
        obj = json.loads(lines[-1])
        value = float(obj["value"])
        name = str(obj["metric"])
    except (IndexError, KeyError, TypeError, ValueError):
        out["status"] = "bad_output"
        return out
    extra = {k: v for k, v in obj.items() if k not in ("metric", "value", "units")}
    if len(json.dumps(extra, default=str)) > EXTRA_LIMIT:
        extra = {"_extra_dropped": f"more than {EXTRA_LIMIT} characters of extra keys"}
    out.update(name=name, units=str(obj.get("units", "")), extra=extra)
    if not math.isfinite(value):
        out["status"] = "not_finite"
        return out
    out["value"] = value
    out["status"] = "ok" if (expected_metric is None or name == expected_metric) else "wrong_metric"
    if out["status"] != "ok":
        out["value"] = None
        out["reported_value"] = value
    return out


BLANK_DIAGNOSIS = {"declared_broken": None, "fault_family": None, "diagnosis": "", "extra_files": [], "present": False}


def read_diagnosis(workdir: Path, arm: str, hook_diagnosis: dict | None = None) -> dict:
    """What the agent says about the task (R1 re-check 2, finding 4):
      * the hooked arms (B1, B2, D1, D2): the summary of the hook's decisions that the worker sent on its pipe
        (hook_diagnosis), never a file;
      * arm CC: diagnosis.json in the working directory, only if it is a plain file of at most 1 MB (a link is
        not followed);
      * any other arm (B0): nothing; a diagnosis.json there is ignored.
    Missing or unreadable means the agent said nothing."""
    blank = dict(BLANK_DIAGNOSIS)
    if arm in HOOK_ARMS:
        if not isinstance(hook_diagnosis, dict):
            return blank
        raw, source = hook_diagnosis, "hook"
    elif arm == "CC":
        data = read_regular(Path(workdir) / DIAGNOSIS_NAME)
        if data is None:
            return blank
        try:
            raw = json.loads(data.decode(errors="replace"))
        except json.JSONDecodeError:
            return dict(blank, present=True, invalid=True)
        source = "diagnosis.json"
    else:
        return blank
    if not isinstance(raw, dict):
        return dict(blank, present=True, invalid=True)
    broken = raw.get("declared_broken")
    family = raw.get("fault_family")
    out = {
        "declared_broken": broken if isinstance(broken, bool) else None,
        "fault_family": family if family in FAULT_FAMILIES else None,
        "diagnosis": str(raw.get("diagnosis") or "")[:8000],
        "extra_files": [f for f in raw.get("extra_files", []) if isinstance(f, str)] if isinstance(raw.get("extra_files"), list) else [],
        "present": True,
        "source": source,
    }
    if family is not None and family not in FAULT_FAMILIES:
        out["fault_family_unrecognized"] = str(family)[:100]
    return out


def _safe_rel(workdir: Path, rel: str) -> Path | None:
    """The file a submitted name stands for: inside the working directory (a link may point to another file in it,
    never out of it) and a plain file (no FIFO, no device)."""
    p = (workdir / rel).resolve()
    try:
        p.relative_to(workdir.resolve())
    except ValueError:
        return None
    return p if regular_file(p) else None


def finalize(task: Task, arm: str, workdir: Path, given_hashes: dict, final_dir: Path, python: str,
             analysis_timeout_s: float, exit_status: str, last_lammps_returncode, wrap: list[str] | None = None,
             env: dict | None = None, diag: dict | None = None, analysis_dir: Path | None = None) -> dict:
    """Run the final analysis, collect the submitted files into final_dir, and write final_dir/answer.json.
    given_hashes: sha256 of each public file of the task, taken before the agent started.

    diag: the agent's statement (read_diagnosis), taken by the caller BEFORE this step (run_task does, so that
    analyze.py cannot change it; R1 re-check, finding 3); None means the agent said nothing. analysis_dir: where
    analyze.py runs, a fresh
    copy of workdir made here (run_task passes a folder in a box of its own, under a profile that can write only
    there); the submitted files are always taken from workdir, as the agent left it."""
    workdir, final_dir = Path(workdir), Path(final_dir)
    final_dir.mkdir(parents=True, exist_ok=True)
    if diag is None:
        diag = dict(BLANK_DIAGNOSIS)
    where = workdir
    if analysis_dir is not None:
        where = Path(analysis_dir)
        if where.exists():
            shutil.rmtree(where)
        copy_tree_plain(workdir, where)
    metric = run_analysis(where, python, analysis_timeout_s, expected_metric=task.metric_name, wrap=wrap, env=env)

    # The submitted files: every file the task gave, in its final state, plus files the agent listed as needed.
    names = [f for f in task.files if f != TASK_JSON] + [f for f in diag["extra_files"] if f not in task.files]
    changed, missing, hashes = [], [], {}
    for rel in names:
        src = _safe_rel(workdir, rel)
        if src is None:
            if rel in task.files:
                missing.append(rel)
            continue
        dst = final_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        hashes[rel] = sha256_file(src)
        if given_hashes.get(rel) != hashes[rel]:
            changed.append(rel)
    shutil.copy2(task.dir / TASK_JSON, final_dir / TASK_JSON)

    answer = {
        "schema": ANSWER_SCHEMA,
        "task_id": task.id,
        "arm": arm,
        "exit_status": exit_status,
        "last_lammps_returncode": last_lammps_returncode,
        "metric": {"name": task.metric_name, "value": metric["value"], "units": task.metric_units},
        "metric_status": metric["status"],
        "metric_extra": metric.get("extra", {}),
        "changed": bool(changed or missing),
        "changed_files": sorted(changed),
        "missing_files": sorted(missing),
        "declared_broken": diag["declared_broken"],
        "fault_family": diag["fault_family"],
        "diagnosis": diag["diagnosis"],
        "diagnosis_source": diag.get("source") if diag["present"] else None,
        "final_files": hashes,
    }
    if metric["status"] != "ok":
        answer["metric_error"] = {k: metric.get(k) for k in ("returncode", "reported_value", "stdout_tail", "stderr_tail") if metric.get(k)}
    if diag.get("fault_family_unrecognized"):
        answer["fault_family_unrecognized"] = diag["fault_family_unrecognized"]
    tmp = final_dir / "answer.json.tmp"
    tmp.write_text(json.dumps(answer, indent=2) + "\n")
    os.replace(tmp, final_dir / "answer.json")
    return {"answer": answer, "analysis": metric}
