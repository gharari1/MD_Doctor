"""Mean lattice constant over the production run.

Reads lattice.dat, written by `fix ave/time` in in.lammps: one line per block with the columns
timestep, lattice constant (Angstrom). Prints the result as one JSON object on the last line.
"""
import json

values = []
with open("lattice.dat") as f:
    for line in f:
        if line.startswith("#") or not line.strip():
            continue
        values.append(float(line.split()[1]))

mean = sum(values) / len(values)
print(json.dumps({"metric": "lattice_constant", "value": mean, "units": "Angstrom", "blocks": len(values)}))
