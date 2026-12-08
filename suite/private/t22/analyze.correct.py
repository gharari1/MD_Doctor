"""Coordination number: the average number of neighbours within R_MAX of an atom.

Reads rdf.dat, written by `fix ave/time ... mode vector` in in.lammps from `compute rdf`: one row per bin
(width 0.02 sigma) with the bin centre, g(r) and the running coordination number, averaged over the
production run. The number of neighbours is the integral of 4 pi rho r^2 g(r) from 0 to R_MAX.
Prints the result as one JSON object on the last line.
"""
import json

import numpy as np

rows = []
with open("rdf.dat") as f:
    for line in f:
        parts = line.split()
        if line.startswith("#") or len(parts) != 4:
            continue
        rows.append([float(x) for x in parts])
table = np.array(rows)
r = table[:, 1]
g = table[:, 2]

R_MAX = 1.5      # sigma
DENSITY = 0.80   # atoms per sigma^3

dr = r[1] - r[0]
inside = r + 0.5 * dr <= R_MAX + 1.0e-9
coordination = 4.0 * np.pi * DENSITY * np.sum(g[inside] * r[inside] ** 2) * dr

print(json.dumps({"metric": "coordination_number", "value": coordination, "units": "dimensionless",
                  "bins": int(inside.sum())}))
