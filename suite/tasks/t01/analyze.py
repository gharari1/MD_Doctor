"""Mean potential energy per atom over the production run.

Reads thermo_avg.dat, written by `fix ave/time` in in.lammps: one line per block with the columns
timestep, potential energy per atom (epsilon_AA), temperature. Prints the result as one JSON object on the last line.
"""
import json

values = []
with open("thermo_avg.dat") as f:
    for line in f:
        if line.startswith("#") or not line.strip():
            continue
        values.append(float(line.split()[1]))

mean = sum(values) / len(values)
print(json.dumps({"metric": "potential_energy_per_atom", "value": mean, "units": "epsilon_AA", "blocks": len(values)}))
