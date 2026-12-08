"""One diagnostic LAMMPS run that measures what the task's own run did not: whether the atoms move through the
sample, and whether the timestep conserves energy.

The diagnostic is the current script with two additions, neither of which changes what the script simulates:

  mobility   `compute msd` and an output of it, placed just before the production run: the mean squared
             displacement of the atoms over that run. A liquid's atoms travel many interatomic spacings; a
             crystal's stay within a fraction of one.
  energy     after the script's last command, every thermostat, barostat and integrator of the production run is
             removed and the sample is run on at constant energy with `fix nve` and the same timestep. A sound
             timestep conserves total energy there; a thermostat hides the error of one that does not.

D1 asks every check which of the two it needs (Check.wants), makes at most one such run per round through
ctx.run_extra_lammps (it counts against the shared budget of LAMMPS runs), and the checks read the result. A
result is kept in the decision's evidence under the hash of the script it belongs to, so a later round that
verifies the same script (after an analysis-only correction) does not run it again.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

from . import lammps_log, lammps_script
from .outputs import read_table

MSD_FILE = "mddr_msd.dat"
TAIL_STEPS = 2000
TAIL_THERMO = 10
REMOVED_IN_TAIL = ("nve", "nvt", "npt", "nph", "langevin", "temp/berendsen", "temp/rescale", "temp/csvr", "temp/csld",
                   "press/berendsen")


def key(script_text: str) -> str:
    return hashlib.sha256(script_text.encode()).hexdigest()[:16]


def instrument(script: lammps_script.Script, want: set[str]) -> str | None:
    """The diagnostic script, or None when the script has no production run to instrument."""
    seg = script.production_segment()
    if seg is None or script.control_flow:
        return None
    lines = script.text.splitlines()
    if "mobility" in want:
        every = max(1, (seg.steps or 20000) // 200)
        at = seg.command.line - 1                                # index of the production run's line
        lines[at:at] = ["# diagnostic: mean squared displacement over the production run",
                        "compute         mddr_msd all msd com yes",
                        f"fix             mddr_msd all ave/time 1 1 {every} c_mddr_msd[4] file {MSD_FILE}"]
    if "energy" in want:
        removed = [fid for fid, c in seg.fixes.items()
                   if len(c.args) >= 3 and (lammps_script.strip_suffix(c.args[2]).split("/")[0] in ("nve", "nvt", "npt", "nph")
                                            or lammps_script.strip_suffix(c.args[2]) in REMOVED_IN_TAIL)]
        lines += ["", "# diagnostic: the same sample and timestep at constant energy"]
        lines += [f"unfix           {fid}" for fid in removed]
        lines += ["fix             mddr_nve all nve", "thermo_style    custom step temp pe ke etotal",
                  "thermo_modify   norm yes", f"thermo          {TAIL_THERMO}", f"run             {TAIL_STEPS}"]
    return "\n".join(lines) + "\n"


def energy_error(steps, total, kinetic) -> dict:
    """Drift of the total energy over a run (linear fit) and its scatter around that fit, both relative to the
    mean kinetic energy. `total` and `kinetic` are per atom, or both totals."""
    steps, total = np.asarray(steps, dtype=float), np.asarray(total, dtype=float)
    ke = float(np.mean(kinetic))
    slope, intercept = np.polyfit(steps, total, 1)
    return {"drift": float(slope * (steps[-1] - steps[0])) / ke,
            "spread": float(np.std(total - (slope * steps + intercept))) / ke, "kinetic": ke, "rows": int(len(steps))}


def read(dirpath: Path, want: set[str]) -> dict:
    """What the diagnostic run measured: {"mobility": {...}} and/or {"energy": {...}}; a part that cannot be read
    is left out."""
    out: dict = {}
    dirpath = Path(dirpath)
    if "mobility" in want:
        t = read_table(dirpath / MSD_FILE)
        if t is not None and t.kind == "rows" and t.nrows >= 4 and t.ncols >= 2:
            msd = t.data[:, 1]
            out["mobility"] = {"msd_end": float(msd[-1]), "msd_half": float(msd[len(msd) // 2]),
                               "steps": int(t.data[-1, 0] - t.data[0, 0]), "rows": int(t.nrows)}
    if "energy" in want and (dirpath / "log.lammps").is_file():
        log = lammps_log.parse((dirpath / "log.lammps").read_text(errors="replace"))
        tail = log.blocks[-1] if log.blocks else None
        if tail is not None and tail.complete and tail.rows >= 20 and all(tail.column(c) is not None for c in ("TotEng", "KinEng")):
            out["energy"] = energy_error(tail.column("Step"), tail.column("TotEng"), tail.column("KinEng"))
    return out
