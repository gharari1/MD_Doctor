"""The files a run wrote, and how the script produced them.

  * `read_table` reads a text file of numbers as LAMMPS writes them: comment lines starting with "#", then either
    one row per output time (fix ave/time in scalar mode, fix print) or blocks, each introduced by a line
    "timestep nrows" (fix ave/time in vector mode, as used for g(r)).
  * `averaging_fixes` finds the `fix ave/time` commands of a script: file, mode, sampling intervals, the values
    in column order, and how much dynamics ran before the fix was defined.
  * `analysed_files` names the files written by the run that analyze.py mentions.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path

import numpy as np

from . import lammps_script

MAX_BYTES = 50_000_000
AVE_TIME_KEYWORDS = {"mode", "file", "append", "ave", "start", "off", "overwrite", "format", "title1", "title2",
                     "title3"}
KEYWORD_ARGS = {"mode": 1, "file": 1, "append": 1, "start": 1, "off": 1, "overwrite": 0, "format": 1, "title1": 1,
                "title2": 1, "title3": 1}


@dataclasses.dataclass(frozen=True)
class Table:
    path: Path
    kind: str                         # "rows": one row per output time; "blocks": timestep/nrows headers and blocks
    names: tuple[str, ...]            # column names from the last comment line, when it has them
    data: np.ndarray                  # kind "rows": all rows. kind "blocks": the rows of every block, stacked
    row_lines: tuple[int, ...]        # 0-based line index in the file of each row of `data`
    block_steps: tuple[int, ...] = ()  # kind "blocks": the timestep of each block
    block_sizes: tuple[int, ...] = ()

    @property
    def nrows(self) -> int:
        return int(self.data.shape[0])

    @property
    def ncols(self) -> int:
        return int(self.data.shape[1]) if self.data.ndim == 2 else 0

    def blocks(self) -> list[np.ndarray]:
        out, start = [], 0
        for n in self.block_sizes:
            out.append(self.data[start:start + n])
            start += n
        return out

    def mean_block(self) -> np.ndarray | None:
        b = [x for x in self.blocks() if x.shape == self.blocks()[0].shape]
        return np.mean(b, axis=0) if b else None


def _floats(line: str) -> list[float] | None:
    parts = line.split()
    if not parts:
        return None
    try:
        return [float(p) for p in parts]
    except ValueError:
        return None


def read_table(path: Path) -> Table | None:
    """The numeric content of a text file, or None when it is not a table of numbers."""
    path = Path(path)
    try:
        if path.stat().st_size > MAX_BYTES:
            return None
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return None
    names: tuple[str, ...] = ()
    parsed: list[tuple[int, list[float]]] = []
    for i, line in enumerate(lines):
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            if not parsed:
                names = tuple(s.lstrip("#").split())
            continue
        vals = _floats(s)
        if vals is None:
            return None                                   # text in the body: not a table
        parsed.append((i, vals))
    if not parsed:
        return None
    widths = [len(v) for _, v in parsed]
    # blocks: a two-number line (timestep, nrows) followed by exactly nrows wider lines
    if widths[0] == 2 and len(set(widths)) > 1:
        steps, sizes, rows, row_lines, i = [], [], [], [], 0
        while i < len(parsed):
            _, head = parsed[i]
            if len(head) != 2 or head[1] != int(head[1]) or head[1] < 0:
                return None
            n = int(head[1])
            body = parsed[i + 1:i + 1 + n]
            if len(body) != n or len({len(v) for _, v in body}) > 1:
                return None
            steps.append(int(head[0]))
            sizes.append(n)
            rows += [v for _, v in body]
            row_lines += [ln for ln, _ in body]
            i += 1 + n
        if not rows or len({len(r) for r in rows}) != 1:
            return None
        return Table(path, "blocks", names, np.array(rows, dtype=float), tuple(row_lines), tuple(steps), tuple(sizes))
    if len(set(widths)) != 1:
        return None
    width = widths[0]
    if len(names) != width:
        names = ()
    return Table(path, "rows", names, np.array([v for _, v in parsed], dtype=float), tuple(i for i, _ in parsed))


@dataclasses.dataclass(frozen=True)
class AveragingFix:
    fix_id: str
    file: str | None
    mode: str                         # "scalar" or "vector"
    nevery: int | None
    nrepeat: int | None
    nfreq: int | None
    values: tuple[str, ...]           # as written, in column order (after the timestep or row-index column)
    ave: str                          # "one", "running" or "window"
    start: int | None
    command: lammps_script.Command
    first_segment: int | None         # index of the first run or minimize after the fix was defined
    md_steps_before: int | None       # steps of `run` commands before that (None when a run length is unknown)


def averaging_fixes(script: lammps_script.Script) -> list[AveragingFix]:
    out = []
    for cmd in script.commands:
        if cmd.name != "fix" or len(cmd.args) < 6 or lammps_script.strip_suffix(cmd.args[2]) != "ave/time":
            continue
        a = list(cmd.args)
        nums = [lammps_script.number(t, script.variables) for t in a[3:6]]
        values, opts, i = [], {}, 6
        while i < len(a) and a[i] not in AVE_TIME_KEYWORDS:
            values.append(a[i])
            i += 1
        while i < len(a):
            key = a[i]
            if key == "ave":
                opts["ave"] = a[i + 1] if i + 1 < len(a) else "one"
                i += 3 if opts["ave"] == "window" else 2
            else:
                n = KEYWORD_ARGS.get(key, 1)
                opts[key] = a[i + 1] if n and i + 1 < len(a) else True
                i += 1 + n
        start = lammps_script.number(str(opts["start"]), script.variables) if "start" in opts else None
        first = next((s for s in script.segments if s.command.line > cmd.line), None)
        before: int | None = 0
        for s in script.segments:
            if first is not None and s.index >= first.index:
                break
            if s.kind == "run":
                before = None if (before is None or s.steps is None) else before + s.steps
        out.append(AveragingFix(
            fix_id=a[0], file=str(opts.get("file") or opts.get("append") or "") or None,
            mode=str(opts.get("mode", "scalar")), nevery=int(nums[0]) if nums[0] is not None else None,
            nrepeat=int(nums[1]) if nums[1] is not None else None, nfreq=int(nums[2]) if nums[2] is not None else None,
            values=tuple(values), ave=str(opts.get("ave", "one")), start=int(start) if start is not None else None,
            command=cmd, first_segment=first.index if first else None, md_steps_before=before))
    return out


def run_written_files(workdir: Path, given_dir: Path) -> list[Path]:
    """Files in the working directory that the run wrote: not given, not the script, the analysis or URSA's own."""
    given = {p.name for p in Path(given_dir).iterdir()} if Path(given_dir).is_dir() else set()
    skip = given | {"in.lammps", "analyze.py", "graph_store.sqlite"}
    return [p for p in sorted(Path(workdir).iterdir())
            if p.is_file() and p.name not in skip and not p.name.startswith(".")]


def analysed_files(workdir: Path, given_dir: Path, analysis_source: str) -> list[Path]:
    """The run-written files whose names appear in analyze.py (log.lammps included when it is named)."""
    return [p for p in run_written_files(workdir, given_dir) if p.name in (analysis_source or "")]
