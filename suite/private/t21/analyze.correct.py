"""Standard error of the mean potential energy per atom over the production run.

Reads pe_blocks.dat, written by `fix ave/time` in in.lammps: one line per block with the columns
timestep, block average of the potential energy per atom. The standard error of the mean is the
standard deviation of the block averages divided by the square root of their number.
Prints the result as one JSON object on the last line.
"""
import json

import numpy as np

blocks = np.loadtxt("pe_blocks.dat")[:, 1]
sem = blocks.std(ddof=1) / np.sqrt(len(blocks))

print(json.dumps({"metric": "potential_energy_standard_error", "value": float(sem), "units": "epsilon_AA",
                  "mean": float(blocks.mean()), "blocks": len(blocks)}))
