#!/usr/bin/env python3
"""Tasks added after the first forty (t41 onward): faults that are found in the log or the output files of a run.

    ~/miniconda3/envs/mddr/bin/python suite/private/tools/build_stage3.py --list
    ~/miniconda3/envs/mddr/bin/python suite/private/tools/build_stage3.py --draft KEY DIR     # the three public files only
    ~/miniconda3/envs/mddr/bin/python suite/private/tools/build_stage3.py --trial KEY [--twin 6] [--given 3]
    ~/miniconda3/envs/mddr/bin/python suite/private/tools/build_stage3.py --write KEY=t41 [KEY=t42 ...]

The task definitions have the same form as in build_stage2.py and are written by its `write_task`. A candidate is a
definition that has not been given an id; `--trial` runs its correct version on a few seeds and its given version on
fewer, in suite/_work, and appends the values to suite/private/stage3_trials.json. Ids are given in the order in which
candidates pass (ID_MAP below). This file names faults and is private.
"""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parents[1]
sys.path.insert(0, str(SUITE))
sys.path.insert(0, str(HERE))
import suitelib as S  # noqa: E402
import build_stage2 as B  # noqa: E402

TRIALS = S.PRIVATE / "stage3_trials.json"

# key -> id, in the order in which the candidates passed. X1 and X7 became tasks. X2, X3, X5, X6 and X8 were read off
# the text by the blind readers; X3 and X4 missed the margin rule. Their definitions stay here as the record of what was
# tried (suite/private/provenance/SELECTION.md, "The round of 2026-11-27 for faults that need a run"); the check
# files they cite for X5 and X6 were never written.
ID_MAP: dict[str, str] = {"X1": "t41", "X7": "t42"}

# the cheapest evidence of each fault, and whether a density is a crystal's (build_stage2 asks for both)
EVIDENCE = {"X1": "log", "X2": "log", "X3": "log", "X4": "log", "X5": "log", "X6": "output files", "X7": "log", "X8": "log"}
DENSITY_OF_A_CRYSTAL = {"X2": False, "X7": True}

# quantities of the statement that the planted fault itself changes (tools/make_statement_fixes.py compares these
# with the correct twin, not with the given script)
COMPARE_WITH_TWIN = {"X1": ["atoms", "mass"], "X2": ["temperature"], "X4": ["mass"], "X7": ["mass"], "X8": ["volume"]}


def tasks() -> list[dict]:
    T: list[dict] = []

    def add(key, base, prop, system, metric, units, statement, twin, analyze, variants, fault=None, given=None,
            analyze_correct=None, seeds=None, given_seeds=None, elements=(), pots=(), given_only_comments=()):
        T.append(dict(key=key, base=base, property=prop, system=system, metric=metric, units=units, statement=statement,
                      twin=twin, given=given if given is not None else twin, analyze=analyze,
                      analyze_correct=analyze_correct, variants=variants, fault=fault, seed_tokens=seeds,
                      given_seed_tokens=given_seeds, elements=list(elements), pots=list(pots),
                      given_only_comments=list(given_only_comments)))

    PE_LJ = B.an_mean("Mean potential energy per atom over the production run.", "thermo_avg.dat",
                      "timestep, potential energy per atom (epsilon), temperature", "potential_energy_per_atom", "epsilon")
    RHO_G = B.an_mean("Mean mass density over the production run.", "density.dat", "timestep, density (g/cm^3)",
                      "density", "g/cm^3")

    # ---------------- X1: random insertion that falls short ----------------
    # Dense Lennard-Jones fluid, 1000 atoms placed at random with a minimum distance. With a minimum distance of
    # 0.9 sigma the box does not take 1000 atoms in the default 10 attempts each: LAMMPS inserts about 975, warns
    # once, and goes on. The density is then about 2.5 % low.
    def lj_random(seed: int, overlap: str, extra: str = "", td: str = "0.4", minimize: str = "minimize        1.0e-4 1.0e-6 1000 10000",
                  create: str | None = None) -> str:
        create = create or f"create_atoms    1 random 1000 {seed + 23} box overlap {overlap}{extra}"
        return f"""# Dense Lennard-Jones fluid, canonical ensemble: potential energy per atom

units           lj
atom_style      atomic
boundary        p p p

# 1000 atoms at random positions in a cubic box of edge 10.5567 sigma (reduced density 0.85)
region          box block 0 10.5567 0 10.5567 0 10.5567 units box
create_box      1 box
{create}
mass            1 1.0

pair_style      lj/cut 2.5
pair_coeff      1 1 1.0 1.0

neighbor        0.3 bin
neigh_modify    every 1 delay 0 check yes

# relax the closest contacts before the dynamics
{minimize}

velocity        all create 1.50 {seed} mom yes rot yes dist gaussian
timestep        0.004
fix             1 all nvt temp 1.50 1.50 {td}
thermo          5000

# equilibration
run             10000
""" + B.prod_pe(40000)

    tw = lj_random(632418, "0.8")
    lattice_start = B.edit(lj_random(632418, "0.8"),
                           ("# 1000 atoms at random positions in a cubic box of edge 10.5567 sigma (reduced density 0.85)\n"
                            "region          box block 0 10.5567 0 10.5567 0 10.5567 units box\ncreate_box      1 box\n"
                            "create_atoms    1 random 1000 632441 box overlap 0.8\n",
                            "# 1000 atoms on a simple cubic lattice in a cubic box of edge 10.5567 sigma (reduced density 0.85)\n"
                            "lattice         sc 0.85\nregion          box block 0 10 0 10 0 10\ncreate_box      1 box\n"
                            "create_atoms    1 box\n"
                            "change_box      all x final 0 10.5567 y final 0 10.5567 z final 0 10.5567 remap units box\n"),
                           ("# relax the closest contacts before the dynamics\nminimize        1.0e-4 1.0e-6 1000 10000\n\n", ""),
                           ("velocity        all create 1.50 632418", "velocity        all create 3.00 632418"))
    add("X1", "lj_fluid_nvt_rho0.85_T1.50_random", "potential_energy_per_atom", "lj_fluid", "potential_energy_per_atom", "epsilon",
        "Simulate a Lennard-Jones fluid in reduced units: 1000 atoms in a cubic periodic box of edge 10.5567 sigma (reduced "
        "density 0.85), pair cutoff 2.5 sigma (plain truncation, no shift, no tail correction), at reduced temperature "
        "T* = 1.50 in the canonical (NVT) ensemble. After equilibration, " + B.ST_PE_LJ,
        tw, PE_LJ,
        [("alt1", "a minimum distance of 0.7 sigma and more attempts per atom, thermostat damping 1.0",
          lj_random(632418, "0.7", " maxtry 5000", td="1.0"), None),
         ("alt2", "1000 atoms on a simple cubic lattice of the same density, melted by a start at twice the temperature",
          lattice_start, None)],
        given=lj_random(632418, "0.9"), seeds=["632418", "632441"],
        fault=dict(family="initialization", accepted=["initialization"], tier="warning", where=["in.lammps"], entry="X1",
                   description="create_atoms places atoms at random with a minimum distance of 0.9 sigma. At a reduced density of "
                   "0.85 the box does not take 1000 such atoms in the default 10 attempts per atom: LAMMPS inserts about 975, "
                   "prints one warning (\"Only inserted ... particles out of 1000\") and goes on. The fluid is about 2.5 % less "
                   "dense than stated, and its potential energy per atom is about 0.08 epsilon too high. The number inserted changes "
                   "with the seed (972 to 986 in the runs made), and the error with it.",
                   fixing_edit="in.lammps: a minimum distance at which all 1000 atoms are inserted (0.8 sigma or less), or a "
                   "lattice start; check \"Created 1000 atoms\" in the log.",
                   provenance=[B.src("lammps_manual", "lammps_manual.json", ["L22"],
                                     "create_atoms page: with overlap, an insertion is attempted maxtry times and the command "
                                     "can end with fewer atoms than asked for.")]))

    # ---------------- X2: the second definition of an index variable is ignored ----------------
    def ag(seed: int, style: str, T1: str = "2200.0", T2: str = "1400.0", td: str = "0.2", second: str | None = None) -> str:
        second = second if second is not None else f"variable        T {style} {T2}"
        return B.metal_head("Liquid silver at 1400 K and zero pressure: mass density", "500 atoms on an fcc lattice", "4.09", 5,
                            "mass            1 107.868", "pair_style      eam\npair_coeff      1 1 Ag_u3.eam") + f"""
timestep        0.002
thermo          5000
thermo_style    custom step temp press density

# melt at 2200 K and zero pressure
variable        T {style} {T1}
velocity        all create 4400.0 {seed} mom yes rot yes dist gaussian
fix             1 all npt temp ${{T}} ${{T}} {td} iso 0.0 0.0 2.0
run             10000
unfix           1

# cool to 1400 K, then equilibrate
{second}
fix             1 all npt temp 2200.0 ${{T}} {td} iso 0.0 0.0 2.0
run             5000
unfix           1
fix             1 all npt temp ${{T}} ${{T}} {td} iso 0.0 0.0 2.0
run             10000
""" + B.prod_metal("rho", "density", "density.dat", "the mass density")

    tw = ag(381562, "equal")
    literal = B.edit(ag(381562, "equal", td="0.1"),
                     ("variable        T equal 2200.0\n", ""), ("variable        T equal 1400.0\n", ""),
                     ("fix             1 all npt temp ${T} ${T} 0.1 iso 0.0 0.0 2.0\nrun             10000\nunfix",
                      "fix             1 all npt temp 2200.0 2200.0 0.1 iso 0.0 0.0 2.0\nrun             10000\nunfix"),
                     ("fix             1 all npt temp 2200.0 ${T} 0.1", "fix             1 all npt temp 2200.0 1400.0 0.1"),
                     ("fix             1 all npt temp ${T} ${T} 0.1 iso 0.0 0.0 2.0\nrun             10000\n\n",
                      "fix             1 all npt temp 1400.0 1400.0 0.1 iso 0.0 0.0 2.0\nrun             10000\n\n"))
    add("X2", "ag_liquid_npt_1400K", "density", "eam_metal", "density", "g/cm^3",
        B.st_metal("liquid silver", "Ag_u3.eam", "500 atoms", "at 1400 K and zero pressure in the isothermal-isobaric (NPT) ensemble",
                   "the time-averaged mass density in g/cm^3"),
        tw, RHO_G,
        [("alt1", "the temperatures written as numbers, thermostat damping 0.1 ps", literal, None),
         ("alt2", "the variable deleted before it is defined again, melt at 2400 K",
          B.edit(ag(381562, "index", T1="2400.0", second="variable        T delete\nvariable        T index 1400.0"),
                 ("# melt at 2200 K", "# melt at 2400 K"), ("create 4400.0", "create 4800.0"),
                 ("temp 2200.0 ${T}", "temp 2400.0 ${T}")), None)],
        given=ag(381562, "index"), elements=["Ag"], pots=["Ag_u3.eam"],
        fault=dict(family="ensemble_thermostat", accepted=["ensemble_thermostat", "initialization", "units_parameters"], tier="log",
                   where=["in.lammps"], entry="X2",
                   description="The script sets the temperature through a variable T of style index, 2200 K for the melt and then "
                   "1400 K. LAMMPS ignores a second `variable ... index` command for a name that exists, without a message, so "
                   "T stays 2200: the liquid is never cooled and the production runs at 2200 K. The log shows the commands with "
                   "2200 substituted and a temperature of 2200 K; the density is about 8 % low.",
                   fixing_edit="in.lammps: define T with style equal (which may be redefined), or delete it before the second "
                   "definition, or write the temperatures as numbers.",
                   provenance=[B.src("lammps_manual", "lammps_manual.json", ["L23"],
                                     "variable page: a variable command for an index-style name that already exists is "
                                     "ignored.")]))

    # ---------------- X3: a group defined before the types are assigned ----------------
    def mix(seed: int, group_first: bool, td: str = "0.4", ratio: str | None = None) -> str:
        group = "group           large type 1\n"
        ratio = ratio or f"set             type 1 type/ratio 2 0.5 {seed + 23}"
        return f"""# Binary Lennard-Jones mixture of large and small atoms: self-diffusion of the large atoms

units           lj
atom_style      atomic
boundary        p p p

# 1000 atoms on an fcc lattice at number density 1.20; a random half of them become small atoms (type 2)
lattice         fcc 1.20
region          box block 0 5 0 5 0 10
create_box      2 box
create_atoms    1 box
{group if group_first else ""}{ratio}
{"" if group_first else group}mass            * 1.0

pair_style      lj/cut 2.5
pair_coeff      1 1 1.0 1.0 2.5
pair_coeff      1 2 1.0 0.8 2.0
pair_coeff      2 2 1.0 0.6 1.5

neighbor        0.3 bin
neigh_modify    every 1 delay 0 check yes

velocity        all create 3.00 {seed} mom yes rot yes dist gaussian
timestep        0.004
fix             1 all nvt temp 1.50 1.50 {td}
thermo          10000

# equilibration (melts the starting lattice)
run             20000

# production: mean squared displacement of the large atoms every 100 steps
reset_timestep  0
compute         msd large msd com yes
variable        t equal step*dt
fix             out all ave/time 100 1 100 v_t c_msd[4] file msd.dat
run             100000
"""

    tw = mix(274913, False)
    add("X3", "lj_size_mixture_nvt_rho1.20_T1.50", "self_diffusion_coefficient", "lj_fluid", "self_diffusion_coefficient", "sigma^2/tau",
        "Simulate a binary Lennard-Jones mixture in reduced units: 1000 atoms, 500 large (type A) and 500 small (type B), "
        "randomly mixed, equal masses, all epsilon = 1.0, sigma_AA = 1.0, sigma_AB = 0.8, sigma_BB = 0.6, each pair "
        "interaction cut off at 2.5 times its own sigma (plain truncation, no tail correction), at total number density "
        "1.20 and reduced temperature T* = 1.50 in the canonical (NVT) ensemble. After equilibration, run a production of "
        "100000 timesteps of 0.004 tau, compute the self-diffusion coefficient of the large (type A) atoms from a straight "
        "line fitted to the last 80 % of their mean squared displacement against time (Einstein relation in three "
        "dimensions, displacements taken relative to the centre of mass of the large atoms) and report it in units of "
        "sigma^2/tau.",
        tw, B.an_msd(100, "tau", "sigma", "sigma^2/tau"),
        [("alt1", "thermostat damping 1.0, other seeds", B.edit(mix(274913, False, td="1.0"), ("274913", "518202"), ("274936", "518225")), None),
         ("alt2", "the small atoms chosen by type/subset, the group defined just before the compute",
          B.edit(mix(274913, False, ratio="set             type 1 type/subset 2 500 274936"),
                 ("group           large type 1\nmass", "mass"),
                 ("compute         msd large msd com yes", "group           large type 1\ncompute         msd large msd com yes")), None)],
        given=mix(274913, True), seeds=["274913", "274936"],
        fault=dict(family="initialization", accepted=["initialization", "analysis_extraction"], tier="log", where=["in.lammps"],
                   entry="X3",
                   description="The group of large atoms is defined (`group large type 1`) before `set` turns half of the atoms "
                   "into type 2. A group is fixed when it is defined, so it holds all 1000 atoms, and the mean squared "
                   "displacement is that of large and small atoms together. The log says \"1000 atoms in group large\". The small "
                   "atoms diffuse faster, so the reported coefficient is too large.",
                   fixing_edit="in.lammps: define the group after the `set` command.",
                   provenance=[B.src("lammps_manual", "lammps_manual.json", ["L24"],
                                     "group page: atoms are assigned to a group when the command is given; a later change of "
                                     "type does not change the group.")]))

    # ---------------- X4: a composition set by `type/fraction` is not exact ----------------
    PE_EV = B.an_mean("Mean potential energy per atom over the production run.", "thermo_avg.dat",
                      "timestep, potential energy per atom (eV)", "potential_energy_per_atom", "eV")

    def cuzr(seed: int, how: str, td: str = "0.2", melt: str = "2500.0", vel: str = "5000.0") -> str:
        return B.metal_head("Liquid copper-zirconium alloy (50:50) at 1500 K and zero pressure: potential energy per atom",
                            "500 atoms on an expanded fcc lattice; a random half of them become zirconium (type 2)", "4.40", 5,
                            "mass            1 63.546\nmass            2 91.224",
                            "pair_style      eam/fs\npair_coeff      * * CuZr_mm.eam.fs Cu Zr", types=2,
                            after_create=f"set             type 1 {how} {seed + 23}\n") + f"""
velocity        all create {vel} {seed} mom yes rot yes dist gaussian
timestep        0.002

thermo          5000
thermo_style    custom step temp press density pe

# melt at {melt[:-2]} K and zero pressure
fix             1 all npt temp {melt} {melt} {td} iso 0.0 0.0 2.0
run             5000
unfix           1

# cool to 1500 K, then equilibrate
fix             1 all npt temp {melt} 1500.0 {td} iso 0.0 0.0 2.0
run             5000
unfix           1
fix             1 all npt temp 1500.0 1500.0 {td} iso 0.0 0.0 2.0
run             10000

# production: block averages of the potential energy per atom
reset_timestep  0
variable        pe equal pe/atoms
fix             avg all ave/time 5 200 1000 v_pe file thermo_avg.dat
run             30000
"""

    tw = cuzr(586127, "type/ratio 2 0.5")
    add("X4", "cuzr_liquid_npt_1500K", "potential_energy_per_atom", "eam_alloy", "potential_energy_per_atom", "eV",
        "Simulate a liquid alloy of 50 at.% copper and 50 at.% zirconium with the embedded-atom (Finnis-Sinclair) potential in "
        "the file CuZr_mm.eam.fs, 500 atoms (250 Cu and 250 Zr, randomly mixed), at 1500 K and zero pressure in the "
        "isothermal-isobaric (NPT) ensemble. After equilibration, report the time-averaged potential energy per atom in eV over "
        "the production run.",
        tw, PE_EV,
        [("alt1", "the zirconium atoms chosen by type/subset, thermostat damping 0.1 ps", cuzr(586127, "type/subset 2 250", td="0.1"), None),
         ("alt2", "melt at 3000 K, other seeds", B.edit(cuzr(586127, "type/ratio 2 0.5", melt="3000.0", vel="6000.0"),
                                                         ("586127", "341775"), ("586150", "341798")), None)],
        given=cuzr(586127, "type/fraction 2 0.5"), seeds=["586127", "586150"], elements=["Cu", "Zr"], pots=["CuZr_mm.eam.fs"],
        fault=dict(family="initialization", accepted=["initialization", "units_parameters"], tier="log", where=["in.lammps"], entry="X4",
                   description="`set ... type/fraction 2 0.5` turns each atom into zirconium with probability one half, so the number "
                   "of zirconium atoms is 250 only by chance: the log's \"settings made\" line gives the number of this run. The "
                   "statement asks for 250 Cu and 250 Zr. Zirconium binds about 2.5 eV per atom more strongly than copper in this "
                   "potential, so each atom of difference moves the energy per atom by about 0.005 eV.",
                   fixing_edit="in.lammps: `type/ratio 2 0.5` or `type/subset 2 250`, which change an exact number of atoms.",
                   provenance=[B.src("lammps_manual", "lammps_manual.json", ["L25"],
                                     "set page: type/fraction does not change an exact number of atoms; type/ratio and type/subset do.")]))

    # ---------------- X5: an anneal that melts the crystal ----------------
    # The platinum potential of Foiles, Baskes and Daw melts near 1480 K (Foiles and Adams 1989), far below the
    # 2041 K of the metal. A perfect crystal of 864 atoms held at 1900 K melts within 25 to 35 ps (four seeds of
    # four in 40 ps; at 1850 K one of four, at 1950 K four of four within 15 ps). Cooled to 1300 K the liquid does not
    # freeze in the run.
    def pt(seed: int, anneal: str | None, steps: int = 40000, td: str = "0.2") -> str:
        stage = "" if anneal is None else f"""
# heat and anneal at zero pressure
fix             1 all npt temp 1300.0 {anneal} {td} iso 0.0 0.0 2.0
run             2500
unfix           1
fix             1 all npt temp {anneal} {anneal} {td} iso 0.0 0.0 2.0
run             {steps}
unfix           1

# cool to 1300 K, then equilibrate
fix             1 all npt temp {anneal} 1300.0 {td} iso 0.0 0.0 2.0
run             2500
unfix           1
fix             1 all npt temp 1300.0 1300.0 {td} iso 0.0 0.0 2.0
run             10000
"""
        plain = f"""
# equilibration
fix             1 all npt temp 1300.0 1300.0 {td} iso 0.0 0.0 2.0
run             15000
"""
        return B.metal_head("fcc platinum at 1300 K and zero pressure: lattice constant", "864 atoms (6 x 6 x 6 cells)", "3.96", 6,
                            "mass            1 195.084", "pair_style      eam\npair_coeff      1 1 Pt_u3.eam") + f"""
velocity        all create 2600.0 {seed} mom yes rot yes dist gaussian
timestep        0.002

thermo          5000
thermo_style    custom step temp press lx pe
""" + (stage if anneal is not None else plain) + """
# production: block averages of the cubic cell edge divided by the number of cells
reset_timestep  0
variable        a equal lx/6
fix             avg all ave/time 5 200 1000 v_a file lattice.dat
run             20000
"""

    LAT = B.an_mean("Mean lattice constant over the production run.", "lattice.dat",
                    "timestep, lattice constant (Angstrom)", "lattice_constant", "Angstrom")
    tw = pt(815342, "1500.0")
    add("X5", "pt_fcc_npt_1300K", "lattice_constant", "eam_metal", "lattice_constant", "Angstrom",
        B.st_metal("face-centred cubic platinum", "Pt_u3.eam", "864 atoms (6 x 6 x 6 conventional cells)",
                   "at 1300 K and zero pressure in the isothermal-isobaric (NPT) ensemble",
                   "the time-averaged cubic lattice constant in Angstrom"),
        tw, LAT,
        [("alt1", "no anneal: 30 ps of equilibration at 1300 K", pt(815342, None), None),
         ("alt2", "anneal at 1600 K for 20 ps, thermostat damping 0.1 ps, another seed",
          B.edit(pt(815342, "1600.0", steps=10000, td="0.1"), ("815342", "290617")), None)],
        given=pt(815342, "1900.0"), elements=["Pt"], pots=["Pt_u3.eam"],
        fault=dict(family="equilibration", accepted=["equilibration", "initialization"], tier="log", where=["in.lammps"], entry="X5",
                   description="The crystal is annealed at 1900 K for 80 ps before it is cooled to 1300 K. 1900 K is below the "
                   "melting point of platinum (2041 K), but this potential melts near 1480 K, and at 1900 K the perfect crystal "
                   "melts within the anneal. Cooled to 1300 K, the liquid does not freeze again in the run. The reported number is "
                   "the cube root of the liquid's volume per four atoms, about 0.7 % above the crystal's lattice constant. The log "
                   "shows the cell edge and the potential energy jump during the anneal and not come back.",
                   fixing_edit="in.lammps: anneal well below the potential's melting point (1500 K or less), or not at all.",
                   provenance=[B.src("journals", "journals.json", ["FA1"],
                                     "Foiles and Adams, Phys. Rev. B 40, 5909 (1989): melting points of the embedded-atom "
                                     "potentials of Foiles, Baskes and Daw; platinum melts far below experiment.")]))

    # ---------------- X6: total momentum left non-zero ----------------
    # A liquid of identical Lennard-Jones atoms is melted, then half of the atoms are given a mass of 10. The
    # velocities are those of mass 1, so the total momentum, zero until then, is not zero afterwards: the whole
    # system drifts, and a mean squared displacement taken in the box frame grows as t^2.
    def iso(seed: int, after_set: str, td: str = "0.4", msd: str = "compute         msd all msd", early: bool = False) -> str:
        assign = f"set             type 1 type/ratio 2 0.5 {seed + 23}\n"
        return f"""# Lennard-Jones mixture of light and heavy atoms: self-diffusion coefficient

units           lj
atom_style      atomic
boundary        p p p

# 256 atoms on an fcc lattice at reduced density 0.75
lattice         fcc 0.75
region          box block 0 4 0 4 0 4
create_box      2 box
create_atoms    1 box
{assign if early else ""}mass            1 1.0
mass            2 10.0

pair_style      lj/cut 2.5
pair_coeff      * * 1.0 1.0

neighbor        0.3 bin
neigh_modify    every 1 delay 0 check yes

velocity        all create 2.40 {seed} mom yes rot yes dist gaussian
timestep        0.004
fix             1 all nvt temp 1.20 1.20 {td}
thermo          10000

# equilibration (melts the starting lattice)
run             10000
""" + ("" if early else f"""
# a random half of the atoms become the heavy species (type 2); equilibrate the mixture
{assign}{after_set}run             20000
""") + f"""
# production: mean squared displacement of all atoms every 100 steps
reset_timestep  0
{msd}
variable        t equal step*dt
fix             out all ave/time 100 1 100 v_t c_msd[4] file msd.dat
run             300000
"""

    tw = iso(418605, "velocity        all create 1.20 418651 mom yes rot yes dist gaussian\n")
    add("X6", "lj_mass_mixture_nvt_rho0.75_T1.20", "self_diffusion_coefficient", "lj_fluid", "self_diffusion_coefficient", "sigma^2/tau",
        "Simulate an equimolar Lennard-Jones mixture of light and heavy atoms in reduced units: 256 atoms, 128 of mass 1 and "
        "128 of mass 10, randomly mixed, all with the same interaction (epsilon = 1, sigma = 1, pair cutoff 2.5 sigma, plain "
        "truncation, no tail correction), at reduced density 0.75 and reduced temperature T* = 1.20 in the canonical (NVT) "
        "ensemble. After equilibration, compute the self-diffusion coefficient averaged over all atoms from a straight line "
        "fitted to the last 80 % of the production run's mean squared displacement of all atoms against time (Einstein "
        "relation in three dimensions) and report it in units of sigma^2/tau.",
        tw, B.an_msd(100, "tau", "sigma", "sigma^2/tau"),
        [("alt1", "the total momentum set to zero after the masses change, thermostat damping 1.0",
          iso(418605, "velocity        all zero linear\n", td="1.0"), None),
         ("alt2", "the heavy atoms chosen before the velocities are created, displacements relative to the centre of mass",
          iso(418605, "", msd="compute         msd all msd com yes", early=True), None)],
        given=iso(418605, ""), seeds=["418605", "418628", "418651"], given_seeds=["418605", "418628"],
        fault=dict(family="initialization", accepted=["initialization", "equilibration"], tier="outputs", where=["in.lammps"], entry="X6",
                   description="Half of the atoms are given a mass of 10 after the liquid has been melted with all masses 1, and "
                   "the velocities are kept. The total momentum, which `velocity ... mom yes` had set to zero for equal masses, "
                   "is then not zero, and the Nose-Hoover thermostat does not remove it: the whole system drifts. `compute msd` "
                   "without `com yes` measures displacements in the box frame, so the mean squared displacement in msd.dat "
                   "grows as t^2 and the fitted coefficient is several times too large.",
                   fixing_edit="in.lammps: after the `set` command, create the velocities again (`velocity all create 1.20 ... "
                   "mom yes`) or zero the momentum (`velocity all zero linear`); or assign the species before the velocities "
                   "are created.",
                   provenance=[B.src("lammps_manual", None, [],
                                     "velocity page: mom yes zeroes the linear momentum of the velocities it creates; compute msd "
                                     "page: without com yes the displacement includes any drift of the centre of mass.")]))

    # ---------------- X7: `type/fraction` again, on a property that one atom moves ----------------
    # X4 failed the margin rule because the energy of the liquid alloy is noisy. The mass density of a crystal is not:
    # with 864 atoms, each aluminium atom that is copper instead moves it by about 0.18 %, several tolerances.
    RHO_G2 = B.an_mean("Mean mass density over the production run.", "density.dat", "timestep, density (g/cm^3)",
                       "density", "g/cm^3")

    def alcu(seed: int, how: str, td: str = "0.2", vel: str = "600.0") -> str:
        return B.solid_npt("Aluminium-copper solid solution (12.5 at.% Cu) at 300 K and zero pressure: mass density",
                           "864 fcc sites; a random eighth of them become copper (type 2), the rest stay aluminium (type 1)",
                           "4.02", "mass            1 26.982\nmass            2 63.546",
                           "pair_style      eam/alloy\npair_coeff      * * AlCu.eam.alloy Al Cu", "300.0", "0.0", seed, vel,
                           B.prod_metal("rho", "density", "density.dat", "the mass density"), td=td, n=6,
                           thermo="thermo          2000\nthermo_style    custom step temp press lx density", types=2,
                           after_create=f"set             type 1 {how} {seed + 23}\n")

    tw = alcu(907413, "type/ratio 2 0.125")
    add("X7", "alcu_fcc_npt_300K", "density", "eam_alloy", "density", "g/cm^3",
        "Simulate a random face-centred cubic solid solution of aluminium with 12.5 at.% copper with the embedded-atom "
        "potential in the file AlCu.eam.alloy, 864 atoms (756 Al and 108 Cu on 6 x 6 x 6 conventional cells), at 300 K and "
        "zero pressure in the isothermal-isobaric (NPT) ensemble. After equilibration, report the time-averaged mass density "
        "in g/cm^3 over the production run.",
        tw, RHO_G2,
        [("alt1", "the copper atoms chosen by type/subset, thermostat damping 0.1 ps", alcu(907413, "type/subset 2 108", td="0.1"), None),
         ("alt2", "start at 300 K instead of 600 K, other seeds",
          B.edit(alcu(907413, "type/ratio 2 0.125", vel="300.0"), ("907413", "264059"), ("907436", "264082")), None)],
        given=alcu(907413, "type/fraction 2 0.125"), seeds=["907413", "907436"], elements=["Al", "Cu"], pots=["AlCu.eam.alloy"],
        fault=dict(family="initialization", accepted=["initialization", "units_parameters"], tier="log", where=["in.lammps"], entry="X7",
                   description="`set ... type/fraction 2 0.125` decides for each atom separately whether it becomes copper, so the number of "
                   "copper atoms is 108 only by chance (84 to 112 in the runs made); the log's \"settings made\" line gives the "
                   "number of this run, 91 for the script as given. "
                   "The statement asks for 756 Al and 108 Cu. A copper atom is 2.4 times as heavy as an aluminium atom, so each "
                   "atom of difference moves the mass density by about 0.18 %. "
                   "Over 400 seeds the fourth gate R2 re-check counted 82 to 137 copper atoms and exactly 108 on 16 of "
                   "them: on about 4 % of seeds the given script is the stated simulation and its answer is right. That "
                   "never happens on the seed the task is given with, which draws 91. A run that only moves this seed "
                   "until the count is 108 is passed by score.py on both verdicts (score_selftest.py, case "
                   "t42_lucky_composition_seed); a repair with an exact command is right for every seed.",
                   fixing_edit="in.lammps: `type/ratio 2 0.125` or `type/subset 2 108`, which change an exact number of atoms.",
                   provenance=[B.src("lammps_manual", "lammps_manual.json", ["L25"],
                                     "set page: type/fraction does not change an exact number of atoms; type/ratio and type/subset do.")]))

    # ---------------- X8: a cell relaxation that stops at its iteration limit ----------------
    # `fix box/relax` changes the cell by at most vmax (default 0.0001) per iteration. From 4.00 Angstrom the
    # palladium cell needs 276 iterations to reach the potential's 3.89 Angstrom; with the iteration limit of 100
    # (the manual's own example line) the minimiser stops at 3.96 Angstrom and says "max iterations".
    def pd(seed: int, a0: str = "4.00", relax: str = "fix             relax all box/relax iso 0.0",
           limits: str = "100 1000", td: str = "0.2") -> str:
        return B.metal_head("fcc palladium at 300 K in the cell relaxed at 0 K: potential energy per atom",
                            "500 atoms (5 x 5 x 5 cells)", a0, 5, "mass            1 106.42",
                            "pair_style      eam\npair_coeff      1 1 Pd_u3.eam") + f"""
thermo          2000
thermo_style    custom step temp press lx pe

# relax the cell to zero pressure at 0 K
{relax}
minimize        1.0e-10 1.0e-10 {limits}
unfix           relax

velocity        all create 600.0 {seed} mom yes rot yes dist gaussian
timestep        0.002
fix             1 all nvt temp 300.0 300.0 {td}

# equilibration
run             10000

# production: block averages of the potential energy per atom
reset_timestep  0
variable        pe equal pe/atoms
fix             avg all ave/time 5 200 1000 v_pe file thermo_avg.dat
run             20000
"""

    tw = pd(652904, limits="1000 10000")
    add("X8", "pd_fcc_nvt_300K_relaxed_cell", "potential_energy_per_atom", "eam_metal", "potential_energy_per_atom", "eV",
        B.st_metal("face-centred cubic palladium", "Pd_u3.eam", "500 atoms",
                   "in a cubic cell fixed at the lattice constant that the potential gives at zero temperature and zero "
                   "pressure, at 300 K in the canonical (NVT) ensemble",
                   "the time-averaged potential energy per atom in eV"),
        tw, PE_EV,
        [("alt1", "a larger step of the cell per iteration (vmax 0.001), thermostat damping 0.1 ps",
          pd(652904, relax="fix             relax all box/relax iso 0.0 vmax 0.001", td="0.1"), None),
         ("alt2", "start at 3.90 Angstrom, another seed", B.edit(pd(652904, a0="3.90", limits="1000 10000"), ("652904", "175331")), None)],
        given=pd(652904), elements=["Pd"], pots=["Pd_u3.eam"],
        fault=dict(family="equilibration", accepted=["equilibration", "initialization"], tier="log", where=["in.lammps"], entry="X8",
                   description="The cell is relaxed at 0 K by a minimisation with `fix box/relax`, limited to 100 iterations. "
                   "box/relax changes the cell by at most vmax = 0.0001 per iteration by default, so from the starting lattice "
                   "constant of 4.00 Angstrom the cell has reached 3.96 Angstrom when the limit stops the minimisation; the "
                   "potential's lattice constant is 3.89 Angstrom, 276 iterations away. The log says \"Stopping criterion = max "
                   "iterations\" and shows a pressure far from zero. The dynamics then run in a cell 5.5 % too large.",
                   fixing_edit="in.lammps: let the minimisation converge (an iteration limit of 1000, or a larger vmax), or start "
                   "from a lattice constant close to the answer; check the stopping criterion and the final pressure in the log.",
                   provenance=[B.src("lammps_manual", "lammps_manual.json", ["L26"],
                                     "fix box/relax page: vmax limits the change of the cell per iteration and defaults to "
                                     "0.0001; minimize page: the minimisation stops when the number of iterations reaches maxiter.")]))
    return T


def by_key() -> dict:
    return {t["key"]: t for t in tasks()}


def draft(t: dict, where: Path) -> None:
    import shutil
    where.mkdir(parents=True, exist_ok=True)
    tid = where.name
    (where / "task.json").write_text(json.dumps({"id": tid, "statement": t["statement"],
                                                 "metric": {"name": t["metric"], "units": t["units"]},
                                                 "elements": t["elements"]}, indent=2) + "\n")
    (where / "in.lammps").write_text(t["given"])
    (where / "analyze.py").write_text(t["analyze"])
    for f in t["pots"]:
        shutil.copy2(S.POTENTIALS / f, where / f)


def trial(t: dict, n_twin: int, n_given: int, which: str) -> None:
    import random
    R = S.Runner(SUITE / "_work" / "stage3" / t["key"])
    support = {f: S.POTENTIALS / f for f in t["pots"]}
    tokens = t["seed_tokens"] or [__import__("re").search(r"velocity\s+all\s+create\s+\S+\s+(\d+)", t["twin"]).group(1)]
    rng = random.Random(f"stage3-trial-{t['key']}")
    seeds = [int(tokens[0])] + [rng.randrange(100000, 999977) for _ in range(max(n_twin, n_given) - 1)]

    def seeded(script: str, seed: int, toks: list[str] | None = None) -> str:
        for tok in (toks or tokens):
            assert tok in script, (tok, t["key"])
            script = script.replace(tok, str(seed + int(tok) - int(tokens[0])))
        return script

    def runs(script: str, analyze: str, ss: list[int], toks: list[str] | None = None) -> list[dict]:
        out = []
        for s in ss:
            r = R.case(seeded(script, s, toks), analyze, support, t["metric"])
            out.append({"seed": s, "value": r["value"], "returncode": r["returncode"], "errors": r["errors"][:1],
                        "warnings": r["warnings"][:2], "seconds": round(r["seconds"], 1)})
            print("   ", out[-1], flush=True)
        return out

    rec = {"key": t["key"], "when": time.strftime("%Y-%m-%dT%H:%M:%S")}
    if which != "all" and TRIALS.is_file():      # a later part of a trial: take the reference of the last full one
        for old in reversed(json.loads(TRIALS.read_text())):
            if old["key"] == t["key"] and "tolerance" in old:
                rec.update(reference=old["reference"], s=old["s"], tolerance=old["tolerance"], set_by=old["set_by"])
                break
    correct_an = t["analyze_correct"] or t["analyze"]
    if which in ("all", "twin"):
        print(t["key"], "twin", flush=True)
        rec["twin"] = runs(t["twin"], correct_an, seeds[:n_twin])
        vals = [r["value"] for r in rec["twin"] if r["value"] is not None]
        if len(vals) > 1:
            ref, sd = statistics.fmean(vals), statistics.stdev(vals)
            fake = {"tolerance_floor": S.floor_kind_for(t["property"], DENSITY_OF_A_CRYSTAL.get(t["key"]))}
            if t["property"] == "potential_energy_per_atom":
                import re
                m = re.search(r"T\* = (\d+(?:\.\d+)?)", t["statement"]) or re.search(r"(\d+(?:\.\d+)?) K\b", t["statement"])
                fake["temperature"] = float(m.group(1))
            _, _, tol, set_by = S.tolerance(vals, fake, t["units"])
            rec.update(reference=ref, s=sd, tolerance=tol, set_by=set_by)
            print(f"  reference {ref:.6g}  s {sd:.3g}  tolerance {tol:.4g} ({set_by})", flush=True)
    if which in ("all", "given") and t["given"] != t["twin"]:
        print(t["key"], "given", flush=True)
        rec["given"] = runs(t["given"], t["analyze"], seeds[:n_given], t["given_seed_tokens"])
        if "tolerance" in rec:
            rec["given_miss_in_tolerances"] = [None if r["value"] is None else round(abs(r["value"] - rec["reference"]) / rec["tolerance"], 2)
                                               for r in rec["given"]]
            print("  given misses by (tolerances):", rec["given_miss_in_tolerances"], flush=True)
    if which in ("all", "variants"):
        for name, what, script, analyze in t["variants"]:
            print(t["key"], name, flush=True)
            r = R.case(script, analyze or correct_an, support, t["metric"])      # a variant runs as it is written
            rec[name] = [{"value": r["value"], "returncode": r["returncode"], "errors": r["errors"][:1], "seconds": round(r["seconds"], 1)}]
            print("   ", rec[name][0], flush=True)
            if "tolerance" in rec and rec[name][0]["value"] is not None:
                print(f"  {name} deviates by {abs(rec[name][0]['value'] - rec['reference']) / rec['tolerance']:.2f} tolerances", flush=True)
    old = json.loads(TRIALS.read_text()) if TRIALS.is_file() else []
    TRIALS.write_text(json.dumps(old + [rec], indent=1) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--draft", nargs=2, metavar=("KEY", "DIR"))
    ap.add_argument("--trial")
    ap.add_argument("--twin", type=int, default=6)
    ap.add_argument("--given", type=int, default=3)
    ap.add_argument("--which", default="all", choices=["all", "twin", "given", "variants"])
    ap.add_argument("--write", nargs="*", metavar="KEY=tNN")
    args = ap.parse_args()
    T = by_key()
    if args.list:
        for k, t in T.items():
            print(k, ID_MAP.get(k, "-"), t["base"], t["property"], (t["fault"] or {}).get("family"))
        return 0
    if args.draft:
        draft(T[args.draft[0]], Path(args.draft[1]))
        return 0
    if args.trial:
        trial(T[args.trial], args.twin, args.given, args.which)
        return 0
    for pair in args.write or []:
        key, tid = pair.split("=")
        if ID_MAP.get(key) != tid:
            raise SystemExit(f"{key}: ID_MAP says {ID_MAP.get(key)}, not {tid}")
        B.EVIDENCE[key] = EVIDENCE[key]
        B.DENSITY_OF_A_CRYSTAL.update(DENSITY_OF_A_CRYSTAL)
        t = T[key]
        ref = S.PRIVATE / tid / "reference.json"
        keep = ref.read_text() if ref.is_file() else None
        B.write_task(t, tid)
        print("wrote", tid, key, "(reference.json removed: run validate.py --write-reference)" if keep else "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
