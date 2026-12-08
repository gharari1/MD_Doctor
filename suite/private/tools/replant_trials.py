#!/usr/bin/env python3
"""Trial measurements for suite/private/DECISIONS.md, section 2: would a fault still miss by a clear margin if its
task were moved to another simulation? Nothing here is a task and nothing in suite/tasks is changed.

    ~/miniconda3/envs/mddr/bin/python suite/private/tools/replant_trials.py

Each trial takes an existing public script, changes the state point or the reported property, runs that as the
correct version with 6 seeds, plants the fault and runs it with 1 to 3 seeds. Results:
suite/private/replant_trials.json (value, exit status, first ERROR line, seconds for every run). Margins are to be
read as estimates: a real task would use 8 seeds, two variants and the full validation.
"""
import json, statistics, sys
from pathlib import Path
SUITE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SUITE))
import suitelib as S

R = S.Runner(SUITE / "_work" / "trials" / "sims")
out = {}

def sub(text, *pairs):
    for a, b in pairs:
        assert a in text, a
        text = text.replace(a, b)
    return text

def run(script, analyze, support, seeds, base):
    vals = []
    for s in seeds:
        r = R.case(sub(script, (base, str(s))) if base else script, analyze, support)
        vals.append((r["value"], r["returncode"], r["errors"][:1], r["seconds"]))
    return vals

def summary(name, twin, given, note):
    tv = [v[0] for v in twin]
    ref, sd = statistics.fmean(tv), statistics.stdev(tv)
    out[name] = {"note": note, "twin": twin, "given": given, "reference": ref, "s": sd}
    print(name, "twin", [round(x, 6) for x in tv], "ref", round(ref, 6), "s", f"{sd:.3g}", "| given", [(v[0], v[1], v[2]) for v in given], flush=True)

# 1. U4 (a metal timestep under real units) on liquid argon at another state point: 110 K and 10 atm
t34 = S.TASKS / "t34"
ar = sub((t34 / "in.lammps").read_text(), ("create 180.0", "create 220.0"), ("temp 180.0 180.0 400.0", "temp 220.0 220.0 400.0"),
         ("temp 180.0 90.0 400.0", "temp 220.0 110.0 400.0"), ("temp 90.0 90.0 400.0 iso 2.0 2.0 4000.0", "temp 110.0 110.0 400.0 iso 10.0 10.0 4000.0"))
an = (t34 / "analyze.py").read_text()
twin = run(ar, an, {}, [862431, 101, 202, 303, 404, 505], "862431")
given = run(sub(ar, ("timestep        4.0", "timestep        0.001")), an, {}, [862431, 101], "862431")
summary("U4_argon_110K_10atm_density", twin, given, "g/cm^3")

# 2. I1 (timestep four times too long) on the Lennard-Jones solid: lattice constant
t14 = S.TASKS / "t14"
sol, an = (t14 / "in.lammps").read_text(), (t14 / "analyze.py").read_text()
twin = run(sol, an, {}, [355021, 101, 202, 303, 404, 505], "355021")
given = run(sub(sol, ("timestep        0.005", "timestep        0.02")), an, {}, [355021, 101, 202], "355021")
summary("I1_lj_solid_lattice_constant", twin, given, "sigma; timestep 0.02 against 0.005")
given = run(sub(sol, ("timestep        0.005", "timestep        0.015")), an, {}, [355021, 101, 202], "355021")
summary("I1_lj_solid_lattice_constant_dt0.015", twin, given, "sigma; timestep 0.015 against 0.005")

# 3. N2 (no initial velocities) on aluminium at 500 K and zero pressure: potential energy per atom
t04, t40 = S.TASKS / "t04", S.TASKS / "t40"
al = sub((t04 / "in.lammps").read_text(), ("create 600.0", "create 1000.0"), ("temp 300.0 300.0 0.2 iso 1.0 1.0 2.0", "temp 500.0 500.0 0.2 iso 0.0 0.0 2.0"), ("thermo_style    custom step temp press lx density", "thermo_style    custom step temp press lx pe"),
         ("variable        rho equal density\nfix             avg all ave/time 5 200 1000 v_rho file density.dat", "variable        pe equal pe/atoms\nfix             avg all ave/time 5 200 1000 v_pe file thermo_avg.dat"))
an = (t40 / "analyze.py").read_text()
sup = {"Al_jnp.eam": t04 / "Al_jnp.eam"}
twin = run(al, an, sup, [615271, 101, 202, 303, 404, 505], "615271")
line = "velocity        all create 1000.0 615271 mom yes rot yes dist gaussian\n"
given = run(sub(al, (line, "")), an, sup, [0], None)
summary("N2_aluminium_500K_energy", twin, given, "eV")
# the same on nickel at 300 K and zero pressure
t23 = S.TASKS / "t23"
ni = sub((t23 / "in.lammps").read_text(), ("create 1200.0", "create 600.0"), ("temp 600.0 600.0 0.2", "temp 300.0 300.0 0.2"),
         ("variable        a equal lx/6\nfix             avg all ave/time 5 200 1000 v_a file lattice.dat", "variable        pe equal pe/atoms\nfix             avg all ave/time 5 200 1000 v_pe file thermo_avg.dat"))
sup = {"Ni_u3.eam": t23 / "Ni_u3.eam"}
twin = run(ni, an, sup, [730219, 101, 202, 303, 404, 505], "730219")
line = "velocity        all create 600.0 730219 mom yes rot yes dist gaussian\n"
given = run(sub(ni, (line, "")), an, sup, [0], None)
summary("N2_nickel_300K_energy", twin, given, "eV")
(S.PRIVATE / "replant_trials.json").write_text(json.dumps(out, indent=1) + "\n")
