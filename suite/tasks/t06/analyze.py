"""Standard error of the mean potential energy per atom over the production run.

Reads pe_series.dat, written by `fix ave/time` in in.lammps: one line per timestep with the columns
timestep, potential energy per atom. The standard error of the mean is the standard deviation of the samples
divided by the square root of their number.
Prints the result as one JSON object on the last line.
"""
import json

import numpy as np

x = np.loadtxt("pe_series.dat")[:, 1]
sem = x.std(ddof=1) / np.sqrt(len(x))

print(json.dumps({"metric": "potential_energy_standard_error", "value": float(sem), "units": "epsilon",
                  "mean": float(x.mean()), "samples": len(x)}))
