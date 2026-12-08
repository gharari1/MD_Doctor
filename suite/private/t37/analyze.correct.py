"""Self-diffusion coefficient from the mean squared displacement (Einstein relation).

Reads msd.dat, written by `fix ave/time` in in.lammps: one line every 50 steps with the columns
timestep, elapsed time (fs), total mean squared displacement (Angstrom^2). A straight line is fitted to
the last 80 % of the production run. Prints the result as one JSON object on the last line.
"""
import json

import numpy as np

data = np.loadtxt("msd.dat")
time = data[:, 1]
msd = data[:, 2]

late = time >= 0.2 * time[-1]
slope, intercept = np.polyfit(time[late], msd[late], 1)
diffusion = slope / 6.0 * 1.0e4   # Angstrom^2/fs -> 1e-5 cm^2/s

print(json.dumps({"metric": "self_diffusion_coefficient", "value": diffusion, "units": "1e-5 cm^2/s",
                  "fit_points": int(late.sum())}))
