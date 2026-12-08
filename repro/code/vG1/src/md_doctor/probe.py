"""What analyze.py does with a file, found by trying it: change part of a copy of the file, run a copy of
analyze.py on it, and see whether the printed value moves.

This answers two questions without reading the code: which columns of a table the reported value depends on, and
which stretch of rows (the first tenth, the second, ...). The equilibration check needs the second: an analysis
that already discards the start of a series must not be blamed for a transient it does not use.

Everything happens in a private temporary directory (the run's own TMPDIR). The working directory is not touched,
nothing is written into it, and no LAMMPS run and no model request is made. Each trial is one `python analyze.py`
on copied files, with the same interpreter the harness uses.
"""
from __future__ import annotations

import dataclasses
import json
import math
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .outputs import MAX_BYTES, Table, read_table

SCALE = 1.01                # a perturbed number is multiplied by this
SEGMENTS = 10               # row stretches tried
MAX_COLUMNS = 8
TRIAL_TIMEOUT_S = 60
TOTAL_BUDGET_S = 90         # the whole probe of one file stops after this long
SENSITIVE = 1e-9            # relative change of the value that counts as "depends on"


@dataclasses.dataclass(frozen=True)
class FileProbe:
    file: str
    baseline: float
    column_response: dict[int, float]      # column index -> relative change of the value per relative change of the column
    segment_response: tuple[float, ...]    # the same, per stretch of rows (value columns perturbed together)
    segment_bounds: tuple[tuple[int, int], ...]   # row range [start, stop) of each stretch
    complete: bool                         # False when the time budget ended the probe early

    @property
    def columns_used(self) -> list[int]:
        return [c for c, r in self.column_response.items() if abs(r) > SENSITIVE]

    def first_used_row(self) -> int | None:
        """The first row the value depends on (start of the first responsive stretch); None when no stretch moved it."""
        for (start, _), r in zip(self.segment_bounds, self.segment_response):
            if abs(r) > SENSITIVE:
                return start
        return None

    def rows_used(self) -> tuple[int, int, int] | None:
        """(first row, one past the last row, number of rows) of the stretches the value depends on; None when no
        stretch moved it."""
        used = [(a, b) for (a, b), r in zip(self.segment_bounds, self.segment_response) if abs(r) > SENSITIVE]
        if not used:
            return None
        return used[0][0], used[-1][1], sum(b - a for a, b in used)

    def public(self) -> dict:
        return {"file": self.file, "columns_used": self.columns_used,
                "column_response": {str(k): round(v, 6) for k, v in self.column_response.items()},
                "segment_response": [round(v, 6) for v in self.segment_response], "complete": self.complete}


def _run_full(dirpath: Path) -> tuple[float | None, str]:
    """(value, why there is none): one `python analyze.py` in dirpath."""
    try:
        p = subprocess.run([sys.executable, "analyze.py"], cwd=dirpath, capture_output=True, text=True,
                           timeout=TRIAL_TIMEOUT_S, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return None, f"it did not finish within {TRIAL_TIMEOUT_S} s"
    except OSError as e:
        return None, str(e)
    if p.returncode != 0:
        return None, "it stopped with an error:\n" + p.stderr.strip()[-700:]
    lines = [ln for ln in p.stdout.splitlines() if ln.strip()]
    try:
        value = float(json.loads(lines[-1])["value"])
    except (IndexError, KeyError, TypeError, ValueError):
        return None, "its last line of output is not the JSON object with a numeric \"value\": " + (lines[-1][:200] if lines else "(no output)")
    return (value, "") if math.isfinite(value) else (None, "the value it printed is not finite")


def _run(dirpath: Path) -> float | None:
    return _run_full(dirpath)[0]


def _perturbed(lines: list[str], table: Table, rows: range, columns: list[int]) -> str:
    out = list(lines)
    for r in rows:
        i = table.row_lines[r]
        parts = out[i].split()
        for c in columns:
            if c < len(parts):
                parts[c] = repr(float(parts[c]) * SCALE)
        out[i] = " ".join(parts)
    return "\n".join(out) + "\n"


def probe_file(workdir: Path, name: str, expected_value: float | None) -> FileProbe | None:
    """Probe analyze.py's use of one table file. None when the file is not a table, analyze.py does not run on the
    copy, or its value on the copy differs from the value the harness got (then nothing can be learned safely)."""
    workdir = Path(workdir)
    table = read_table(workdir / name)
    if table is None or table.nrows < 2 or table.ncols < 2:
        return None
    t0 = time.time()
    tmp = Path(tempfile.mkdtemp(prefix="mddr-probe-"))
    try:
        for p in workdir.iterdir():                        # a flat copy: tasks are flat, and outputs sit beside them
            if p.is_file() and p.stat().st_size <= MAX_BYTES and p.name != "graph_store.sqlite":
                shutil.copy2(p, tmp / p.name)
        baseline = _run(tmp)
        if baseline is None or baseline == 0.0:
            return None
        if expected_value is not None and not math.isclose(baseline, expected_value, rel_tol=1e-9, abs_tol=1e-12):
            return None
        original = (workdir / name).read_text(errors="replace").splitlines()
        target = tmp / name

        def trial(rows: range, columns: list[int]) -> float | None:
            target.write_text(_perturbed(original, table, rows, columns))
            v = _run(tmp)
            return None if v is None else (v / baseline - 1.0) / (SCALE - 1.0)

        complete = True
        col_resp: dict[int, float] = {}
        for c in range(min(table.ncols, MAX_COLUMNS)):
            if time.time() - t0 > TOTAL_BUDGET_S:
                complete = False
                break
            r = trial(range(table.nrows), [c])
            if r is not None:
                col_resp[c] = r
        # the value columns: the ones the result responds to; for a "rows" table never the first (the timestep)
        used = [c for c, r in col_resp.items() if abs(r) > SENSITIVE and not (table.kind == "rows" and c == 0)]
        k = min(SEGMENTS, table.nrows)
        bounds = tuple((i * table.nrows // k, (i + 1) * table.nrows // k) for i in range(k))
        seg_resp: list[float] = []
        if used:
            for start, stop in bounds:
                if time.time() - t0 > TOTAL_BUDGET_S:
                    complete = False
                    break
                r = trial(range(start, stop), used)
                seg_resp.append(r if r is not None else 0.0)
        return FileProbe(name, baseline, col_resp, tuple(seg_resp), bounds[:len(seg_resp)], complete)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def order_response(workdir: Path, name: str, expected_value: float | None) -> float | None:
    """The relative change of analyze.py's value when the rows of a table file are put in another order (every
    column but the first moves with its row; the first, the timestep, stays where it is). Zero means the analysis
    does not look at the order of the samples: it treats them as independent draws. None when the file is not a
    table of rows, analyze.py does not run on the copy, or its value there is not the harness's."""
    import random

    workdir = Path(workdir)
    table = read_table(workdir / name)
    if table is None or table.kind != "rows" or table.nrows < 8 or table.ncols < 2:
        return None
    tmp = Path(tempfile.mkdtemp(prefix="mddr-probe-"))
    try:
        for q in workdir.iterdir():
            if q.is_file() and q.stat().st_size <= MAX_BYTES and q.name != "graph_store.sqlite":
                shutil.copy2(q, tmp / q.name)
        baseline = _run(tmp)
        if baseline is None or baseline == 0.0:
            return None
        if expected_value is not None and not math.isclose(baseline, expected_value, rel_tol=1e-9, abs_tol=1e-12):
            return None
        lines = (workdir / name).read_text(errors="replace").splitlines()
        order = list(range(table.nrows))
        random.Random(20261204).shuffle(order)
        out = list(lines)
        for r, src in enumerate(order):
            first = lines[table.row_lines[r]].split()[0]
            out[table.row_lines[r]] = " ".join([first] + lines[table.row_lines[src]].split()[1:])
        (tmp / name).write_text("\n".join(out) + "\n")
        v = _run(tmp)
        return None if v is None else v / baseline - 1.0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_candidate(workdir: Path, analysis_text: str) -> tuple[Path, dict]:
    """Run a proposed analyze.py on a copy of the run's files, before it is written anywhere. Returns the
    temporary directory (the caller removes it) and {"status": "ok" | "failed", "value": float | None,
    "stderr_tail": why there is no value}."""
    tmp = Path(tempfile.mkdtemp(prefix="mddr-candidate-"))
    for p in Path(workdir).iterdir():
        if p.is_file() and p.stat().st_size <= MAX_BYTES and p.name != "graph_store.sqlite":
            shutil.copy2(p, tmp / p.name)
    (tmp / "analyze.py").write_text(analysis_text)
    value, why = _run_full(tmp)
    return tmp, {"status": "ok" if value is not None else "failed", "value": value, "extra": {}, "stderr_tail": why}
