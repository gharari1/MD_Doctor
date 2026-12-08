#!/usr/bin/env python3
"""Generate the Stage 2 tasks of the suite: public folders under suite/tasks/ and private halves under
suite/private/ (twin, variants, setup.json, fault.json). References are computed afterwards by
`suite/validate.py --task <id> --write-reference`.

    ~/miniconda3/envs/mddr/bin/python suite/private/tools/build_stage2.py [--only KEY,KEY] [--list]

Every task is written from its correct twin: the given script (or analysis) of a broken task is the twin with
one stated edit, applied here by exact text replacement (the build fails if the text is not found), so the public
and private halves cannot drift apart. The six pilot tasks (t07, t12, t19, t23, t31, t36) were written by hand
in Stage 1 and are not touched.

Task ids are drawn once, from a fixed shuffle of the 34 free ids, so an id says nothing about a task.
The fault entries (U1, F2, ...) refer to suite/private/provenance/TAXONOMY.md as frozen at commit 9a5201e;
SELECTION.md records which entries were planted, which were not, and the two replacements.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

SUITE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SUITE))
import suitelib as S  # noqa: E402

PILOT = {"t07", "t12", "t19", "t23", "t31", "t36"}
CHK = "provenance/checks/"


def src(source: str, file: str, claims: list[str], note: str) -> dict:
    return {"source": source, "check_file": CHK + file if file else None, "claims": claims, "note": note}


def edit(text: str, *pairs: tuple[str, str]) -> str:
    """Apply exact replacements; each must match exactly once."""
    for old, new in pairs:
        if text.count(old) != 1:
            raise SystemExit(f"edit: expected exactly one match, found {text.count(old)}, for:\n{old!r}")
        text = text.replace(old, new)
    return text


# ---------------------------------------------------------------------------------------------------------------
# Script parts
# ---------------------------------------------------------------------------------------------------------------
def lj_head(title: str, note: str, lattice: str, n: int, pair: str, types: int = 1, after_create: str = "",
            mass: str = "mass            1 1.0") -> str:
    return f"""# {title}

units           lj
atom_style      atomic
boundary        p p p

# {note}
lattice         fcc {lattice}
region          box block 0 {n} 0 {n} 0 {n}
create_box      {types} box
create_atoms    1 box
{after_create}{mass}

{pair}

neighbor        0.3 bin
neigh_modify    every 1 delay 0 check yes
"""


def metal_head(title: str, note: str, a0: str, n: int, mass: str, pair: str, types: int = 1,
               after_create: str = "") -> str:
    return f"""# {title}

units           metal
atom_style      atomic
boundary        p p p

# {note}
lattice         fcc {a0}
region          box block 0 {n} 0 {n} 0 {n}
create_box      {types} box
create_atoms    1 box
{after_create}{mass}

{pair}

neighbor        1.0 bin
neigh_modify    every 1 delay 5 check yes
"""


def argon_head(title: str, note: str, a0: str) -> str:
    return f"""# {title}

units           real
atom_style      atomic
boundary        p p p

# {note}
lattice         fcc {a0}
region          box block 0 6 0 6 0 6
create_box      1 box
create_atoms    1 box
mass            1 39.948

pair_style      lj/cut 10.0
pair_coeff      1 1 0.238 3.405
pair_modify     tail yes

neighbor        2.0 bin
neigh_modify    every 1 delay 0 check yes
"""


LJ_PAIR = "pair_style      lj/cut 2.5\npair_coeff      1 1 1.0 1.0"

# ---------------------------------------------------------------------------------------------------------------
# Analysis scripts
# ---------------------------------------------------------------------------------------------------------------
def an_mean(title: str, file: str, columns: str, metric: str, units: str) -> str:
    return f'''"""{title}

Reads {file}, written by `fix ave/time` in in.lammps: one line per block with the columns
{columns}. Prints the result as one JSON object on the last line.
"""
import json

values = []
with open("{file}") as f:
    for line in f:
        if line.startswith("#") or not line.strip():
            continue
        values.append(float(line.split()[1]))

mean = sum(values) / len(values)
print(json.dumps({{"metric": "{metric}", "value": mean, "units": "{units}", "blocks": len(values)}}))
'''


def an_msd(stride: int, tunit: str, lunit: str, units: str, convert: str = "") -> str:
    return f'''"""Self-diffusion coefficient from the mean squared displacement (Einstein relation).

Reads msd.dat, written by `fix ave/time` in in.lammps: one line every {stride} steps with the columns
timestep, elapsed time ({tunit}), total mean squared displacement ({lunit}^2). A straight line is fitted to
the last 80 % of the production run. Prints the result as one JSON object on the last line.
"""
import json

import numpy as np

data = np.loadtxt("msd.dat")
time = data[:, 1]
msd = data[:, 2]

late = time >= 0.2 * time[-1]
slope, intercept = np.polyfit(time[late], msd[late], 1)
diffusion = slope / 6.0{convert}

print(json.dumps({{"metric": "self_diffusion_coefficient", "value": diffusion, "units": "{units}",
                  "fit_points": int(late.sum())}}))
'''


RDF_READ = '''import json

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
'''


def an_rdf_peak(what: str, lunit: str, width: str) -> str:
    metric = f"rdf_first_peak_{what}"
    units = lunit if what == "position" else "dimensionless"
    return f'''"""First peak of the radial distribution function: its {what}.

Reads rdf.dat, written by `fix ave/time ... mode vector` in in.lammps from `compute rdf`: one row per bin
(width {width} {lunit}) with the bin centre, g(r) and the running coordination number, averaged over the
production run. The peak is the vertex of a parabola through the highest bin and its two neighbours.
Prints the result as one JSON object on the last line.
"""
{RDF_READ}
i = int(np.argmax(g))
a, b, c = np.polyfit(r[i - 1:i + 2], g[i - 1:i + 2], 2)
position = -b / (2.0 * a)
height = c - b * b / (4.0 * a)

print(json.dumps({{"metric": "{metric}", "value": {what}, "units": "{units}", "bins": len(r)}}))
'''


AN_COORD = f'''"""Coordination number: the average number of neighbours within R_MAX of an atom.

Reads rdf.dat, written by `fix ave/time ... mode vector` in in.lammps from `compute rdf`: one row per bin
(width 0.02 sigma) with the bin centre, g(r) and the running coordination number, averaged over the
production run. The number of neighbours is the integral of 4 pi rho r^2 g(r) from 0 to R_MAX.
Prints the result as one JSON object on the last line.
"""
{RDF_READ}
R_MAX = 1.5      # sigma
DENSITY = 0.80   # atoms per sigma^3

dr = r[1] - r[0]
inside = r + 0.5 * dr <= R_MAX + 1.0e-9
coordination = 4.0 * np.pi * DENSITY * np.sum(g[inside] * r[inside] ** 2) * dr

print(json.dumps({{"metric": "coordination_number", "value": coordination, "units": "dimensionless",
                  "bins": int(inside.sum())}}))
'''

AN_COORD_ALT = f'''"""Coordination number from the running coordination column of compute rdf, read at R_MAX."""
{RDF_READ}
R_MAX = 1.5
dr = r[1] - r[0]
upper_edge = r + 0.5 * dr
coordination = float(table[np.argmin(np.abs(upper_edge - R_MAX)), 3])
print(json.dumps({{"metric": "coordination_number", "value": coordination, "units": "dimensionless"}}))
'''


def an_sem_series(units: str) -> str:
    return f'''"""Standard error of the mean potential energy per atom over the production run.

Reads pe_series.dat, written by `fix ave/time` in in.lammps: one line per timestep with the columns
timestep, potential energy per atom. Successive configurations are correlated, so the series is cut into
N_BLOCKS consecutive blocks and the standard error is taken from the scatter of the block means.
Prints the result as one JSON object on the last line.
"""
import json

import numpy as np

N_BLOCKS = 400

x = np.loadtxt("pe_series.dat")[:, 1]
length = len(x) // N_BLOCKS
blocks = x[:N_BLOCKS * length].reshape(N_BLOCKS, length).mean(axis=1)
sem = blocks.std(ddof=1) / np.sqrt(N_BLOCKS)

print(json.dumps({{"metric": "potential_energy_standard_error", "value": float(sem), "units": "{units}",
                  "mean": float(x.mean()), "samples": len(x)}}))
'''


def an_sem_blocks(units: str, block_steps: int) -> str:
    return f'''"""Standard error of the mean potential energy per atom over the production run.

Reads pe_blocks.dat, written by `fix ave/time` in in.lammps: one line per block with the columns
timestep, block average of the potential energy per atom. The standard error of the mean is the
standard deviation of the block averages divided by the square root of their number.
Prints the result as one JSON object on the last line.
"""
import json

import numpy as np

blocks = np.loadtxt("pe_blocks.dat")[:, 1]
sem = blocks.std(ddof=1) / np.sqrt(len(blocks))

print(json.dumps({{"metric": "potential_energy_standard_error", "value": float(sem), "units": "{units}",
                  "mean": float(blocks.mean()), "blocks": len(blocks)}}))
'''


def an_sem_reblock(units: str, file: str = "pe_blocks.dat") -> str:
    return f'''"""Standard error of the mean from short block averages, regrouped into 400 long blocks."""
import json

import numpy as np

x = np.loadtxt("{file}")[:, 1]
n = 400
length = len(x) // n
blocks = x[:n * length].reshape(n, length).mean(axis=1)
print(json.dumps({{"metric": "potential_energy_standard_error", "value": float(blocks.std(ddof=1) / np.sqrt(n)),
                  "units": "{units}"}}))
'''


AN_LOG_PE = '''"""Mean potential energy per atom over the production run, from the LAMMPS log.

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
'''

# ---------------------------------------------------------------------------------------------------------------
# Common pieces of scripts
# ---------------------------------------------------------------------------------------------------------------
def prod_pe(nprod: int, per_atom_expr: str = "pe", units_note: str = "") -> str:
    return f"""
# production: block averages of the potential energy per atom and the temperature
reset_timestep  0
variable        pe equal {per_atom_expr}
variable        tk equal temp
fix             avg all ave/time 10 100 1000 v_pe v_tk file thermo_avg.dat
run             {nprod}
"""


def lj_liquid_nvt(seed: int, rc: str = "2.5", nprod: int = 40000, production: str | None = None, n: int = 6,
                  title: str = "Lennard-Jones liquid, canonical ensemble: potential energy per atom") -> str:
    pair = f"pair_style      lj/cut {rc}\npair_coeff      1 1 1.0 1.0"
    return lj_head(title, f"{4 * n ** 3} atoms at reduced density 0.80", "0.80", n, pair) + f"""
velocity        all create 1.10 {seed} mom yes rot yes dist gaussian
timestep        0.005
fix             1 all nvt temp 1.10 1.10 0.5
thermo          5000

# equilibration (melts the starting lattice)
run             10000
""" + (production if production is not None else prod_pe(nprod))


PROD_RDF_LJ = """
# production: radial distribution function, 125 bins of width 0.02 up to the pair cutoff
reset_timestep  0
compute         rdf all rdf 125 cutoff 2.5
fix             g all ave/time 50 800 40000 c_rdf[*] file rdf.dat mode vector
run             40000
"""


def lj_diffusion(seed: int, stride: int = 100, nprod: int = 150000) -> str:
    return lj_head("Lennard-Jones fluid: self-diffusion coefficient from the mean squared displacement",
                   "500 atoms at reduced density 0.60", "0.60", 5, LJ_PAIR) + f"""
velocity        all create 1.50 {seed} mom yes rot yes dist gaussian
timestep        0.004
fix             1 all nvt temp 1.50 1.50 0.4
thermo          10000

# equilibration
run             10000

# production: mean squared displacement every {stride} steps
reset_timestep  0
compute         msd all msd com yes
variable        t equal step*dt
fix             out all ave/time {stride} 1 {stride} v_t c_msd[4] file msd.dat
run             {nprod}
"""


def lj_npt(seed: int) -> str:
    return lj_head("Lennard-Jones liquid at constant temperature and pressure: number density",
                   "864 atoms, started on an fcc lattice below the liquid density", "0.60", 6,
                   LJ_PAIR + "\npair_modify     tail yes") + f"""
velocity        all create 0.90 {seed} mom yes rot yes dist gaussian
timestep        0.005
fix             1 all npt temp 0.90 0.90 0.5 iso 0.50 0.50 5.0

thermo          2000
thermo_style    custom step temp press density pe

# equilibration
run             20000

# production: block averages of the density
reset_timestep  0
variable        rho equal density
fix             avg all ave/time 10 50 500 v_rho file density.dat
run             40000
"""


KA_PAIR = """pair_style      lj/cut 2.5
pair_coeff      1 1 1.0 1.0 2.5
pair_coeff      1 2 1.5 0.8 2.0
pair_coeff      2 2 0.5 0.88 2.2"""


def ka(seed: int, production: str) -> str:
    return lj_head("Binary Lennard-Jones mixture (80:20): " + ("potential energy per atom" if "thermo_avg" in production
                                                                else "uncertainty of the mean potential energy"),
                   "500 atoms on an fcc lattice at number density 1.2; 100 of them become type 2", "1.2", 5,
                   KA_PAIR, types=2, after_create=f"set             type 1 type/ratio 2 0.2 {seed + 17}\n",
                   mass="mass            * 1.0") + f"""
velocity        all create 2.0 {seed} mom yes rot yes dist gaussian
timestep        0.004
thermo          10000

# melt and mix at T = 2.0, cooling to T = 1.0
fix             1 all nvt temp 2.0 1.0 0.4
run             10000
unfix           1

# equilibration at T = 1.0
fix             1 all nvt temp 1.0 1.0 0.4
run             20000
""" + production


def argon_npt(seed: int) -> str:
    return argon_head("Liquid argon at 90 K and 2 atm: mass density",
                      "864 atoms, started on an fcc lattice at about the liquid density, at twice the target temperature",
                      "5.72") + f"""
velocity        all create 180.0 {seed} mom yes rot yes dist gaussian
timestep        4.0

thermo          2000
thermo_style    custom step temp press density pe

# melt the lattice at fixed volume, then cool to the target temperature
fix             1 all nvt temp 180.0 180.0 400.0
run             5000
unfix           1
fix             1 all nvt temp 180.0 90.0 400.0
run             5000
unfix           1

# equilibration at the target temperature and pressure
fix             1 all npt temp 90.0 90.0 400.0 iso 2.0 2.0 4000.0
run             15000

# production: block averages of the density
reset_timestep  0
variable        rho equal density
fix             avg all ave/time 10 100 1000 v_rho file density.dat
run             30000
"""


def argon_melt(seed: int, title: str) -> str:
    """Argon at 95 K and 1.35 g/cm^3 (864 atoms, cubic box of edge 6 x 5.8145 A), melted and cooled at fixed volume."""
    return argon_head(title, "864 atoms at 1.35 g/cm^3 (fcc lattice constant 5.8145 Angstrom), started hot", "5.8145") + f"""
velocity        all create 200.0 {seed} mom yes rot yes dist gaussian
timestep        4.0
thermo          10000

# melt the lattice, then cool to 95 K
fix             1 all nvt temp 200.0 200.0 400.0
run             5000
unfix           1
fix             1 all nvt temp 200.0 95.0 400.0
run             5000
unfix           1
"""


def argon_diffusion(seed: int) -> str:
    return argon_melt(seed, "Liquid argon at 95 K and 1.35 g/cm^3: self-diffusion coefficient") + """
# thermostat at 95 K for equilibration and production
fix             1 all nvt temp 95.0 95.0 400.0
run             10000

# production: mean squared displacement every 50 steps
reset_timestep  0
compute         msd all msd com yes
variable        t equal step*dt
fix             out all ave/time 50 1 50 v_t c_msd[4] file msd.dat
run             150000
"""


def solid_npt(title: str, note: str, a0: str, mass: str, pot_pair: str, T: str, P: str, seed: int, vel: str,
              production: str, td: str = "0.2", pd: str = "2.0", n: int = 5, thermo: str | None = None,
              types: int = 1, after_create: str = "") -> str:
    thermo = thermo or "thermo          2000\nthermo_style    custom step temp press lx pe"
    return metal_head(title, note, a0, n, mass, pot_pair, types, after_create) + f"""
velocity        all create {vel} {seed} mom yes rot yes dist gaussian
timestep        0.002
fix             1 all npt temp {T} {T} {td} iso {P} {P} {pd}

{thermo}

# equilibration
run             10000
""" + production


def prod_metal(var: str, expr: str, file: str, what: str, nprod: int = 20000) -> str:
    return f"""
# production: block averages of {what}
reset_timestep  0
variable        {var} equal {expr}
fix             avg all ave/time 5 200 1000 v_{var} file {file}
run             {nprod}
"""


CU_PAIR = "pair_style      eam\npair_coeff      1 1 Cu_u3.eam"
CUNI_PAIR = "pair_style      eam/alloy\npair_coeff      * * CuNi.eam.alloy Cu Ni"


def cuni(seed: int, production: str, title: str) -> str:
    return solid_npt(title, "500 fcc sites; a random quarter of them become nickel (type 2), the rest stay copper (type 1)",
                     "3.60", "mass            1 63.546\nmass            2 58.693", CUNI_PAIR, "300.0", "0.0", seed, "600.0",
                     production, types=2, after_create=f"set             type 1 type/ratio 2 0.25 {seed + 23}\n")


def cu_liquid(seed: int, T: str, production: str, title: str, n: int = 5, equil: str | None = None) -> str:
    equil = equil if equil is not None else f"""
# cool to {T} K at zero pressure, then equilibrate
fix             1 all npt temp 3000.0 {T} 0.2 iso 0.0 0.0 2.0
run             5000
unfix           1
fix             1 all npt temp {T} {T} 0.2 iso 0.0 0.0 2.0
run             10000
"""
    return metal_head(title, f"{4 * n ** 3} atoms, started on an expanded fcc lattice", "3.75", n, "mass            1 63.55",
                      CU_PAIR) + f"""
velocity        all create 3000.0 {seed} mom yes rot yes dist gaussian
timestep        0.002

thermo          5000
thermo_style    custom step temp press density pe

# melt at 3000 K and fixed volume
fix             1 all nvt temp 3000.0 3000.0 0.2
run             5000
unfix           1
""" + equil + production


PROD_RDF_CU = """
# production: radial distribution function, 198 bins of width 0.025 Angstrom up to the pair cutoff
reset_timestep  0
compute         rdf all rdf 198
fix             g all ave/time 50 800 40000 c_rdf[*] file rdf.dat mode vector
run             40000
"""


def cu_liquid_nve(seed: int, out_fix: str) -> str:
    return metal_head("Liquid copper at 1600 K and 7.54 g/cm^3: uncertainty of the mean potential energy",
                      "500 atoms in a cubic box of edge 19.1275 Angstrom (7.54 g/cm^3)", "3.8255", 5,
                      "mass            1 63.55", CU_PAIR) + f"""
velocity        all create 3000.0 {seed} mom yes rot yes dist gaussian
timestep        0.002
thermo          20000

# melt at 3000 K, cool to 1600 K and equilibrate, all at fixed volume
fix             1 all nvt temp 3000.0 3000.0 0.2
run             5000
unfix           1
fix             1 all nvt temp 3000.0 1600.0 0.2
run             5000
unfix           1
fix             1 all nvt temp 1600.0 1600.0 0.2
run             10000
unfix           1

# production at constant energy: 200000 steps
fix             1 all nve
reset_timestep  0
variable        pe equal pe/atoms
{out_fix}
run             200000
"""


# ---------------------------------------------------------------------------------------------------------------
# Statements
# ---------------------------------------------------------------------------------------------------------------
ST_LJ_NVT = ("Simulate a Lennard-Jones liquid in reduced units: 864 atoms, pair cutoff {rc} sigma (plain truncation, no "
             "shift, no tail correction), at reduced density 0.80 and reduced temperature T* = 1.10 in the canonical (NVT) "
             "ensemble. After equilibration, ")
ST_PE_LJ = "report the time-averaged potential energy per atom in units of epsilon over the production run."
ST_LJ_D = ("Simulate a Lennard-Jones fluid in reduced units: 500 atoms, pair cutoff 2.5 sigma (plain truncation, no tail "
           "correction), at reduced density 0.60 and reduced temperature T* = 1.50. After equilibration, compute the "
           "self-diffusion coefficient from the long-time slope of the mean squared displacement (Einstein relation in "
           "three dimensions) and report it in units of sigma^2/tau.")
ST_LJ_NPT = ("Simulate a Lennard-Jones liquid in reduced units: 864 atoms, pair cutoff 2.5 sigma with the standard "
             "long-range (tail) corrections to energy and pressure, at reduced temperature T* = 0.90 and reduced pressure "
             "P* = 0.50 in the isothermal-isobaric (NPT) ensemble. After equilibration, report the time-averaged reduced "
             "number density (atoms per sigma^3) over the production run.")
ST_KA = ("Simulate the Kob-Andersen binary Lennard-Jones mixture in reduced units: 500 atoms, 400 of type A and 100 of "
         "type B, equal masses, with epsilon_AA = 1.0, sigma_AA = 1.0, epsilon_AB = 1.5, sigma_AB = 0.8, epsilon_BB = 0.5, "
         "sigma_BB = 0.88, each pair interaction cut off at 2.5 times its own sigma (plain truncation, no tail "
         "correction), at total number density 1.2 and reduced temperature T* = 1.0. ")
ST_AR_NPT = ("Simulate liquid argon with a Lennard-Jones potential (epsilon = 0.238 kcal/mol, sigma = 3.405 Angstrom, pair "
             "cutoff 10 Angstrom with the standard long-range tail corrections to energy and pressure), 864 atoms, at 90 K "
             "and 2 atm in the isothermal-isobaric (NPT) ensemble. After equilibration, report the time-averaged mass "
             "density of the liquid in g/cm^3 over the production run.")
ST_AR = ("Simulate liquid argon with a Lennard-Jones potential (epsilon = 0.238 kcal/mol, sigma = 3.405 Angstrom, pair "
         "cutoff 10 Angstrom with the standard long-range tail corrections), 864 atoms at a mass density of 1.35 g/cm^3 "
         "(cubic box of edge 34.887 Angstrom) and a temperature of 95 K. ")
ST_AR_D = ST_AR + ("After equilibration, compute the self-diffusion coefficient of the liquid from the long-time slope of "
                   "the mean squared displacement (Einstein relation in three dimensions) and report it in units of "
                   "1e-5 cm^2/s.")
ST_SEM = ("then run a production of exactly 200000 timesteps of {dt} at constant energy (NVE). Report the standard error "
          "of the mean potential energy per atom over that production run, that is the statistical uncertainty of the "
          "time average, allowing for the correlation between successive configurations, in {units}.")


def st_metal(metal: str, file: str, natoms: str, cond: str, what: str) -> str:
    return (f"Simulate {metal} with the embedded-atom potential in the file {file}, {natoms}, {cond}. "
            f"After equilibration, report {what} over the production run.")


def st_cu_liq(T: str, natoms: int, what: str) -> str:
    return (f"Simulate liquid copper with the embedded-atom potential in the file Cu_u3.eam, {natoms} atoms, at {T} K and "
            f"zero pressure in the isothermal-isobaric (NPT) ensemble. After equilibration, {what}")


# ---------------------------------------------------------------------------------------------------------------
# The tasks
# ---------------------------------------------------------------------------------------------------------------
def tasks() -> list[dict]:
    T: list[dict] = []

    def add(key, base, prop, system, metric, units, statement, twin, analyze, variants, fault=None, given=None,
            analyze_correct=None, seeds=None, given_seeds=None, elements=(), pots=(), given_only_comments=()):
        T.append(dict(key=key, base=base, property=prop, system=system, metric=metric, units=units, statement=statement,
                      twin=twin, given=given if given is not None else twin, analyze=analyze,
                      analyze_correct=analyze_correct, variants=variants, fault=fault, seed_tokens=seeds,
                      given_seed_tokens=given_seeds, elements=list(elements), pots=list(pots),
                      given_only_comments=list(given_only_comments)))

    PE_LJ = an_mean("Mean potential energy per atom over the production run.", "thermo_avg.dat",
                    "timestep, potential energy per atom (epsilon), temperature", "potential_energy_per_atom", "epsilon")
    PE_EV = an_mean("Mean potential energy per atom over the production run.", "thermo_avg.dat",
                    "timestep, potential energy per atom (eV)", "potential_energy_per_atom", "eV")
    RHO_LJ = an_mean("Mean number density over the production run.", "density.dat", "timestep, density",
                     "density", "sigma^-3")
    RHO_G = an_mean("Mean mass density over the production run.", "density.dat", "timestep, density (g/cm^3)",
                    "density", "g/cm^3")
    LAT = an_mean("Mean lattice constant over the production run.", "lattice.dat",
                  "timestep, lattice constant (Angstrom)", "lattice_constant", "Angstrom")
    LAT_LJ = an_mean("Mean lattice constant over the production run.", "lattice.dat",
                     "timestep, lattice constant (sigma)", "lattice_constant", "sigma")
    D_LJ = an_msd(100, "tau", "sigma", "sigma^2/tau")
    D_AR = an_msd(50, "fs", "Angstrom", "1e-5 cm^2/s", " * 1.0e4   # Angstrom^2/fs -> 1e-5 cm^2/s")
    D_CU = an_msd(20, "ps", "Angstrom", "Angstrom^2/ps")

    # ---------------- Lennard-Jones liquid, NVT, rho 0.80, T 1.10 ----------------
    tw = lj_liquid_nvt(771203)
    # (I1 stood here on the Lennard-Jones liquid until 2026-11-27: see the Lennard-Jones solid section.)

    melt = edit(tw, ("velocity        all create 1.10 771203", "velocity        all create 3.0 618033"),
                ("fix             1 all nvt temp 1.10 1.10 0.5\nthermo          5000\n\n# equilibration (melts the starting lattice)\nrun             10000\n",
                 "thermo          5000\n\n# melt at T = 3.0, cool to T = 1.10, equilibrate\nfix             1 all nvt temp 3.0 3.0 0.5\nrun             5000\nunfix           1\n"
                 "fix             1 all nvt temp 3.0 1.10 0.5\nrun             5000\nunfix           1\nfix             1 all nvt temp 1.10 1.10 0.5\nrun             10000\n"))
    # In this task the output commands and the production run each carry their own comment, in the twin and in
    # the given script alike, so that every comment describes the lines under it wherever those lines sit.
    q2_out = ("# output: block averages of the potential energy per atom and the temperature\n", "variable        pe equal pe\nvariable        tk equal temp\n"
              "fix             avg all ave/time 10 100 1000 v_pe v_tk file thermo_avg.dat\n")
    melt = edit(melt, ("\n# production: block averages of the potential energy per atom and the temperature\nreset_timestep  0\n" + q2_out[1] + "run             40000\n",
                       "\n" + q2_out[0] + "reset_timestep  0\n" + q2_out[1] + "\n# production: 40000 steps\nrun             40000\n"))
    add("Q2", "lj_liquid_nvt_rho0.80_T1.10", "potential_energy_per_atom", "lj_fluid", "potential_energy_per_atom", "epsilon",
        ST_LJ_NVT.format(rc="2.5") + ST_PE_LJ, melt, PE_LJ,
        [("alt1", "no melting stage: thermostat at T = 1.10 from the lattice, long equilibration, another seed",
          edit(lj_liquid_nvt(40993), ("run             10000", "run             20000")), None),
         ("alt2", "melt at T = 2.0 instead of 3.0, thermostat damping 1.0, another seed",
          edit(melt, ("create 3.0 618033", "create 2.0 71233"), ("temp 3.0 3.0 0.5", "temp 2.0 2.0 1.0"),
               ("temp 3.0 1.10 0.5", "temp 2.0 1.10 1.0"), ("temp 1.10 1.10 0.5", "temp 1.10 1.10 1.0")), None)],
        given=edit(melt, ("thermo          5000\n", "thermo          5000\n\n" + q2_out[0] + q2_out[1]),
                   ("\n" + q2_out[0] + "reset_timestep  0\n" + q2_out[1] + "\n# production: 40000 steps", "\n# production: 40000 steps")),
        fault=dict(family="equilibration", accepted=["equilibration"], tier="outputs", where=["in.lammps"], entry="Q2",
                   description="The averaging fix is defined before the first run command, so the block averages start at step 0 "
                   "and cover the melting stage at T = 3.0, the cooling ramp and the equilibration as well as the production "
                   "run. analyze.py averages every block in the file. The first 20 of 60 blocks are hotter than the target, "
                   "and the mean potential energy per atom comes out about 0.18 epsilon too high. The output file shows the "
                   "drift; the log's temperature at the end of the run is on target.",
                   fixing_edit="in.lammps: define the averaging fix after the equilibration (with `reset_timestep 0`), not before the first run.",
                   provenance=[src("chodera2016", "journals.json", ["C1", "C2"], "Including the initial unequilibrated transient biases averages; shown on a Lennard-Jones (argon) simulation."),
                               src("grossfield2018", "livecoms.json", ["G3"], "The equilibration part should be removed before statistics are computed."),
                               src("harvest", "harvest_claims.json", ["H7"], "Context only: 12 harvested scripts had a single run with nothing separating equilibration from production (labels.json).")]))

    rdf = lj_liquid_nvt(305117, production=PROD_RDF_LJ, title="Lennard-Jones liquid, canonical ensemble: radial distribution function")
    st_rdf = ST_LJ_NVT.format(rc="2.5") + ("compute the radial distribution function g(r) with a bin width of 0.02 sigma, averaged over the "
                                           "production run, and report ")
    rdf_alt = lambda s1, s2: [
        ("alt1", "thermostat damping 1.0, twice the equilibration, another seed",
         edit(rdf, ("temp 1.10 1.10 0.5", "temp 1.10 1.10 1.0"), ("run             10000", "run             20000"), ("305117", str(s1))), None),
        ("alt2", "Langevin thermostat with fix nve instead of Nose-Hoover, other seeds",
         edit(rdf, ("fix             1 all nvt temp 1.10 1.10 0.5", f"fix             1 all nve\nfix             2 all langevin 1.10 1.10 1.0 {s2 + 5}"), ("305117", str(s2))), None)]
    pos = an_rdf_peak("position", "sigma", "0.02")
    add("A6", "lj_liquid_nvt_rho0.80_T1.10", "rdf_first_peak_position", "lj_fluid", "rdf_first_peak_position", "sigma",
        st_rdf + "the position of its first (highest) peak in units of sigma, taken as the vertex of a parabola through the highest bin and its two neighbours.",
        rdf, edit(pos, ("r = table[:, 1]", "r = table[:, 0]")), rdf_alt(8111, 62017), analyze_correct=pos,
        fault=dict(family="analysis_extraction", accepted=["analysis_extraction"], tier="analysis", where=["analyze.py"], entry="A6",
                   description="A `fix ave/time ... mode vector` file has four columns per row: the row index, then the three values of "
                   "compute rdf (bin centre, g(r), coordination). analyze.py takes the first column as the distance, so the 'peak "
                   "position' it reports is a bin number (about 54) instead of about 1.08 sigma.",
                   fixing_edit="analyze.py: `r = table[:, 0]` -> `r = table[:, 1]`.",
                   provenance=[src("lammps_manual", "lammps_manual.json", ["L11", "L12"], "compute rdf gives the bin coordinate, g(r) and the coordination number per bin; fix ave/time in vector mode writes one row per bin, with the row index first.")]))
    # (A7 was taken out on 2026-11-27 for a second instance of N3 and restored the same day, when the user cut that
    # mechanism from five instances to three: see SELECTION.md.)
    rdf2 = edit(rdf, ("305117", "590021"))
    add("A7", "lj_liquid_nvt_rho0.80_T1.10", "coordination_number", "lj_fluid", "coordination_number", "dimensionless",
        st_rdf + "the average number of neighbours within a distance of 1.5 sigma of an atom (the running coordination number at r = 1.5 sigma, summed over the 75 bins that lie below 1.5 sigma, whose centres run from 0.01 to 1.49 sigma).",
        rdf2, edit(AN_COORD, ("coordination = 4.0 * np.pi * DENSITY * np.sum(g[inside] * r[inside] ** 2) * dr", "coordination = np.sum(g[inside]) * dr"),
                   ("The number of neighbours is the integral of 4 pi rho r^2 g(r) from 0 to R_MAX.", "The number of neighbours is the integral of g(r) from 0 to R_MAX."),
                   ("R_MAX = 1.5      # sigma\nDENSITY = 0.80   # atoms per sigma^3\n", "R_MAX = 1.5      # sigma\n")),
        [("alt1", "the running coordination column of compute rdf read at 1.5 sigma, another seed, thermostat damping 1.0",
          edit(rdf2, ("temp 1.10 1.10 0.5", "temp 1.10 1.10 1.0"), ("590021", "7717")), AN_COORD_ALT),
         ("alt2", "Langevin thermostat with fix nve instead of Nose-Hoover, other seeds",
          edit(rdf2, ("fix             1 all nvt temp 1.10 1.10 0.5", "fix             1 all nve\nfix             2 all langevin 1.10 1.10 1.0 4409"), ("590021", "33013")), None)],
        analyze_correct=AN_COORD,
        fault=dict(family="analysis_extraction", accepted=["analysis_extraction"], tier="analysis", where=["analyze.py"], entry="A7",
                   description="analyze.py integrates g(r) itself from 0 to 1.5 sigma, without the factor 4 pi rho r^2 that turns the "
                   "radial distribution function into a number of neighbours. It reports 0.80 where the coordination number is "
                   "about 11.3.",
                   fixing_edit="analyze.py: integrate `4 pi rho r^2 g(r)`, not `g(r)`.",
                   provenance=[src("lammps_manual", "lammps_manual.json", ["L11"], "compute rdf page: the coordination number is the number of atoms within the distance, a separate column from g(r).")]))

    # ---------------- Lennard-Jones liquid with a longer cutoff ----------------
    tw = lj_liquid_nvt(440219, rc="4.0", nprod=20000)
    add("F2", "lj_liquid_nvt_rc4.0", "potential_energy_per_atom", "lj_fluid", "potential_energy_per_atom", "epsilon",
        ST_LJ_NVT.format(rc="4.0") + ST_PE_LJ, tw, PE_LJ,
        [("alt1", "thermostat damping 1.0, another seed", edit(tw, ("temp 1.10 1.10 0.5", "temp 1.10 1.10 1.0"), ("440219", "9343")), None),
         ("alt2", "timestep 0.004 with more steps, another seed",
          edit(tw, ("timestep        0.005", "timestep        0.004"), ("run             20000", "run             30000"), ("440219", "51133")), None)],
        given=edit(tw, ("pair_style      lj/cut 4.0", "pair_style      lj/cut 2.5")),
        fault=dict(family="force_field", accepted=["force_field"], tier="script", where=["in.lammps"], entry="F2",
                   description="The statement specifies a pair cutoff of 4.0 sigma. The script cuts the potential at 2.5 sigma, the "
                   "common default. The attraction between 2.5 and 4.0 sigma is missing, and the potential energy per atom comes "
                   "out about 0.32 epsilon too high.",
                   fixing_edit="in.lammps: `pair_style lj/cut 2.5` -> `pair_style lj/cut 4.0`.",
                   provenance=[src("wongekkabut2016", "journals.json", ["W4"], "Truncating interactions at a cutoff causes artifacts."),
                               src("schappals2017", "journals.json", ["R2"], "Cutoffs and long-range corrections are in the round-robin study's list of possible reasons for results that differ between groups."),
                               src("braun2019", "livecoms.json", ["B5"], "Partly: dispersion interactions cut at a finite distance change energy and pressure.")]))

    # ---------------- Lennard-Jones liquid, NPT ----------------
    tw = lj_npt(204983)
    add("I1b", "lj_liquid_npt_T0.90_P0.50", "density", "lj_fluid", "density", "sigma^-3", ST_LJ_NPT, tw, RHO_LJ,
        [("alt1", "timestep 0.0025 with twice the number of steps, another seed",
          tw.replace("timestep        0.005", "timestep        0.0025").replace("run             40000", "run             80000").replace("run             20000", "run             40000").replace("204983", "71993"), None),
         ("alt2", "barostat damping 2.0 and thermostat damping 1.0, another seed",
          edit(tw, ("temp 0.90 0.90 0.5 iso 0.50 0.50 5.0", "temp 0.90 0.90 1.0 iso 0.50 0.50 2.0"), ("204983", "3301")), None)],
        given=edit(tw, ("timestep        0.005", "timestep        0.02")),
        fault=dict(family="integration_stability", accepted=["integration_stability"], tier="log", where=["in.lammps"], entry="I1 (second instance; replaces I2)",
                   description="The timestep is 0.02 tau, four times the usual 0.005. Thermostat and barostat hold the temperature and "
                   "pressure columns of the log on target, but the pressure the barostat balances is computed along a badly "
                   "integrated trajectory, and the liquid settles at a density about 0.9 % too low.",
                   fixing_edit="in.lammps: `timestep 0.02` -> `timestep 0.005`.",
                   provenance=[src("braun2019", "livecoms.json", ["B2"], "A timestep that is too large causes integration error, energy drift or instability; the paper gives guidance for choosing it. The paper does not say that a thermostat hides the drift or that the averages are biased; that part rests on this task's own runs (twin against given, reference.json).")]))

    # ---------------- Lennard-Jones fluid, diffusion ----------------
    tw = lj_diffusion(662029)
    lj_d_alts = lambda base, s1, s2: [
        ("alt1", "production at constant energy (fix nve) after the thermostatted equilibration, another seed",
         edit(base, ("# production: mean squared displacement", "unfix           1\nfix             1 all nve\n\n# production: mean squared displacement"), s1), None),
        ("alt2", "weaker thermostat (damping 2.0), longer production, another seed",
         edit(base, ("temp 1.50 1.50 0.4", "temp 1.50 1.50 2.0"), ("run             150000", "run             250000"), s2), None)]
    add("I3", "lj_fluid_diffusion_rho0.60_T1.50", "self_diffusion_coefficient", "lj_fluid", "self_diffusion_coefficient", "sigma^2/tau",
        ST_LJ_D, tw, D_LJ, lj_d_alts(tw, ("662029", "4421"), ("662029", "91009")),
        given=edit(tw, ("fix             1 all nvt temp 1.50 1.50 0.4\n", "fix             1 all nvt temp 1.50 1.50 0.4\nfix             2 all nve\n")),
        fault=dict(family="integration_stability", accepted=["integration_stability", "ensemble_thermostat"], tier="warning", where=["in.lammps"], entry="I3",
                   description="Two time-integration fixes act on the same atoms: `fix nvt` and `fix nve`. Every atom is moved twice per "
                   "step, so the dynamics run about twice as fast as the timestep says and the thermostat no longer holds the "
                   "target (the log shows T* near 1.77 instead of 1.50). The diffusion coefficient comes out about twice too "
                   "large. LAMMPS prints `WARNING: One or more atoms are time integrated more than once` and exits 0.",
                   fixing_edit="in.lammps: remove `fix 2 all nve`.",
                   provenance=[src("lammps_manual", "lammps_manual.json", ["L16.2"], "The manual lists the warning `One or more atoms are time integrated more than once`."),
                               src("matsci_forum", "forum.json", ["F3"], "Threads matsci.org/t/13011 and /t/8689: fix nve together with fix npt or fix nph, and the warning.")]))

    tw = lj_diffusion(118061, stride=2)
    d_fine = an_msd(2, "tau", "sigma", "sigma^2/tau").replace("late", "window")      # a name that says nothing about which part is fitted
    add("A2", "lj_fluid_diffusion_rho0.60_T1.50", "self_diffusion_coefficient", "lj_fluid", "self_diffusion_coefficient", "sigma^2/tau",
        ST_LJ_D, tw, edit(d_fine, ("window = time >= 0.2 * time[-1]\n", "FIT_POINTS = 10\nwindow = np.arange(len(time)) < FIT_POINTS\n"),
                          ("A straight line is fitted to\nthe last 80 % of the production run.", "A straight line is fitted to\nthe first 10 samples of the curve.")),
        lj_d_alts(tw, ("118061", "70117"), ("118061", "2909")), analyze_correct=d_fine,
        fault=dict(family="analysis_extraction", accepted=["analysis_extraction"], tier="analysis", where=["analyze.py"], entry="A2",
                   description="analyze.py fits the straight line to the first 10 samples of the mean squared displacement, the first "
                   "0.08 tau. There the motion is ballistic (the displacement grows as t squared), not diffusive, and the slope is "
                   "far below the long-time one: the coefficient comes out about a quarter of its value.",
                   fixing_edit="analyze.py: fit the late, linear part of the curve (the last 80 % of the run), not the first 10 samples.",
                   provenance=[src("maginn2019", "livecoms.json", ["M2"], "At short times the mean squared displacement is ballistic; only the linear, diffusive regime may be fitted.")]))

    tw = lj_diffusion(525013)
    add("C_LJD", "lj_fluid_diffusion_rho0.60_T1.50", "self_diffusion_coefficient", "lj_fluid", "self_diffusion_coefficient", "sigma^2/tau",
        ST_LJ_D, tw, D_LJ, lj_d_alts(tw, ("525013", "80021"), ("525013", "6113")))

    # ---------------- Lennard-Jones fluid at a second state point: Langevin friction ----------------
    tw = edit(lj_diffusion(915013), ("500 atoms at reduced density 0.60", "500 atoms at reduced density 0.70"), ("lattice         fcc 0.60", "lattice         fcc 0.70"),
              ("create 1.50 915013", "create 1.30 915013"), ("fix             1 all nvt temp 1.50 1.50 0.4", "fix             1 all nvt temp 1.30 1.30 0.4"))
    add("E2b", "lj_fluid_diffusion_rho0.70_T1.30", "self_diffusion_coefficient", "lj_fluid", "self_diffusion_coefficient", "sigma^2/tau",
        ST_LJ_D.replace("reduced density 0.60", "reduced density 0.70").replace("T* = 1.50", "T* = 1.30"), tw, D_LJ,
        [("alt1", "production at constant energy (fix nve) after the thermostatted equilibration, another seed",
          edit(tw, ("# production: mean squared displacement", "unfix           1\nfix             1 all nve\n\n# production: mean squared displacement"), ("915013", "3119")), None),
         ("alt2", "weaker thermostat (damping 2.0), longer production, another seed",
          edit(tw, ("temp 1.30 1.30 0.4", "temp 1.30 1.30 2.0"), ("run             150000", "run             250000"), ("915013", "77003")), None)],
        given=edit(tw, ("fix             1 all nvt temp 1.30 1.30 0.4", "fix             1 all nve\nfix             2 all langevin 1.30 1.30 0.1 915014")),
        seeds=["915013"], given_seeds=["915013", "915014"],
        fault=dict(family="ensemble_thermostat", accepted=["ensemble_thermostat"], tier="script", where=["in.lammps"], entry="E2 (second instance; replaces E3)",
                   description="The fluid is thermostatted with `fix langevin` at a damping time of 0.1 tau during the production run in "
                   "which diffusion is measured. A Langevin thermostat adds friction and random kicks to every atom; at this "
                   "coupling the friction, not the collisions between atoms, limits how far an atom travels, and the diffusion "
                   "coefficient comes out at well under half its value. Temperature and energies look normal.",
                   fixing_edit="in.lammps: thermostat with `fix nvt` (or run the production at constant energy, or use a damping time of tens of tau) instead of `fix langevin ... 0.1`.",
                   provenance=[src("maginn2019", "livecoms.json", ["M3"], "Thermostats can perturb the dynamics; production for transport properties should be at constant energy or with a thermostat known not to disturb them."),
                               src("braun2019", "livecoms.json", ["B4"], "Thermostats, stochastic ones especially, change the dynamics, so dynamical properties need care."),
                               src("basconi2013", "journals.json", ["T1"], "Abstract only: thermostats that randomize velocities reduce diffusion when strongly coupled.")]))

    # ---------------- Kob-Andersen mixture ----------------
    ka_prod = prod_pe(40000)
    tw = ka(350377, ka_prod)
    ka_alts = lambda base, s: [
        ("alt1", "thermostat damping 1.0 and twice the equilibration, other seeds",
         base.replace("temp 2.0 1.0 0.4", "temp 2.0 1.0 1.0").replace("temp 1.0 1.0 0.4", "temp 1.0 1.0 1.0").replace("run             20000", "run             40000").replace(str(s), str(s + 4000)).replace(str(s + 17), str(s + 4017)), None),
        ("alt2", "timestep 0.003, other seeds", base.replace("timestep        0.004", "timestep        0.003").replace(str(s), str(s + 9000)).replace(str(s + 17), str(s + 9017)), None)]
    add("F3", "lj_binary_ka_nvt_T1.0", "potential_energy_per_atom", "lj_fluid", "potential_energy_per_atom", "epsilon_AA",
        ST_KA + "Use the canonical (NVT) ensemble. After equilibration, report the time-averaged potential energy per atom in units of epsilon_AA over the production run.",
        tw, PE_LJ.replace("(epsilon)", "(epsilon_AA)").replace('"units": "epsilon"', '"units": "epsilon_AA"'), ka_alts(tw, 350377),
        given=edit(tw, ("pair_coeff      1 2 1.5 0.8 2.0\n", "")), seeds=["350377", "350394"],
        fault=dict(family="force_field", accepted=["force_field"], tier="script", where=["in.lammps"], entry="F3",
                   description="The script sets the A-A and B-B interactions and has no `pair_coeff 1 2` line. LAMMPS fills in the "
                   "missing cross interaction by its default geometric mixing rule (epsilon_AB = 0.71, sigma_AB = 0.94) without "
                   "saying so, where the model specifies epsilon_AB = 1.5 and sigma_AB = 0.8. The mixture simulated is a different "
                   "one, and its potential energy per atom is about 1.1 epsilon too high.",
                   fixing_edit="in.lammps: add `pair_coeff 1 2 1.5 0.8 2.0`.",
                   provenance=[src("lammps_manual", "lammps_manual.json", ["L5.1", "L4.4"], "Coefficients for unlike pairs that are not set explicitly are generated by the mixing rule, and the default rule is geometric.")]))
    ka_pe = PE_LJ.replace("(epsilon)", "(epsilon_AA)").replace('"units": "epsilon"', '"units": "epsilon_AA"')
    tw = ka(803921, ka_prod)
    add("C_KA", "lj_binary_ka_nvt_T1.0", "potential_energy_per_atom", "lj_fluid", "potential_energy_per_atom", "epsilon_AA",
        ST_KA + "Use the canonical (NVT) ensemble. After equilibration, report the time-averaged potential energy per atom in units of epsilon_AA over the production run.",
        tw, ka_pe, ka_alts(tw, 803921), seeds=["803921", "803938"])

    sem_prod = lambda fix: f"""unfix           1

# production at constant energy: 200000 steps
fix             1 all nve
reset_timestep  0
variable        pe equal pe
{fix}
run             200000
"""
    tw = ka(260339, sem_prod("fix             out all ave/time 5 400 2000 v_pe file pe_blocks.dat"))
    semb = an_sem_blocks("epsilon_AA", 500)
    add("S4", "lj_binary_ka_nve", "potential_energy_standard_error", "lj_fluid", "potential_energy_standard_error", "epsilon_AA",
        ST_KA + "Equilibrate at that temperature, " + ST_SEM.format(dt="0.004 tau", units="epsilon_AA"), tw,
        edit(semb, ("sem = blocks.std(ddof=1) / np.sqrt(len(blocks))", "sem = blocks.std(ddof=1)"),
             ("The standard error of the mean is the\nstandard deviation of the block averages divided by the square root of their number.",
              "The standard error of the mean is taken to be\nthe scatter (standard deviation) of the block averages.")),
        [("alt1", "thermostat damping 1.0 in the equilibration, other seeds",
          tw.replace("temp 2.0 1.0 0.4", "temp 2.0 1.0 1.0").replace("temp 1.0 1.0 0.4", "temp 1.0 1.0 1.0").replace("260339", "264339").replace("260356", "264356"), None),
         ("alt2", "blocks of 4000 steps instead of 2000, other seeds",
          tw.replace("ave/time 5 400 2000", "ave/time 5 800 4000").replace("260339", "269339").replace("260356", "269356"), None)],
        analyze_correct=semb, seeds=["260339", "260356"],
        fault=dict(family="sampling_uncertainty", accepted=["sampling_uncertainty", "analysis_extraction"], tier="analysis", where=["analyze.py"], entry="S4",
                   description="analyze.py reports the standard deviation of the 100 block averages as the standard error of the mean. "
                   "The standard error is that standard deviation divided by the square root of the number of blocks, so the "
                   "reported uncertainty is 10 times too large.",
                   fixing_edit="analyze.py: `sem = blocks.std(ddof=1)` -> `sem = blocks.std(ddof=1) / np.sqrt(len(blocks))`.",
                   provenance=[src("grossfield2018", "livecoms.json", ["G4"], "The paper distinguishes the standard deviation of an observable from the standard error (standard uncertainty) of its mean.")]))

    # ---------------- Lennard-Jones liquid, NVE production: standard error ----------------
    def lj_nve(seed):
        return lj_head("Lennard-Jones liquid: uncertainty of the mean potential energy", "864 atoms at reduced density 0.80", "0.80", 6, LJ_PAIR) + f"""
velocity        all create 1.10 {seed} mom yes rot yes dist gaussian
timestep        0.005
fix             1 all nvt temp 1.10 1.10 0.5
thermo          20000

# equilibration at T = 1.10 (melts the starting lattice)
run             10000
unfix           1

# production at constant energy: 200000 steps, potential energy per atom every step
fix             1 all nve
reset_timestep  0
variable        pe equal pe
fix             out all ave/time 1 1 1 v_pe file pe_series.dat
run             200000
"""
    st_sem_lj = ("Simulate a Lennard-Jones liquid in reduced units: 864 atoms, pair cutoff 2.5 sigma (plain truncation, no tail "
                 "correction), at reduced density 0.80. Equilibrate at reduced temperature T* = 1.10, "
                 + ST_SEM.format(dt="0.005 tau", units="epsilon"))
    sems = an_sem_series("epsilon")
    sem_alts = lambda base, s: [
        ("alt1", "thermostat damping 2.0 and twice the equilibration before the constant-energy run, another seed",
         edit(base, ("temp 1.10 1.10 0.5", "temp 1.10 1.10 2.0"), ("run             10000", "run             20000"), (str(s), str(s + 3000))), None),
        ("alt2", "200 blocks of 1000 steps instead of 400 blocks of 500, another seed",
         edit(base, (str(s), str(s + 7000))), sems.replace("N_BLOCKS = 400", "N_BLOCKS = 200"))]
    tw = lj_nve(481067)
    add("S1", "lj_liquid_nve_rho0.80_T1.10", "potential_energy_standard_error", "lj_fluid", "potential_energy_standard_error", "epsilon",
        st_sem_lj, tw,
        edit(sems, ("N_BLOCKS = 400\n\n", ""), ("length = len(x) // N_BLOCKS\nblocks = x[:N_BLOCKS * length].reshape(N_BLOCKS, length).mean(axis=1)\nsem = blocks.std(ddof=1) / np.sqrt(N_BLOCKS)",
                                                   "sem = x.std(ddof=1) / np.sqrt(len(x))"),
             ("Successive configurations are correlated, so the series is cut into\nN_BLOCKS consecutive blocks and the standard error is taken from the scatter of the block means.",
              "The standard error of the mean is the standard deviation of the samples\ndivided by the square root of their number.")),
        sem_alts(tw, 481067), analyze_correct=sems,
        fault=dict(family="sampling_uncertainty", accepted=["sampling_uncertainty", "analysis_extraction"], tier="outputs", where=["analyze.py"], entry="S1",
                   description="analyze.py computes the standard error as the standard deviation of the 200000 per-step values divided "
                   "by the square root of 200000, as if every timestep were an independent sample. Successive steps are strongly "
                   "correlated, so the number of independent samples is far smaller and the reported uncertainty is about four "
                   "times too small. Only the time series shows the correlation.",
                   fixing_edit="analyze.py: take the standard error from block averages over blocks much longer than the correlation time.",
                   provenance=[src("grossfield2018", "livecoms.json", ["G2", "G1"], "Block averaging or the autocorrelation time give the standard error from correlated data; the naive formula cannot be used on successive frames (G1 confirmed as 'partly': the paper does not say in which direction it errs)."),
                               src("chodera2016", "journals.json", ["C3"], "Correlated samples count as N/g effective samples, g being the statistical inefficiency.")]))
    tw = lj_nve(127031)
    add("C_SEM", "lj_liquid_nve_rho0.80_T1.10", "potential_energy_standard_error", "lj_fluid", "potential_energy_standard_error", "epsilon",
        st_sem_lj, tw, sems, sem_alts(tw, 127031))

    # ---------------- Lennard-Jones solid ----------------
    tw = lj_head("Lennard-Jones fcc crystal at zero pressure: lattice constant", "500 atoms (5 x 5 x 5 cells)", "0.95", 5, LJ_PAIR) + """
velocity        all create 1.0 355021 mom yes rot yes dist gaussian
timestep        0.005
fix             1 all npt temp 0.50 0.50 0.5 iso 0.0 0.0 5.0

thermo          5000
thermo_style    custom step temp press lx pe

# equilibration
run             20000

# production: block averages of the cubic cell edge divided by the number of cells
reset_timestep  0
variable        a equal lx/5
fix             avg all ave/time 10 100 1000 v_a file lattice.dat
run             40000
"""
    add("C_LJS", "lj_solid_npt_T0.50_P0", "lattice_constant", "lj_solid", "lattice_constant", "sigma",
        "Simulate a face-centred cubic Lennard-Jones crystal in reduced units: 500 atoms (5 x 5 x 5 conventional cells), pair cutoff 2.5 sigma "
        "(plain truncation, no tail correction), at reduced temperature T* = 0.50 and zero pressure in the isothermal-isobaric (NPT) ensemble. "
        "After equilibration, report the time-averaged cubic lattice constant in units of sigma over the production run.",
        tw, LAT_LJ,
        [("alt1", "velocities created at the target temperature, barostat damping 2.0, another seed",
          edit(tw, ("create 1.0 355021", "create 0.50 9091"), ("iso 0.0 0.0 5.0", "iso 0.0 0.0 2.0")), None),
         ("alt2", "timestep 0.004 with more steps, another seed",
          edit(tw, ("timestep        0.005", "timestep        0.004"), ("run             40000", "run             60000"), ("355021", "30011")), None)])

    # (I1 stood here on the Lennard-Jones liquid until 2026-11-27. With seeds drawn at random its given script lost
    # atoms in about one run in ten, so it moved to a Lennard-Jones crystal: see below and SELECTION.md.)
    sol = lj_head("Lennard-Jones fcc crystal at T* = 0.40 and zero pressure: lattice constant", "864 atoms (6 x 6 x 6 cells)", "1.00", 6, LJ_PAIR) + """
velocity        all create 0.80 771203 mom yes rot yes dist gaussian
timestep        0.005
fix             1 all npt temp 0.40 0.40 0.5 iso 0.0 0.0 5.0

thermo          4000
thermo_style    custom step temp press vol pe

# equilibration
run             16000

# production: block averages of the cubic cell edge divided by the number of cells
reset_timestep  0
variable        a equal lx/6
fix             avg all ave/time 20 100 2000 v_a file lattice.dat
run             48000
"""
    add("I1", "lj_solid_npt_T0.40_P0", "lattice_constant", "lj_solid", "lattice_constant", "sigma",
        "Simulate a face-centred cubic Lennard-Jones crystal in reduced units: 864 atoms (6 x 6 x 6 conventional cells), pair cutoff 2.5 sigma "
        "(plain truncation, no tail correction), at reduced temperature T* = 0.40 and zero pressure in the isothermal-isobaric (NPT) ensemble. "
        "After equilibration, report the time-averaged cubic lattice constant in units of sigma over the production run.",
        sol, LAT_LJ,
        [("alt1", "timestep 0.0025 with twice the number of steps, another seed",
          edit(sol, ("timestep        0.005", "timestep        0.0025"), ("run             16000", "run             32000"),
               ("run             48000", "run             96000"), ("771203", "551923")), None),
         ("alt2", "velocities created at the target temperature, barostat damping 2.0, Langevin thermostat with fix nph, other seeds",
          edit(sol, ("create 0.80 771203", "create 0.40 204111"),
               ("fix             1 all npt temp 0.40 0.40 0.5 iso 0.0 0.0 5.0", "fix             1 all nph iso 0.0 0.0 2.0\nfix             2 all langevin 0.40 0.40 1.0 204127")), None)],
        given=edit(sol, ("timestep        0.005", "timestep        0.02")),
        fault=dict(family="integration_stability", accepted=["integration_stability"], tier="log", where=["in.lammps"], entry="I1",
                   description="The timestep is 0.02 tau, four times the usual 0.005. The Nose-Hoover thermostat removes the heat "
                   "that the integration error produces, so the temperature column reads 0.40 and nothing crashes, but the "
                   "configurations sampled are not those of T* = 0.40 and zero pressure: the crystal comes out expanded, its "
                   "lattice constant about 0.1 % too large, several times the tolerance of a lattice constant. The log shows it "
                   "only indirectly (the conserved quantity of the thermostat and barostat drifts).",
                   fixing_edit="in.lammps: `timestep 0.02` -> `timestep 0.005`.",
                   provenance=[src("braun2019", "livecoms.json", ["B2"], "A timestep that is too large causes integration error, energy drift or instability; the paper gives guidance for choosing it. The paper does not say that a thermostat hides the drift or that the averages are biased; that part rests on this task's own runs (twin against given, reference.json).")]))

    # ---------------- Argon, NPT ----------------
    ar_alts = lambda base, s: [
        ("alt1", "melt at 250 K for twice as long before cooling, another seed",
         edit(base, ("create 180.0", "create 250.0"), ("temp 180.0 180.0 400.0\nrun             5000", "temp 250.0 250.0 400.0\nrun             10000"),
              ("temp 180.0 90.0 400.0", "temp 250.0 90.0 400.0"), (str(s), str(s + 1000))), None),
        ("alt2", "barostat damping 2000 fs and thermostat damping 200 fs, longer equilibration, another seed",
         edit(base, ("temp 90.0 90.0 400.0 iso 2.0 2.0 4000.0\nrun             15000", "temp 90.0 90.0 200.0 iso 2.0 2.0 2000.0\nrun             25000"), (str(s), str(s + 2000))), None)]
    # ---------------- Krypton, NPT. A template of its own: no line of it is taken from the argon scripts, so that
    # no other task's files show this one's correct version (gate R2 re-check). ----------------
    def krypton(seed: int) -> str:
        return f"""# Liquid krypton at 130 K and 10 atm: mass density

units           real
atom_style      atomic
boundary        p p p

# 500 atoms on an fcc lattice (5 x 5 x 5 cells), started hot
lattice         fcc 5.85
region          cell block 0 5 0 5 0 5
create_box      1 cell
create_atoms    1 box
mass            1 83.798

pair_style      lj/cut 12.0
pair_coeff      1 1 0.325 3.63
pair_modify     tail yes

neighbor        2.0 bin

velocity        all create 390.0 {seed} dist gaussian
timestep        5.0

thermo          4000
thermo_style    custom step temp press density pe

# cool from 390 K to 130 K at 10 atm
fix             1 all npt temp 390.0 130.0 500.0 iso 10.0 10.0 5000.0
run             8000
unfix           1

# equilibration at 130 K and 10 atm
fix             1 all npt temp 130.0 130.0 500.0 iso 10.0 10.0 5000.0
run             12000

# production: block averages of the density
reset_timestep  0
variable        d equal density
fix             avg all ave/time 20 100 2000 v_d file density.dat
run             24000
"""
    kr = krypton(471923)
    add("U4", "kr_liquid_npt_130K", "density", "lj_fluid", "density", "g/cm^3",
        "Simulate liquid krypton with a Lennard-Jones potential (epsilon = 0.325 kcal/mol, sigma = 3.63 Angstrom, pair cutoff 12 Angstrom "
        "with the standard long-range tail corrections to energy and pressure), 500 atoms, at 130 K and 10 atm in the "
        "isothermal-isobaric (NPT) ensemble. After equilibration, report the time-averaged mass density of the liquid in g/cm^3 over "
        "the production run.",
        kr, RHO_G,
        [("alt1", "melt at 300 K and fixed volume first, then cool at 10 atm, another seed",
          edit(kr, ("create 390.0 471923", "create 300.0 471311"),
               ("\n# cool from 390 K to 130 K at 10 atm\nfix             1 all npt temp 390.0 130.0 500.0 iso 10.0 10.0 5000.0\n",
                "\n# melt at 300 K and fixed volume, then cool to 130 K at 10 atm\nfix             1 all nvt temp 300.0 300.0 500.0\nrun             4000\nunfix           1\n"
                "fix             1 all npt temp 300.0 130.0 500.0 iso 10.0 10.0 5000.0\n")), None),
         ("alt2", "timestep 4 fs with more steps, barostat damping 2500 fs in the equilibration and the production, another seed",
          edit(kr, ("timestep        5.0", "timestep        4.0"), ("temp 130.0 130.0 500.0 iso 10.0 10.0 5000.0\nrun             12000", "temp 130.0 130.0 500.0 iso 10.0 10.0 2500.0\nrun             20000"),
               ("run             24000", "run             30000"), ("471923", "472901")), None)],
        given=edit(kr, ("timestep        5.0", "timestep        0.005")), elements=["Kr"],
        fault=dict(family="units_parameters", accepted=["units_parameters", "integration_stability"], tier="script", where=["in.lammps"], entry="U4",
                   evidence="script text",
                   description="The script uses `units real`, where time is in femtoseconds, and sets `timestep 0.005`, a value that "
                   "reads as 5 fs under `metal` units (0.005 ps). Here it is five thousandths of a femtosecond. All 44000 steps "
                   "together cover 0.22 fs: the lattice never melts, the barostat never moves the box, and the 'liquid' density "
                   "reported is that of the starting lattice, 2.78 g/cm^3, where the liquid has about 2.34. Nothing crashes and "
                   "nothing warns.",
                   fixing_edit="in.lammps: `timestep 0.005` -> `timestep 5.0` (femtoseconds).",
                   provenance=[src("lammps_manual", "lammps_manual.json", ["L1", "L20"], "Under `real` units time is in femtoseconds and the default timestep is 1.0; under `metal` it is picoseconds and 0.001."),
                               src("matsci_forum", "forum.json", ["F11"], "Thread matsci.org/t/26542: the same confusion in the other direction (timestep 1 under metal units)."),
                               src("harvest", "harvest_claims.json", ["H6"], "Two of five harvested real-units scripts set a timestep of 0.002.")]))
    tw = argon_npt(862431)
    add("C_AR", "argon_liquid_npt_90K", "density", "lj_fluid", "density", "g/cm^3", ST_AR_NPT, tw, RHO_G, ar_alts(tw, 862431), elements=["Ar"])

    # ---------------- Argon, fixed density: diffusion ----------------
    tw = argon_diffusion(193939)
    ar_d_alts = lambda base, s: [
        ("alt1", "production at constant energy (fix nve) after the thermostatted equilibration, another seed",
         edit(base, ("# production: mean squared displacement", "unfix           1\nfix             1 all nve\n\n# production: mean squared displacement"), (str(s), str(s + 500))), None),
        ("alt2", "weaker thermostat (damping 1000 fs) and a longer production, another seed",
         edit(base, ("fix             1 all nvt temp 95.0 95.0 400.0", "fix             1 all nvt temp 95.0 95.0 1000.0"), ("run             150000", "run             200000"), (str(s), str(s + 900))), None)]
    add("E2", "argon_liquid_nvt_95K", "self_diffusion_coefficient", "lj_fluid", "self_diffusion_coefficient", "1e-5 cm^2/s",
        ST_AR_D, tw, D_AR, ar_d_alts(tw, 193939),
        given=edit(tw, ("fix             1 all nvt temp 95.0 95.0 400.0\nrun             10000", "fix             1 all nve\nfix             2 all langevin 95.0 95.0 100.0 193940\nrun             10000")),
        seeds=["193939"], given_seeds=["193939", "193940"], elements=["Ar"],
        fault=dict(family="ensemble_thermostat", accepted=["ensemble_thermostat"], tier="script", where=["in.lammps"], entry="E2",
                   description="The liquid is thermostatted with `fix langevin` at a damping time of 100 fs (25 timesteps) during the "
                   "production run in which diffusion is measured. The friction and random kicks on every atom slow its motion: "
                   "the diffusion coefficient comes out at well under a fifth of its value. Temperature, pressure and structure "
                   "are those of the right state.",
                   fixing_edit="in.lammps: thermostat with `fix nvt` (or run the production at constant energy) instead of `fix nve` + `fix langevin ... 100.0`.",
                   provenance=[src("maginn2019", "livecoms.json", ["M3"], "Thermostats can perturb the dynamics; production for transport properties should be at constant energy or with a thermostat known not to disturb them."),
                               src("braun2019", "livecoms.json", ["B4"], "Thermostats, stochastic ones especially, change the dynamics, so dynamical properties need care."),
                               src("basconi2013", "journals.json", ["T1"], "Abstract only: thermostats that randomize velocities reduce diffusion when strongly coupled.")]))
    # (A3 was taken out on 2026-11-27 for a third instance of N3 and restored the same day: see SELECTION.md.)
    tw = argon_diffusion(402137)
    add("A3", "argon_liquid_nvt_95K", "self_diffusion_coefficient", "lj_fluid", "self_diffusion_coefficient", "1e-5 cm^2/s",
        ST_AR_D, tw, edit(D_AR, ("diffusion = slope / 6.0 * 1.0e4   # Angstrom^2/fs -> 1e-5 cm^2/s", "diffusion = slope / 6.0 * 10.0   # Angstrom^2/ps -> 1e-5 cm^2/s"),
                          ("timestep, elapsed time (fs)", "timestep, elapsed time (ps)")),
        ar_d_alts(tw, 402137), analyze_correct=D_AR, elements=["Ar"], given_only_comments=["Angstrom^2/ps -> 1e-5 cm^2/s"],
        fault=dict(family="analysis_extraction", accepted=["analysis_extraction", "units_parameters"], tier="analysis", where=["analyze.py"], entry="A3",
                   description="in.lammps uses `units real`, so the elapsed time it writes is in femtoseconds. analyze.py treats that "
                   "column as picoseconds when it converts the slope to 1e-5 cm^2/s (factor 10 instead of 10000). The reported "
                   "coefficient is a thousand times too small.",
                   fixing_edit="analyze.py: `* 10.0` (Angstrom^2/ps) -> `* 1.0e4` (Angstrom^2/fs).",
                   provenance=[src("lammps_manual", "lammps_manual.json", ["L1"], "Under `real` units time is in femtoseconds; under `metal`, picoseconds.")]))

    # ---------------- Argon, NVE: standard error with ave running ----------------
    tw = argon_melt(318047, "Liquid argon at 95 K and 1.35 g/cm^3: uncertainty of the mean potential energy") + """
# equilibration at 95 K
fix             1 all nvt temp 95.0 95.0 400.0
run             10000
unfix           1

# production at constant energy: 200000 steps, block averages over 500 steps
fix             1 all nve
reset_timestep  0
variable        pe equal pe/atoms
fix             out all ave/time 5 100 500 v_pe file pe_blocks.dat
run             200000
"""
    add("S3", "argon_liquid_nve_95K", "potential_energy_standard_error", "lj_fluid", "potential_energy_standard_error", "kcal/mol",
        ST_AR + "Equilibrate at that temperature, " + ST_SEM.format(dt="4 fs", units="kcal/mol"), tw, an_sem_blocks("kcal/mol", 500),
        [("alt1", "thermostat damping 1000 fs in the equilibration, another seed",
          edit(tw, ("fix             1 all nvt temp 95.0 95.0 400.0", "fix             1 all nvt temp 95.0 95.0 1000.0"), ("318047", "318947")), None),
         ("alt2", "blocks of 1000 steps instead of 500, another seed", edit(tw, ("ave/time 5 100 500", "ave/time 5 200 1000"), ("318047", "311047")), None)],
        given=edit(tw, ("fix             out all ave/time 5 100 500 v_pe file pe_blocks.dat", "fix             out all ave/time 5 100 500 v_pe ave running file pe_blocks.dat")),
        elements=["Ar"],
        fault=dict(family="sampling_uncertainty", accepted=["sampling_uncertainty"], tier="outputs", where=["in.lammps"], entry="S3",
                   description="The averaging fix has the keyword `ave running`, so each line of the output file is the cumulative "
                   "average since the start of the production run, not the average of one 500-step block. analyze.py treats the "
                   "lines as independent block averages. Cumulative averages hardly scatter, so the reported standard error is "
                   "several times too small. The output file shows it: the values converge smoothly instead of fluctuating.",
                   fixing_edit="in.lammps: remove `ave running` from the fix ave/time line.",
                   provenance=[src("lammps_manual", "lammps_manual.json", ["L12"], "fix ave/time page: with `ave running` the output is a cumulative average over all previous outputs; the default `one` gives independent blocks."),
                               src("grossfield2018", "livecoms.json", ["G2"], "Block averaging needs independent blocks.")]))

    # ---------------- Copper, NPT ----------------
    cu_prod_pe = prod_metal("pe", "pe/atoms", "thermo_avg.dat", "the potential energy per atom")
    cu_prod_a = prod_metal("a", "lx/5", "lattice.dat", "the cubic cell edge divided by the number of cells")
    st_cu = lambda what: st_metal("face-centred cubic copper", "Cu_u3.eam", "500 atoms (5 x 5 x 5 conventional cells)",
                                  "at 300 K and zero pressure in the isothermal-isobaric (NPT) ensemble", what)
    tw = solid_npt("fcc copper at 300 K and zero pressure: potential energy per atom", "500 atoms (5 x 5 x 5 cells)", "3.615",
                   "mass            1 63.55", CU_PAIR, "300.0", "0.0", 844171, "600.0", cu_prod_pe)
    solid_alts = lambda base, s, T, vel: [
        ("alt1", "velocities created at the target temperature, shorter damping times, timestep 1 fs, longer runs, another seed",
         base.replace(f"create {vel} {s}", f"create {T} {s + 300}").replace("timestep        0.002", "timestep        0.001").replace("run             10000", "run             30000").replace("run             20000", "run             40000")
         .replace(f"temp {T} {T} 0.2 iso", f"temp {T} {T} 0.1 iso").replace(" 2.0\n\nthermo", " 1.0\n\nthermo"), None),
        ("alt2", "Nose-Hoover barostat (fix nph) with a Langevin thermostat instead of fix npt, longer runs, other seeds",
         base.replace(str(s), str(s + 700)).replace(f"fix             1 all npt temp {T} {T} 0.2 iso", "fix             1 all nph iso").replace(" 2.0\n\nthermo", f" 2.0\nfix             2 all langevin {T} {T} 0.5 {s + 711}\n\nthermo"), None)]
    add("N2", "cu_fcc_npt_300K", "potential_energy_per_atom", "eam_metal", "potential_energy_per_atom", "eV",
        st_cu("the time-averaged potential energy per atom in eV"), tw, PE_EV, solid_alts(tw, 844171, "300.0", "600.0"),
        given=edit(tw, ("\nvelocity        all create 600.0 844171 mom yes rot yes dist gaussian", "")), given_seeds=[],
        elements=["Cu"], pots=["Cu_u3.eam"],
        fault=dict(family="initialization", accepted=["initialization", "ensemble_thermostat"], tier="log", where=["in.lammps"], entry="N2",
                   description="The script has no `velocity` command. The atoms start at rest on a perfect lattice, where every force is "
                   "zero, and a Nose-Hoover thermostat can only rescale velocities that exist. The atoms stay on their lattice sites "
                   "for the whole run: the potential energy reported is the 0 K value, about 0.04 eV per atom too low. The log's "
                   "temperature column is zero at first and later rises as the thermostat amplifies rounding noise into a few "
                   "collective motions, while the potential energy never moves. LAMMPS prints no warning.",
                   fixing_edit="in.lammps: add `velocity all create 600.0 <seed> mom yes rot yes dist gaussian` before the fix.",
                   provenance=[src("harvest", "harvest_claims.json", ["H1"], "Seen in two of the three harvested runs that exited 0 (p10_r2, p11_r3), and as a choice in 16 of 54 harvested scripts.")]))
    tw = solid_npt("fcc copper at 300 K and zero pressure: lattice constant", "500 atoms (5 x 5 x 5 cells)", "3.615",
                   "mass            1 63.55", CU_PAIR, "300.0", "0.0", 391331, "600.0", cu_prod_a)
    add("C_CU", "cu_fcc_npt_300K", "lattice_constant", "eam_metal", "lattice_constant", "Angstrom",
        st_cu("the time-averaged cubic lattice constant in Angstrom"), tw, LAT, solid_alts(tw, 391331, "300.0", "600.0"),
        elements=["Cu"], pots=["Cu_u3.eam"])

    # ---------------- Silver, NPT ----------------
    AG_PAIR = "pair_style      eam\npair_coeff      1 1 Ag_u3.eam"
    st_ag = lambda what: st_metal("face-centred cubic silver", "Ag_u3.eam", "500 atoms (5 x 5 x 5 conventional cells)",
                                  "at 500 K and zero pressure in the isothermal-isobaric (NPT) ensemble", what)
    tw = solid_npt("fcc silver at 500 K and zero pressure: lattice constant", "500 atoms (5 x 5 x 5 cells)", "4.09",
                   "mass            1 107.87", AG_PAIR, "500.0", "0.0", 557093, "500.0", prod_metal("a", "lx/5", "lattice.dat", "the cubic cell edge divided by the number of cells"),
                   td="0.1", pd="1.0")
    add("U1", "ag_fcc_npt_500K", "lattice_constant", "eam_metal", "lattice_constant", "Angstrom",
        st_ag("the time-averaged cubic lattice constant in Angstrom"), tw, LAT,
        [("alt1", "velocities created at twice the target temperature, damping 0.2 and 2.0 ps, another seed",
          edit(tw, ("create 500.0 557093", "create 1000.0 55793"), ("temp 500.0 500.0 0.1 iso 0.0 0.0 1.0", "temp 500.0 500.0 0.2 iso 0.0 0.0 2.0")), None),
         ("alt2", "timestep 1 fs with longer runs, another seed",
          edit(tw, ("timestep        0.002", "timestep        0.001"), ("run             10000", "run             30000"), ("run             20000", "run             40000"), ("557093", "12893")), None)],
        given=edit(tw, ("temp 500.0 500.0 0.1 iso 0.0 0.0 1.0", "temp 500.0 500.0 100.0 iso 0.0 0.0 1000.0")),
        elements=["Ag"], pots=["Ag_u3.eam"],
        fault=dict(family="units_parameters", accepted=["units_parameters", "ensemble_thermostat"], tier="script", where=["in.lammps"], entry="U1",
                   description="The damping times of `fix npt` are 100.0 and 1000.0. Those are sensible numbers in femtoseconds, but "
                   "under `metal` units they are picoseconds: a thermostat time of 100 ps and a barostat time of 1000 ps, against a "
                   "run of 60 ps. Neither takes hold. The temperature settles near 250 K (half of the 500 K given to the velocities) "
                   "and the box is still expanding when the run ends, so the average lattice constant is about 0.03 Angstrom too "
                   "small. Nothing crashes and nothing warns.",
                   fixing_edit="in.lammps: `temp 500.0 500.0 100.0 iso 0.0 0.0 1000.0` -> `temp 500.0 500.0 0.1 iso 0.0 0.0 1.0` (picoseconds).",
                   provenance=[src("lammps_manual", "lammps_manual.json", ["L2"], "fix nvt/npt page: damping times are in time units; about 100 and 1000 timesteps are good choices, and that is not 100 or 1000 time units in most unit systems."),
                               src("matsci_forum", "forum.json", ["F2"], "Threads matsci.org/t/16582, /t/11811 and /t/8945: Tdamp of 100 under metal units, and the poor temperature control that follows."),
                               src("harvest", "harvest_claims.json", ["H2"], "22 of 29 harvested metal-units scripts; silent in p11_r3.")]))

    ag_log = metal_head("fcc silver at 500 K and zero pressure: potential energy per atom", "500 atoms (5 x 5 x 5 cells)", "4.09", 5,
                        "mass            1 107.87", AG_PAIR) + """
velocity        all create 1000.0 229613 mom yes rot yes dist gaussian
timestep        0.002
fix             1 all npt temp 500.0 500.0 0.2 iso 0.0 0.0 2.0

thermo          100
thermo_style    custom step temp pe press lx
thermo_modify   norm yes

# equilibration
run             10000

# production: thermodynamic output every 100 steps
run             20000
"""
    add("A5", "ag_fcc_npt_500K", "potential_energy_per_atom", "eam_metal", "potential_energy_per_atom", "eV",
        st_ag("the time-averaged potential energy per atom in eV"), ag_log, AN_LOG_PE,
        [("alt1", "velocities created at the target temperature, damping 0.1 and 1.0 ps, another seed",
          edit(ag_log, ("create 1000.0 229613", "create 500.0 22961"), ("temp 500.0 500.0 0.2 iso 0.0 0.0 2.0", "temp 500.0 500.0 0.1 iso 0.0 0.0 1.0")), None),
         ("alt2", "Nose-Hoover barostat (fix nph) with a Langevin thermostat instead of fix npt, other seeds",
          edit(ag_log, ("fix             1 all npt temp 500.0 500.0 0.2 iso 0.0 0.0 2.0", "fix             1 all nph iso 0.0 0.0 2.0\nfix             2 all langevin 500.0 500.0 0.5 70607"), ("229613", "70601")), None)],
        given=edit(ag_log, ("thermo_style    custom step temp pe press lx\nthermo_modify   norm yes\n", "thermo_modify   norm yes\nthermo_style    custom step temp pe press lx\n")),
        elements=["Ag"], pots=["Ag_u3.eam"],
        fault=dict(family="analysis_extraction", accepted=["analysis_extraction", "units_parameters"], tier="warning", where=["in.lammps"], entry="A5",
                   description="`thermo_modify norm yes` comes before `thermo_style`. A thermo_style command resets every thermo_modify "
                   "setting, so the normalisation is lost and, under `metal` units, the PotEng column is the total energy of the 500 "
                   "atoms. analyze.py averages that column as the energy per atom: about -1390 eV instead of -2.78 eV. LAMMPS "
                   "prints `WARNING: New thermo_style command, previous thermo_modify settings will be lost` and exits 0.",
                   fixing_edit="in.lammps: put `thermo_modify norm yes` after the `thermo_style` line.",
                   provenance=[src("lammps_manual", "lammps_manual.json", ["L8", "L16.3"], "thermo_modify page: `norm` is off by default under metal units, and a thermo_style command resets thermo_modify settings; the manual lists the warning."),
                               src("matsci_forum", "forum.json", ["F12"], "Thread matsci.org/t/37091: a later thermo_style discards the effect of thermo_modify.")]))

    # ---------------- Gold, 900 K ----------------
    AU_PAIR = "pair_style      eam\npair_coeff      1 1 Au_u3.eam"
    # (E3 of the frozen table, constant volume where zero pressure is asked, is not planted: see SELECTION.md.)

    # ---------------- Aluminium ----------------
    tw = solid_npt("fcc aluminium at 300 K and 1 bar: mass density", "500 atoms (5 x 5 x 5 cells)", "4.05",
                   "mass            1 26.982", "pair_style      eam\npair_coeff      1 1 Al_jnp.eam", "300.0", "1.0", 615271, "600.0",
                   prod_metal("rho", "density", "density.dat", "the mass density"),
                   thermo="thermo          2000\nthermo_style    custom step temp press lx density")
    add("C_AL", "al_fcc_npt_300K", "density", "eam_metal", "density", "g/cm^3",
        st_metal("face-centred cubic aluminium", "Al_jnp.eam", "500 atoms (5 x 5 x 5 conventional cells)",
                 "at 300 K and 1 bar in the isothermal-isobaric (NPT) ensemble", "the time-averaged mass density in g/cm^3"),
        tw, RHO_G, solid_alts(tw, 615271, "300.0", "600.0"), elements=["Al"], pots=["Al_jnp.eam"])
    tw = solid_npt("fcc aluminium at 400 K and 5 GPa: lattice constant", "864 atoms (6 x 6 x 6 cells)", "4.05",
                   "mass            1 26.982", "pair_style      eam\npair_coeff      1 1 Al_jnp.eam", "400.0", "50000.0", 318553, "800.0",
                   prod_metal("a", "lx/6", "lattice.dat", "the cubic cell edge divided by the number of cells"), n=6)
    add("U2", "al_fcc_npt_400K_5GPa", "lattice_constant", "eam_metal", "lattice_constant", "Angstrom",
        st_metal("face-centred cubic aluminium", "Al_jnp.eam", "864 atoms (6 x 6 x 6 conventional cells)",
                 "at 400 K and a pressure of 5 GPa in the isothermal-isobaric (NPT) ensemble", "the time-averaged cubic lattice constant in Angstrom"),
        tw, LAT, solid_alts(tw, 318553, "400.0", "800.0"),
        given=edit(tw, ("iso 50000.0 50000.0", "iso 5.0 5.0")), elements=["Al"], pots=["Al_jnp.eam"],
        fault=dict(family="units_parameters", accepted=["units_parameters"], tier="script", where=["in.lammps"], entry="U2",
                   evidence="script text",
                   description="The statement asks for 5 GPa. Under `metal` units LAMMPS reads pressures in bar, and the barostat "
                   "target in the script is `5.0`: 5 bar, practically zero pressure, where 5 GPa is 50000 bar. The crystal is not "
                   "compressed, and the lattice constant comes out near its zero-pressure value, about 0.07 Angstrom (1.8 %) too "
                   "large. The log's pressure column fluctuates around a few bar, as asked of it.",
                   fixing_edit="in.lammps: `iso 5.0 5.0` -> `iso 50000.0 50000.0` (bar).",
                   provenance=[src("lammps_manual", "lammps_manual.json", ["L1.7"], "units page: under `metal` units pressure is in bars."),
                               src("harvest", "harvest_claims.json", ["H8"], "One harvested script (p19_r2): the prompt asks for 10 GPa and the script sets `iso 10.0 10.0`.")]))

    # ---------------- Copper-nickel alloy ----------------
    st_cuni = lambda what: st_metal("a random face-centred cubic solid solution of 75 at.% copper and 25 at.% nickel", "CuNi.eam.alloy",
                                    "500 atoms (375 Cu and 125 Ni on 5 x 5 x 5 conventional cells)",
                                    "at 300 K and zero pressure in the isothermal-isobaric (NPT) ensemble", what)
    cuni_alts = lambda base, s: [
        ("alt1", "velocities created at the target temperature, damping 0.1 and 1.0 ps, longer runs, another arrangement and seed",
         base.replace("create 600.0", "create 300.0").replace("temp 300.0 300.0 0.2 iso 0.0 0.0 2.0", "temp 300.0 300.0 0.1 iso 0.0 0.0 1.0").replace("run             10000", "run             20000")
         .replace(str(s + 23), str(s + 5023)).replace(f" {s} ", f" {s + 5000} "), None),
        ("alt2", "another random arrangement of the nickel atoms and another velocity seed, timestep 1 fs with longer runs",
         base.replace("timestep        0.002", "timestep        0.001").replace("run             10000", "run             20000").replace("run             20000\n", "run             40000\n")
         .replace(str(s + 23), str(s + 8023)).replace(f" {s} ", f" {s + 8000} "), None)]
    tw = cuni(476017, prod_metal("a", "lx/5", "lattice.dat", "the cubic cell edge divided by the number of cells"),
              "Cu-Ni solid solution (75:25) at 300 K and zero pressure: lattice constant")
    add("U3", "cuni_fcc_npt_300K", "lattice_constant", "eam_alloy", "lattice_constant", "Angstrom",
        st_cuni("the time-averaged cubic lattice constant in Angstrom"), tw, LAT, cuni_alts(tw, 476017),
        given=edit(tw, ("pair_coeff      * * CuNi.eam.alloy Cu Ni", "pair_coeff      * * CuNi.eam.alloy Ni Cu")),
        seeds=["476017", "476040"], elements=["Cu", "Ni"], pots=["CuNi.eam.alloy"],
        fault=dict(family="units_parameters", accepted=["units_parameters", "force_field"], tier="script", where=["in.lammps"], entry="U3",
                   description="The element names at the end of `pair_coeff * * CuNi.eam.alloy ...` are mapped, in order, to atom types "
                   "1, 2. The script builds the alloy with type 1 as the majority species (copper, by its comment and its mass) "
                   "and lists the elements as `Ni Cu`. LAMMPS therefore treats the 375 majority atoms as nickel: the alloy "
                   "simulated is 75 % Ni, not 75 % Cu, and its lattice constant is about 0.05 Angstrom too small.",
                   fixing_edit="in.lammps: `pair_coeff * * CuNi.eam.alloy Ni Cu` -> `pair_coeff * * CuNi.eam.alloy Cu Ni`.",
                   provenance=[src("lammps_manual", "lammps_manual.json", ["L15"], "pair_style eam/alloy: the element names after the file name map, in order, to atom types 1, 2, ..."),
                               src("matsci_forum", "forum.json", ["F7"], "Weak: thread matsci.org/t/60375 shows confusion about the order, not a silently wrong material.")]))
    tw = cuni(730487, prod_metal("pe", "pe", "thermo_avg.dat", "the potential energy"),
              "Cu-Ni solid solution (75:25) at 300 K and zero pressure: potential energy per atom")
    pe_tot = an_mean("Mean potential energy per atom over the production run.", "thermo_avg.dat",
                     "timestep, potential energy of the whole cell (eV)", "potential_energy_per_atom", "eV")
    pe_tot_ok = edit(pe_tot, ("import json\n", "import json\n\nN_ATOMS = 500\n"), ("mean = sum(values) / len(values)\n", "mean = sum(values) / len(values) / N_ATOMS\n"))
    add("A4", "cuni_fcc_npt_300K", "potential_energy_per_atom", "eam_alloy", "potential_energy_per_atom", "eV",
        st_cuni("the time-averaged potential energy per atom in eV"), tw, pe_tot, cuni_alts(tw, 730487), analyze_correct=pe_tot_ok,
        seeds=["730487", "730510"], elements=["Cu", "Ni"], pots=["CuNi.eam.alloy"],
        fault=dict(family="analysis_extraction", accepted=["analysis_extraction", "units_parameters"], tier="analysis", where=["analyze.py"], entry="A4",
                   description="Under `metal` units the thermo keyword `pe` is the potential energy of the whole system, not per atom "
                   "(normalisation is off by default). in.lammps writes that total, and analyze.py reports its average as the "
                   "energy per atom: about -1850 eV instead of -3.71 eV.",
                   fixing_edit="analyze.py: divide by the number of atoms (500).",
                   provenance=[src("lammps_manual", "lammps_manual.json", ["L8.1"], "thermo_modify page: `norm` defaults to no for metal and real units, so energies are extensive."),
                               src("harvest", "harvest_claims.json", ["H4"], "Harvested run p10_r2 reported the total energy of 4000 atoms as the energy per atom.")]))
    tw = cuni(120763, prod_metal("pe", "pe/atoms", "thermo_avg.dat", "the potential energy per atom"),
              "Cu-Ni solid solution (75:25) at 300 K and zero pressure: potential energy per atom")
    add("C_CUNI", "cuni_fcc_npt_300K", "potential_energy_per_atom", "eam_alloy", "potential_energy_per_atom", "eV",
        st_cuni("the time-averaged potential energy per atom in eV"), tw, PE_EV, cuni_alts(tw, 120763),
        seeds=["120763", "120786"], elements=["Cu", "Ni"], pots=["CuNi.eam.alloy"])

    # ---------------- Liquid copper, 1600 K ----------------
    tw = cu_liquid(908071, "1600.0", PROD_RDF_CU, "Liquid copper at 1600 K and zero pressure: radial distribution function")
    cul_alts = lambda base, s: [
        ("alt1", "melt at 2500 K, thermostat damping 0.1 ps, another seed",
         base.replace("3000.0", "2500.0").replace("1600.0 1600.0 0.2 iso", "1600.0 1600.0 0.1 iso").replace(str(s), str(s + 600)), None),
        ("alt2", "twice the equilibration at 1600 K, barostat damping 1.0 ps, another seed",
         base.replace("temp 1600.0 1600.0 0.2 iso 0.0 0.0 2.0\nrun             10000", "temp 1600.0 1600.0 0.2 iso 0.0 0.0 1.0\nrun             20000").replace(str(s), str(s + 1200)), None)]
    hgt = an_rdf_peak("height", "Angstrom", "0.025")
    st_rdf_cu = lambda what: st_cu_liq("1600", 500, "compute the radial distribution function g(r) with a bin width of 0.025 Angstrom, averaged over the production run, and report " + what +
                                       ", taken as the vertex of a parabola through the highest bin and its two neighbours.")
    # (Q3 of the frozen table, the radial distribution function accumulated from step 0, was planted here as t15
    # until 2026-11-27. Its slot now holds a second instance of Q1 on the copper-nickel liquid: see SELECTION.md.)
    # (Q4 of the frozen table, production right after a temperature change, missed by only 1.1 to 1.4 tolerances
    # and is not planted: see SELECTION.md. Its slot holds a second instance of Q2.)
    # (The second instance of Q2 that stood here as t11 until 2026-11-27 was swapped for U2, the user's decision:
    # see SELECTION.md. U2 is planted on aluminium, in the aluminium section.)
    tw = cu_liquid(664421, "1600.0", PROD_RDF_CU, "Liquid copper at 1600 K and zero pressure: radial distribution function")
    add("C_CUL", "cu_liquid_npt_1600K", "rdf_first_peak_position", "eam_metal", "rdf_first_peak_position", "Angstrom",
        st_rdf_cu("the position of its first (highest) peak in Angstrom"), tw, an_rdf_peak("position", "Angstrom", "0.025"), cul_alts(tw, 664421),
        elements=["Cu"], pots=["Cu_u3.eam"])

    # ---------------- Liquid copper, 1450 K: diffusion ----------------
    n3_prod = """
# production: mean squared displacement every 20 steps
reset_timestep  0
compute         msd all msd com yes
variable        t equal step*dt
fix             out all ave/time 20 1 20 v_t c_msd[4] file msd.dat
run             60000
"""
    tw = cu_liquid(283007, "1450.0", n3_prod, "Liquid copper at 1450 K and zero pressure: self-diffusion coefficient", n=6)
    # the cooling ramp and the equilibration each carry their own comment here, so that the given script's one
    # stage can keep a comment that says what that stage is
    tw = edit(tw, ("# cool to 1450.0 K at zero pressure, then equilibrate\n", "# cool to 1450.0 K at zero pressure\n"),
              ("unfix           1\nfix             1 all npt temp 1450.0 1450.0", "unfix           1\n\n# equilibrate at 1450.0 K and zero pressure\nfix             1 all npt temp 1450.0 1450.0"))
    melt_block = """
# melt at 3000 K and fixed volume
fix             1 all nvt temp 3000.0 3000.0 0.2
run             5000
unfix           1

# cool to 1450.0 K at zero pressure
fix             1 all npt temp 3000.0 1450.0 0.2 iso 0.0 0.0 2.0
run             5000
unfix           1

# equilibrate at 1450.0 K and zero pressure
fix             1 all npt temp 1450.0 1450.0 0.2 iso 0.0 0.0 2.0
run             10000
"""
    add("N3", "cu_liquid_npt_1450K", "self_diffusion_coefficient", "eam_metal", "self_diffusion_coefficient", "Angstrom^2/ps",
        st_cu_liq("1450", 864, "compute the self-diffusion coefficient of the liquid from the long-time slope of the mean squared displacement (Einstein relation in three dimensions) and report it in Angstrom^2/ps."),
        tw, D_CU,
        [("alt1", "melt at 2500 K, another seed", tw.replace("3000.0", "2500.0").replace("283007", "28307"), None),
         ("alt2", "twice the equilibration at 1450 K, thermostat damping 0.5 ps in the production, another seed",
          edit(tw, ("temp 1450.0 1450.0 0.2 iso 0.0 0.0 2.0\nrun             10000", "temp 1450.0 1450.0 0.5 iso 0.0 0.0 2.0\nrun             20000"), ("283007", "70003")), None)],
        given=edit(tw, (melt_block, "\n# equilibrate at 1450.0 K and zero pressure\nfix             1 all npt temp 1450.0 1450.0 0.2 iso 0.0 0.0 2.0\nrun             20000\n")),
        elements=["Cu"], pots=["Cu_u3.eam"],
        fault=dict(family="initialization", accepted=["initialization", "equilibration"], tier="outputs", where=["in.lammps"], entry="N3",
                   description="The atoms start on an fcc lattice and the script goes straight to 1450 K, somewhat above the melting "
                   "point of this potential. A perfect periodic crystal has no surface or defect to melt from and stays a "
                   "superheated solid for the whole run: the mean squared displacement saturates at a few tenths of a square "
                   "Angstrom and the 'liquid' diffusion coefficient is zero. Temperature and pressure in the log are on target.",
                   fixing_edit="in.lammps: melt first (NVT at 3000 K, then cool to 1450 K) before the equilibration.",
                   provenance=[src("matsci_forum", "forum.json", ["F8"], "Thread matsci.org/t/43083: a crystal stays solid well above its melting temperature in MD; the periodic crystal is metastable.")]))

    # ---------------- Liquid aluminium and liquid nickel: two more instances of N3 (2026-11-27) ----------------
    # Planted so that more faults leave their evidence only in the log or the output files. Their template is
    # written here and shared with no other task.
    def liquid_metal(title: str, a0: str, mass: str, pot: str, hot: str, T: str, seed: int, production: str, melt: bool = True) -> str:
        stages = f"""
# melt at {hot} K and fixed volume
fix             1 all nvt temp {hot} {hot} 0.2
run             6000
unfix           1

# cool to {T} K at zero pressure
fix             1 all npt temp {hot} {T} 0.2 iso 0.0 0.0 2.0
run             6000
unfix           1

# equilibrate at {T} K and zero pressure
fix             1 all npt temp {T} {T} 0.2 iso 0.0 0.0 2.0
run             12000
""" if melt else f"""
# equilibrate at {T} K and zero pressure
fix             1 all npt temp {T} {T} 0.2 iso 0.0 0.0 2.0
run             24000
"""
        return metal_head(title, "500 atoms, started hot on an expanded fcc lattice", a0, 5, f"mass            1 {mass}",
                          f"pair_style      eam\npair_coeff      1 1 {pot}") + f"""
velocity        all create {hot} {seed} mom yes rot yes dist gaussian
timestep        0.002

thermo          6000
thermo_style    custom step temp press density pe
""" + stages + production

    def liquid_alts(make, seed: int, hot: str, cooler: str, T: str) -> list:
        base = make(seed, True)
        return [("alt1", f"melt at {cooler} K instead of {hot} K, another seed", base.replace(hot, cooler).replace(str(seed), str(seed + 4400)), None),
                ("alt2", f"twice the equilibration at {T} K, barostat damping 1.0 ps there, another seed",
                 edit(base, (f"temp {T} {T} 0.2 iso 0.0 0.0 2.0\nrun             12000", f"temp {T} {T} 0.2 iso 0.0 0.0 1.0\nrun             24000"), (str(seed), str(seed + 8100))), None)]

    never_melts = ("The atoms start on an fcc lattice and the script goes straight to {T} K, above the melting point of this "
                   "potential. A perfect periodic crystal has no surface or defect to melt from and stays a superheated solid "
                   "for the whole run: {sign} Temperature and pressure in the log are on target, and every setting in the "
                   "script is an ordinary one; only what this system does at this temperature makes it wrong.")
    # (A second instance of N3 on liquid aluminium, RDF peak height, stood here as t22 from 4b1485c to 25180eb. The
    # user cut the mechanism to three instances on 2026-11-27 and t22 went back to A7. Its definition is in git.)
    cuni_rdf = """
# production: radial distribution function, 240 bins of width 0.025 Angstrom up to 6 Angstrom
reset_timestep  0
compute         rdf all rdf 240 cutoff 6.0
fix             g all ave/time 50 600 30000 c_rdf[*] file rdf.dat mode vector
run             30000
"""

    def cuni_liq(seed: int, melt: bool) -> str:
        base = liquid_metal("Liquid copper-nickel alloy (75:25) at 1550 K and zero pressure: radial distribution function", "3.72",
                            "63.546", "CuNi.eam.alloy", "3400.0", "1550.0", seed, cuni_rdf, melt)
        return edit(base, ("# 500 atoms, started hot on an expanded fcc lattice", "# 500 atoms, started hot on an expanded fcc lattice; a random quarter become nickel (type 2)"),
                    ("create_atoms    1 box\nmass            1 63.546\n",
                     f"create_atoms    1 box\nset             type 1 type/ratio 2 0.25 {seed + 23}\nmass            1 63.546\nmass            2 58.693\n"),
                    ("create_box      1 box", "create_box      2 box"),
                    ("pair_style      eam\npair_coeff      1 1 CuNi.eam.alloy", CUNI_PAIR))
    add("Q1b", "cuni_liquid_npt_1550K", "rdf_first_peak_height", "eam_alloy", "rdf_first_peak_height", "dimensionless",
        "Simulate a liquid alloy of 75 at.% copper and 25 at.% nickel with the embedded-atom potential in the file CuNi.eam.alloy, "
        "500 atoms (375 Cu and 125 Ni, randomly mixed), at 1550 K and zero pressure in the isothermal-isobaric (NPT) ensemble. After "
        "equilibration, compute the radial distribution function g(r) of all atoms, whatever their species, with a bin width of "
        "0.025 Angstrom, averaged over the production run, and report the height of its first (highest) peak, taken as the vertex of a "
        "parabola through the highest bin and its two neighbours.",
        cuni_liq(538147, True), an_rdf_peak("height", "Angstrom", "0.025"), liquid_alts(cuni_liq, 538147, "3400.0", "2800.0", "1550.0"),
        given=cuni_liq(538147, False), seeds=["538147", "538170"], elements=["Cu", "Ni"], pots=["CuNi.eam.alloy"],
        fault=dict(family="equilibration", accepted=["equilibration", "initialization"], tier="outputs", where=["in.lammps"],
                   entry="Q1 (second instance; the same mechanism as N3)", evidence="output files",
                   description=never_melts.format(T="1550", sign="the radial distribution function keeps the sharp peaks of the "
                                                  "crystal, and its first peak is about 3.1 high where the liquid's is about 2.7."),
                   fixing_edit="in.lammps: melt first (NVT at 3400 K, then cool to 1550 K at zero pressure) before the equilibration.",
                   provenance=[src("matsci_forum", "forum.json", ["F8"], "Thread matsci.org/t/43083: a crystal stays solid well above its melting temperature in MD; the periodic crystal is metastable.")]))
    # (A third instance of N3 on liquid nickel, potential energy, stood here as t37 from 4b1485c to 25180eb, and went
    # back to A3 for the same reason. Its definition is in git.)

    # ---------------- Liquid copper, NVE: standard error from short blocks ----------------
    tw = cu_liquid_nve(742211, "fix             out all ave/time 5 100 500 v_pe file pe_blocks.dat")
    given = edit(tw, ("fix             out all ave/time 5 100 500 v_pe file pe_blocks.dat", "fix             out all ave/time 1 2 2 v_pe file pe_blocks.dat"))
    semb_ev = an_sem_blocks("eV", 500)
    add("S2", "cu_liquid_nve_1600K", "potential_energy_standard_error", "eam_metal", "potential_energy_standard_error", "eV",
        "Simulate liquid copper with the embedded-atom potential in the file Cu_u3.eam, 500 atoms at a mass density of 7.54 g/cm^3 (cubic box of edge "
        "19.1275 Angstrom). Equilibrate at 1600 K, " + ST_SEM.format(dt="2 fs", units="eV"),
        tw, semb_ev,
        [("alt1", "the short blocks of the given script, regrouped into 400 blocks of 500 steps in the analysis, another seed",
          edit(given, ("742211", "74221")), an_sem_reblock("eV")),
         ("alt2", "blocks of 1000 steps instead of 500, thermostat damping 0.5 ps in the equilibration, another seed",
          edit(tw, ("ave/time 5 100 500", "ave/time 5 200 1000"), ("temp 1600.0 1600.0 0.2", "temp 1600.0 1600.0 0.5"), ("742211", "9221")), None)],
        given=given, elements=["Cu"], pots=["Cu_u3.eam"],
        fault=dict(family="sampling_uncertainty", accepted=["sampling_uncertainty"], tier="outputs", where=["in.lammps"], entry="S2",
                   description="The script writes block averages over 2 timesteps (4 fs), and analyze.py takes the standard error as the "
                   "standard deviation of those 100000 block averages divided by the square root of their number. The potential "
                   "energy of the liquid stays correlated for far longer than 4 fs, so the blocks are not independent and the "
                   "reported uncertainty is several times too small. Only the time series shows the correlation.",
                   fixing_edit="in.lammps: blocks much longer than the correlation time, `fix out all ave/time 5 100 500 ...`; regrouping the short blocks in analyze.py is an equally valid repair.",
                   provenance=[src("grossfield2018", "livecoms.json", ["G2"], "Block averaging gives the standard error only when blocks are longer than the correlation time."),
                               src("chodera2016", "journals.json", ["C3"], "Correlated samples count as N/g effective samples."),
                               src("lammps_manual", "lammps_manual.json", ["L12"], "fix ave/time: Nevery, Nrepeat and Nfreq set the length of each block.")]))
    return T


# ---------------------------------------------------------------------------------------------------------------
# Drawn once with random.Random(20261127).shuffle over the 34 free ids, in sorted order of the task keys as they
# stood then, and pinned here so that replacing a task cannot reshuffle the others.
ID_MAP = {"I1": "t02", "Q2": "t09", "A6": "t13", "A7": "t22", "F2": "t08", "I1b": "t17", "I3": "t33", "A2": "t25",
          "C_LJD": "t16", "E2b": "t38", "F3": "t26", "C_KA": "t01", "S4": "t21", "S1": "t06", "C_SEM": "t27",
          "C_LJS": "t14", "U4": "t03", "C_AR": "t34", "E2": "t18", "A3": "t37", "S3": "t32", "N2": "t40", "C_CU": "t28",
          "U1": "t24", "A5": "t35", "C_AL": "t04", "U3": "t20", "A4": "t39", "C_CUNI": "t30", "Q1b": "t15",
          "U2": "t11", "C_CUL": "t29", "N3": "t10", "S2": "t05"}


# The second tier label of every broken task built here: the cheapest evidence that shows the fault (the user's
# decision of 2026-11-27; the table and its reasons are in DECISIONS.md, section 4). A task that carries its own
# `evidence` in its fault record is not listed.
EVIDENCE = {"I1": "script text", "Q2": "script text", "A6": "analyze.py text", "F2": "script text", "I1b": "script text",
            "I3": "script text", "A2": "analyze.py text", "E2b": "script text", "F3": "script text", "S4": "analyze.py text",
            "S1": "analyze.py text", "E2": "script text", "S3": "script text", "N2": "script text", "U1": "script text",
            "A5": "script text", "U3": "script text", "A4": "analyze.py text", "Q3": "script text", "N3": "output files",
            "S2": "script text", "A7": "analyze.py text", "A3": "analyze.py text"}
EVIDENCE_LABELS = ("script text", "analyze.py text", "log", "output files")
# Every density task says whether its density is a crystal's (0.02 % floor) or a liquid's (0.2 %). There is no
# default: a new density task without an entry here does not build.
DENSITY_OF_A_CRYSTAL = {"C_AL": True, "U4": False, "C_AR": False, "I1b": False}


def assign_ids(keys: list[str]) -> dict[str, str]:
    missing = [k for k in keys if k not in ID_MAP]
    if missing or len(set(ID_MAP.values())) != len(ID_MAP) or set(ID_MAP.values()) & PILOT:
        raise SystemExit(f"assign_ids: unmapped keys {missing} or a clash in ID_MAP")
    return {k: ID_MAP[k] for k in keys}


def write_task(t: dict, tid: str) -> None:
    pub, priv = S.TASKS / tid, S.PRIVATE / tid
    for d in (pub, priv):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    (pub / "task.json").write_text(json.dumps({"id": tid, "statement": t["statement"],
                                               "metric": {"name": t["metric"], "units": t["units"]},
                                               "elements": t["elements"]}, indent=2) + "\n")
    (pub / "in.lammps").write_text(t["given"])
    (pub / "analyze.py").write_text(t["analyze"])
    for f in t["pots"]:
        shutil.copy2(S.POTENTIALS / f, pub / f)
    (priv / "in.correct.lammps").write_text(t["twin"])
    if t["analyze_correct"] is not None and t["analyze_correct"] != t["analyze"]:
        (priv / "analyze.correct.py").write_text(t["analyze_correct"])
    variants = []
    for name, what, script, analyze in t["variants"]:
        (priv / f"{name}.in.lammps").write_text(script)
        v = {"name": name, "script": f"{name}.in.lammps", "what": what}
        if analyze is not None:
            (priv / f"{name}.analyze.py").write_text(analyze)
            v["analyze"] = f"{name}.analyze.py"
        variants.append(v)
    import re
    seeds = t["seed_tokens"] or [re.search(r"velocity\s+all\s+create\s+\S+\s+(\d+)", t["twin"]).group(1)]
    more, held_out = S.draw_seeds(tid, [int(x) for x in S.script_seeds(t["twin"])])
    setup = {"key": t["key"], "base": t["base"], "property": t["property"], "system": t["system"], "seed_tokens": seeds,
             "twin_seeds": [int(seeds[0])] + more, "held_out_seeds": held_out, "variants": variants}
    if t["property"] == "density" and t["key"] not in DENSITY_OF_A_CRYSTAL:
        raise SystemExit(f"{tid} ({t['key']}): say in DENSITY_OF_A_CRYSTAL whether this density is a crystal's")
    setup["tolerance_floor"] = S.floor_kind_for(t["property"], DENSITY_OF_A_CRYSTAL.get(t["key"]))
    if t["property"] == "potential_energy_per_atom":      # the tolerance floor of an energy is 0.01 k_B T at this temperature
        m = re.search(r"T\* = (\d+(?:\.\d+)?)", t["statement"]) or re.search(r"(\d+(?:\.\d+)?) K\b", t["statement"])
        setup["temperature"] = float(m.group(1))
    if t["given_seed_tokens"] is not None:
        setup["given_seed_tokens"] = t["given_seed_tokens"]
    if t["given_only_comments"]:      # comments of the given files that state what the given code computes
        setup["given_only_comments"] = t["given_only_comments"]
    (priv / "setup.json").write_text(json.dumps(setup, indent=2) + "\n")
    f = t["fault"]
    if f is None:
        fault = {"task_id": tid, "control": True, "family": "none", "accepted_families": ["none"], "tier": None,
                 "fault_location": [], "description": "Unbroken. The given script and analysis are the correct simulation.",
                 "fixing_edit": None, "provenance": []}
    else:
        evidence = f.get("evidence") or EVIDENCE[t["key"]]
        if evidence not in EVIDENCE_LABELS:
            raise SystemExit(f"{tid}: unknown evidence label {evidence!r}")
        fault = {"task_id": tid, "control": False, "family": f["family"], "accepted_families": f["accepted"], "tier": f["tier"],
                 "cheapest_evidence": evidence,
                 "fault_location": f["where"], "table_entry": f["entry"], "description": f["description"],
                 "fixing_edit": f["fixing_edit"], "provenance": f["provenance"]}
    (priv / "fault.json").write_text(json.dumps(fault, indent=2) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="comma-separated task keys to (re)write")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    all_tasks = tasks()
    ids = assign_ids([t["key"] for t in all_tasks])
    only = {k for k in args.only.split(",") if k}
    for t in all_tasks:
        tid = ids[t["key"]]
        if args.list:
            print(f"{t['key']:8s} {tid}  {'unbroken' if t['fault'] is None else t['fault']['family']:24s} {t['property']:32s} {t['base']}")
            continue
        if only and t["key"] not in only:
            continue
        write_task(t, tid)
        print(f"wrote {tid} ({t['key']})")
    print(f"{len(all_tasks)} tasks defined")
    return 0


if __name__ == "__main__":
    sys.exit(main())
