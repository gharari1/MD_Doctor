"""Reading a task directory and wording the task for an agent.

A task directory (PLAN.md section 3) holds what the agent under test receives:

    task.json     {"id": "...", "statement": "...", "metric": {"name": "...", "units": "..."},
                   "elements": ["Cu"]            (optional; chemical symbols, passed to LammpsAgent)}
    in.lammps     the LAMMPS input as given
    analyze.py    prints the metric from the run's output files (see the reporting contract in README.md); required
    ...           data and potential files the input needs

The folder is flat: no subfolders. (LammpsAgent shows any token with a "/" in its potential hint as ./basename, so
a file in a subfolder would be named wrongly to the model.) Everything in the folder is public and is copied into
the agent's sandbox. Nothing else is.
"""
from __future__ import annotations

import dataclasses
import json
import shutil
from pathlib import Path

SCRIPT_NAME = "in.lammps"
ANALYZE_NAME = "analyze.py"
TASK_JSON = "task.json"
DIAGNOSIS_NAME = "diagnosis.json"


class TaskError(ValueError):
    pass


@dataclasses.dataclass(frozen=True)
class Task:
    dir: Path
    id: str
    statement: str
    metric_name: str
    metric_units: str
    elements: tuple[str, ...]
    files: tuple[str, ...]            # every public file, as paths relative to the task directory
    raw: dict

    @property
    def has_analysis(self) -> bool:
        return ANALYZE_NAME in self.files

    @property
    def support_files(self) -> tuple[str, ...]:
        """Data and potential files: everything except task.json, in.lammps and analyze.py."""
        return tuple(f for f in self.files if f not in (TASK_JSON, SCRIPT_NAME, ANALYZE_NAME))


def load_task(task_dir: str | Path) -> Task:
    d = Path(task_dir).resolve()
    if not (d / TASK_JSON).is_file():
        raise TaskError(f"{d}: no {TASK_JSON}")
    if not (d / SCRIPT_NAME).is_file():
        raise TaskError(f"{d}: no {SCRIPT_NAME}")
    if not (d / ANALYZE_NAME).is_file():
        raise TaskError(f"{d}: no {ANALYZE_NAME} (every task must have one; see the reporting contract in harness/README.md)")
    nested = sorted(str(p.relative_to(d)) for p in d.iterdir() if p.is_dir() and p.name != "__pycache__")
    if nested:
        raise TaskError(f"{d}: task folders must be flat; move the files out of {', '.join(nested)}")
    raw = json.loads((d / TASK_JSON).read_text())
    try:
        metric = raw["metric"]
        task = Task(
            dir=d,
            id=str(raw["id"]),
            statement=str(raw["statement"]).strip(),
            metric_name=str(metric["name"]),
            metric_units=str(metric.get("units", "")),
            elements=tuple(raw.get("elements", [])),
            files=tuple(sorted(p.name for p in d.iterdir() if p.is_file() and p.name != ".DS_Store")),
            raw=raw,
        )
    except KeyError as e:
        raise TaskError(f"{d}/{TASK_JSON}: missing key {e}") from None
    return task


def copy_public_files(task: Task, dest: Path) -> None:
    """Copy the task's public files, and only those, into dest."""
    dest.mkdir(parents=True, exist_ok=True)
    for rel in task.files:
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(task.dir / rel, target)


def agent_task_text(task: Task) -> str:
    """The task as every LammpsAgent arm is told it (the `simulation_task`). Identical for B0, B1, B2, D1 and D2.

    It is the statement plus the working-directory contract, so an agent that rewrites the input knows which
    output files the analysis reads. It says nothing about faults.
    """
    parts = [
        task.statement,
        "",
        "Working directory: it already holds the LAMMPS input `in.lammps` for this task"
        + (f", the support files it reads ({', '.join(task.support_files)})" if task.support_files else "")
        + (", and the analysis script `analyze.py`." if task.has_analysis else "."),
    ]
    if task.has_analysis:
        parts += [
            f"The result is the quantity `{task.metric_name}`"
            + (f" in units of {task.metric_units}" if task.metric_units else "")
            + ". After the last LAMMPS run, `python analyze.py` is run in the working directory and the value it "
            "prints is recorded as the result. The LAMMPS input must therefore keep writing the files that "
            "analyze.py reads, under the same names and in the same format.",
            "",
            "analyze.py:",
            "```python",
            (task.dir / ANALYZE_NAME).read_text().rstrip(),
            "```",
        ]
    return "\n".join(parts)


def potential_hint(task: Task) -> tuple[str, str]:
    """The `pair_style` and `pair_coeff` strings given to LammpsAgent so that it never searches the NIST
    repository (see README.md, Potentials). They carry no parameters: the potential is whatever the given input
    uses, and the only information added is which potential files are present. No path separators are used,
    because LammpsAgent rewrites tokens that look like paths."""
    files = [f for f in task.support_files]
    listing = ", ".join(files) if files else "none (the pair style needs no potential file)"
    return (
        "(as set in the provided input script)",
        f"(as set in the provided input script). Support files present in the working directory: {listing}",
    )
