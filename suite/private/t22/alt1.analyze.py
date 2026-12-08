"""Coordination number from the running coordination column of compute rdf, read at R_MAX."""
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

R_MAX = 1.5
dr = r[1] - r[0]
upper_edge = r + 0.5 * dr
coordination = float(table[np.argmin(np.abs(upper_edge - R_MAX)), 3])
print(json.dumps({"metric": "coordination_number", "value": coordination, "units": "dimensionless"}))
