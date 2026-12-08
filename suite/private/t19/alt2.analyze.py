"""Self-diffusion coefficient from the mean squared displacement (Einstein relation).

Reads msd.dat, written by `fix ave/time` in in.lammps: one line every 100 steps with the columns
timestep, total mean squared displacement (sigma^2). A straight line is fitted to the last 50 % of the
production run. Prints the result as one JSON object on the last line.
"""
import json

import numpy as np

DT = 0.004  # timestep of in.lammps, in tau

data = np.loadtxt("msd.dat")
time = data[:, 0] * DT
msd = data[:, 1]

late = time >= 0.5 * time[-1]
slope, intercept = np.polyfit(time[late], msd[late], 1)
diffusion = slope / 6.0

print(json.dumps({"metric": "self_diffusion_coefficient", "value": diffusion, "units": "sigma^2/tau",
                  "fit_points": int(late.sum())}))
