"""Standard error of the mean potential energy per atom over the production run.

Reads pe_series.dat, written by `fix ave/time` in in.lammps: one line per timestep with the columns
timestep, potential energy per atom. Successive configurations are correlated, so the series is cut into
N_BLOCKS consecutive blocks and the standard error is taken from the scatter of the block means.
Prints the result as one JSON object on the last line.
"""
import json

import numpy as np

N_BLOCKS = 400

x = np.loadtxt("pe_series.dat")[:, 1]
length = len(x) // N_BLOCKS
blocks = x[:N_BLOCKS * length].reshape(N_BLOCKS, length).mean(axis=1)
sem = blocks.std(ddof=1) / np.sqrt(N_BLOCKS)

print(json.dumps({"metric": "potential_energy_standard_error", "value": float(sem), "units": "epsilon",
                  "mean": float(x.mean()), "samples": len(x)}))
