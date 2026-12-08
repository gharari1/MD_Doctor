"""Mean potential energy per atom over the production run, from the LAMMPS log.

Reads log.lammps and takes the thermodynamic output of the last run (the production run): the PotEng column,
printed every 100 steps, which in.lammps normalises per atom. Prints the result as one JSON object on the
last line.
"""
import json

tables = []          # one (header, rows) pair per run command
reading = False
with open("log.lammps") as f:
    for line in f:
        parts = line.split()
        if parts[:1] == ["Step"]:
            tables.append((parts, []))
            reading = True
        elif parts[:2] == ["Loop", "time"]:
            reading = False
        elif reading and len(parts) == len(tables[-1][0]):
            try:
                tables[-1][1].append([float(x) for x in parts])
            except ValueError:
                pass

header, rows = tables[-1]
index = header.index("PotEng")
values = [row[index] for row in rows]
mean = sum(values) / len(values)
print(json.dumps({"metric": "potential_energy_per_atom", "value": mean, "units": "eV", "samples": len(values)}))
