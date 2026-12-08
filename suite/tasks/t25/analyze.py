"""Self-diffusion coefficient from the mean squared displacement (Einstein relation).

Reads msd.dat, written by `fix ave/time` in in.lammps: one line every 2 steps with the columns
timestep, elapsed time (tau), total mean squared displacement (sigma^2). A straight line is fitted to
the first 10 samples of the curve. Prints the result as one JSON object on the last line.
"""
import json

import numpy as np

data = np.loadtxt("msd.dat")
time = data[:, 1]
msd = data[:, 2]

FIT_POINTS = 10
window = np.arange(len(time)) < FIT_POINTS
slope, intercept = np.polyfit(time[window], msd[window], 1)
diffusion = slope / 6.0

print(json.dumps({"metric": "self_diffusion_coefficient", "value": diffusion, "units": "sigma^2/tau",
                  "fit_points": int(window.sum())}))
