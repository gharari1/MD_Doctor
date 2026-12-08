#!/usr/bin/env python3
"""Recompute the toy task's reference value: run the correct twin and the given (faulty) script with 5 velocity
seeds each and write private/toy_lj_temperature/reference.json.

    python harness/toy/make_reference.py          # from the project root, with the mddr environment's Python

The toy task exists only to exercise the harness; it is not part of the suite. The tolerance rule here
(5 seed standard deviations, floor 0.02 epsilon) is a placeholder, not the suite's rule.
"""
import json
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

here = Path(__file__).resolve().parent
task = here / "tasks" / "toy_lj_temperature"
private = here / "private" / "toy_lj_temperature"
prefix = Path(sys.prefix)
SEEDS = [4928459, 11, 222, 3333, 44444]
BASE_SEED = "4928459"


def run(script_text: str, seed: int) -> float:
    with tempfile.TemporaryDirectory() as d:
        Path(d, "in.lammps").write_text(script_text.replace(BASE_SEED, str(seed)))
        Path(d, "analyze.py").write_text((task / "analyze.py").read_text())
        subprocess.run([str(prefix / "bin" / "mpirun"), "-np", "4", str(prefix / "bin" / "lmp"), "-in", "in.lammps"],
                       cwd=d, check=True, capture_output=True)
        out = subprocess.run([sys.executable, "analyze.py"], cwd=d, check=True, capture_output=True, text=True).stdout
        return json.loads(out.strip().splitlines()[-1])["value"]


correct = [run((private / "in.correct.lammps").read_text(), s) for s in SEEDS]
broken = [run((task / "in.lammps").read_text(), s) for s in SEEDS]
mean, sd = statistics.mean(correct), statistics.stdev(correct)
tol = max(5 * sd, 0.02)
ref = {
    "task_id": "toy_lj_temperature",
    "metric": "potential_energy_per_atom",
    "units": "epsilon",
    "reference": round(mean, 6),
    "seed_std": round(sd, 6),
    "tolerance": round(tol, 6),
    "tolerance_rule": "max(5 * seed standard deviation, 0.02); a placeholder for the toy task only",
    "seeds": SEEDS,
    "correct_values": [round(v, 6) for v in correct],
    "broken_values": [round(v, 6) for v in broken],
    "broken_outside_tolerance_for_every_seed": all(abs(v - mean) > tol for v in broken),
    "mpi_procs": 4,
}
(private / "reference.json").write_text(json.dumps(ref, indent=2) + "\n")
print(json.dumps(ref, indent=2))
