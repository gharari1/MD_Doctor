"""First peak of the radial distribution function: its position.

Reads rdf.dat, written by `fix ave/time ... mode vector` in in.lammps from `compute rdf`: one row per bin
(width 0.025 Angstrom) with the bin centre, g(r) and the running coordination number, averaged over the
production run. The peak is the vertex of a parabola through the highest bin and its two neighbours.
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

i = int(np.argmax(g))
a, b, c = np.polyfit(r[i - 1:i + 2], g[i - 1:i + 2], 2)
position = -b / (2.0 * a)
height = c - b * b / (4.0 * a)

print(json.dumps({"metric": "rdf_first_peak_position", "value": position, "units": "Angstrom", "bins": len(r)}))
