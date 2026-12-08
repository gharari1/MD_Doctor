"""Mean mass density over the production run.

Reads density.dat, written by `fix ave/time` in in.lammps: one line per block with the columns
timestep, density (g/cm^3). Prints the result as one JSON object on the last line.
"""
import json

values = []
with open("density.dat") as f:
    for line in f:
        if line.startswith("#") or not line.strip():
            continue
        values.append(float(line.split()[1]))

mean = sum(values) / len(values)
print(json.dumps({"metric": "density", "value": mean, "units": "g/cm^3", "blocks": len(values)}))
