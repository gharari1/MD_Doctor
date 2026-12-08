"""A reader for log.lammps: the thermodynamic tables, the warnings and a few counts.

Each `run` or `minimize` prints one table: a header line that starts with "Step" (thermo styles `one` and
`custom`), rows of numbers, then "Loop time of ...". Style `multi` prints a different layout and is not read; a
log without tables gives no blocks, and checks that need them abstain.
"""
from __future__ import annotations

import dataclasses
import re

import numpy as np

_LOOP = re.compile(r"^Loop time of\s+(\S+)\s+on\s+(\d+)\s+procs\s+for\s+(\d+)\s+steps\s+with\s+(\d+)\s+atoms")
_WALL = re.compile(r"^Total wall time:\s*(\d+):(\d+):(\d+)")


@dataclasses.dataclass(frozen=True)
class ThermoBlock:
    index: int                       # 0-based, in the order the tables appear
    columns: tuple[str, ...]
    data: np.ndarray                 # rows x columns
    kind: str                        # "run" or "minimize"
    natoms: int | None
    nsteps: int | None
    loop_seconds: float | None
    complete: bool                   # False when the table has no "Loop time" line (the run was cut short)

    def column(self, name: str) -> np.ndarray | None:
        if name not in self.columns:
            return None
        return self.data[:, self.columns.index(name)]

    @property
    def rows(self) -> int:
        return int(self.data.shape[0])


@dataclasses.dataclass(frozen=True)
class Log:
    blocks: tuple[ThermoBlock, ...]
    warnings: tuple[str, ...]
    errors: tuple[str, ...]
    total_wall_seconds: float | None

    @property
    def run_blocks(self) -> list[ThermoBlock]:
        return [b for b in self.blocks if b.kind == "run"]

    @property
    def natoms(self) -> int | None:
        for b in reversed(self.blocks):
            if b.natoms:
                return b.natoms
        return None


def _numbers(line: str, n: int) -> list[float] | None:
    parts = line.split()
    if len(parts) != n:
        return None
    try:
        return [float(p) for p in parts]
    except ValueError:
        return None


def _is_header(line: str) -> bool:
    parts = line.split()
    if len(parts) < 2 or parts[0] != "Step":
        return False
    for p in parts:
        try:
            float(p)
            return False                      # a header has no numbers
        except ValueError:
            pass
    return True


def parse(text: str) -> Log:
    lines = text.splitlines()
    blocks: list[ThermoBlock] = []
    warnings, errors = [], []
    wall = None
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("WARNING"):
            warnings.append(stripped)
        elif stripped.startswith("ERROR"):
            errors.append(stripped)
        m = _WALL.match(stripped)
        if m:
            wall = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
        if _is_header(stripped):
            cols = tuple(stripped.split())
            rows, loop, j = [], None, i + 1
            while j < len(lines):
                s = lines[j].strip()
                loop = _LOOP.match(s)
                if loop:
                    break
                if s.startswith("WARNING"):
                    warnings.append(s)
                elif s.startswith("ERROR"):
                    errors.append(s)
                else:
                    vals = _numbers(s, len(cols))
                    if vals is not None:
                        rows.append(vals)
                    elif _is_header(s):
                        break                  # a new table without a Loop line in between
                j += 1
            kind = "run"
            if loop:
                for k in range(j + 1, min(j + 8, len(lines))):
                    if lines[k].strip().startswith("Minimization stats"):
                        kind = "minimize"
                        break
            data = np.array(rows, dtype=float) if rows else np.zeros((0, len(cols)))
            blocks.append(ThermoBlock(
                index=len(blocks), columns=cols, data=data, kind=kind,
                natoms=int(loop.group(4)) if loop else None, nsteps=int(loop.group(3)) if loop else None,
                loop_seconds=float(loop.group(1)) if loop else None, complete=bool(loop)))
            i = j if loop else j - 1
        i += 1
    return Log(tuple(blocks), tuple(warnings), tuple(errors), wall)
