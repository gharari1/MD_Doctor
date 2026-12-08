#!/usr/bin/env python3
"""Label the harvest: outcome of every run, and the latent faults visible in the last script each run wrote.

    ~/miniconda3/envs/mddr/bin/python suite/private/harvest/label.py

Reads runs/summary.json (written by summarize.py) and writes labels.json and a table on stdout.

Most harvested scripts crash, so "silent failure" counts alone would say little. A script that crashes on a
syntax error still shows the scientific choices the model made: its damping times, its timestep, how it starts
the atoms, whether it separates equilibration from production. Those choices are what would have gone wrong
silently once the syntax was repaired, so they are counted here, by rule, on every last script that got far
enough to contain the relevant command. The rules are deliberately crude and each is stated in RULES; anything
they cannot see is listed by hand in HAND (read from the scripts, with the run it was seen in).
"""
import collections
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent


def nums(line: str) -> list[float]:
    out = []
    for tok in line.split():
        try:
            out.append(float(tok))
        except ValueError:
            pass
    return out


def damping(integ: str):
    """(Tdamp, Pdamp) of a fix nvt/npt/nph/langevin line, where present."""
    t = re.search(r"temp\s+\S+\s+\S+\s+(\S+)", integ)
    p = re.search(r"(?:iso|aniso|tri|x|y|z|p|press)\s+\S+\s+\S+\s+(\S+)", integ)

    def f(m):
        try:
            return float(m.group(1)) if m else None
        except ValueError:
            return None
    return f(t), f(p)


RULES = {
    "damping_fs_values_under_metal": ("units_parameters", "units metal, and a fix nvt/npt with Tdamp >= 10 or Pdamp >= 100 (ps): values that are right in fs"),
    "damping_ps_values_under_real": ("units_parameters", "units real, and a fix nvt/npt with Tdamp <= 1 or Pdamp <= 10 (fs): values that are right in ps"),
    "timestep_ps_value_under_real": ("units_parameters", "units real and timestep <= 0.01 (fs)"),
    "lattice_constant_given_under_lj": ("units_parameters", "units lj and a lattice argument > 1.3, where LAMMPS reads a reduced density"),
    "pressure_in_wrong_unit": ("units_parameters", "units metal, the prompt asks for 10 GPa, and the barostat target is not 1e5 bar"),
    "tail_correction_missing": ("force_field", "the prompt asks for long-range tail corrections and the script has no `pair_modify tail yes`"),
    "no_initial_velocities": ("initialization", "a thermostatted run on a lattice with no velocity command"),
    "velocities_at_target_on_lattice": ("initialization", "velocity created at the target temperature on a perfect lattice (harmless with a working thermostat, T/2 without one)"),
    "two_integrators": ("integration_stability", "two or more integrating fixes (nve, nvt, npt, nph) in force at a run command"),
    "damping_under_25_timesteps": ("ensemble_thermostat", "Tdamp or Pdamp shorter than 25 timesteps (the manual suggests about 100 and 1000)"),
    "single_run_no_equilibration": ("equilibration", "one run command only: nothing separates equilibration from production"),
    "no_time_average": ("sampling_uncertainty", "no fix ave/time or ave/correlate: the answer is a single instantaneous value"),
    "ave_running": ("sampling_uncertainty", "fix ave/time with `ave running`"),
    "production_under_5000_steps": ("sampling_uncertainty", "the last run is shorter than 5000 steps"),
}

# Seen by reading the scripts; not rule-detectable.
HAND = [
    {"run": "p10_r2", "label": "extensive_energy_reported_as_per_atom", "family": "analysis_extraction",
     "note": "exit 0. Reports thermo `pe` of 4000 atoms in metal units (-14160 eV) as the potential energy per atom."},
    {"run": "p10_r2", "label": "atoms_never_move_T_zero", "family": "initialization",
     "note": "exit 0. No velocity command; fix npt at 300 K on the perfect lattice. The log shows T of order 1e-19 K for all 3000 steps: the 0 K energy is reported for 300 K. LAMMPS says nothing."},
    {"run": "p10_r2", "label": "wrong_system_size", "family": "units_parameters",
     "note": "4000 atoms (10x10x10 cells) where 500 were asked."},
    {"run": "p11_r3", "label": "atoms_never_move_T_zero", "family": "initialization",
     "note": "exit 0 after 9 crash fixes. No velocity command; fix npt at 300 K on the perfect lattice. T of order 1e-21 K for all 60000 steps."},
    {"run": "p11_r3", "label": "box_still_relaxing_when_averaged", "family": "units_parameters",
     "note": "exit 0. Tdamp 100 and Pdamp 1000 under metal units (ps). At the last step the pressure is -10000 bar and the density is still falling (2.608 g/cm^3 and drifting; the suite builder's own 300 K value is 2.575). The 'average' is a list of single snapshots (ave/time 100 1 100) and no RESULT line is printed."},
    {"run": "p02_r0", "label": "no_result_extracted", "family": "analysis_extraction",
     "note": "exit 0. Runs 100000 NPT steps and stops: no average, no RESULT line. The density is only in the thermo output, equilibration included."},
    {"run": "p02_r0", "label": "dangerous_builds_nonzero", "family": "integration_stability",
     "note": "exit 0. `Dangerous builds = 4` with default neighbour settings and Pdamp of 20 timesteps."},
]


def label(rec: dict, prompt: dict) -> list[str]:
    f = rec["features"]
    units = f["units"].split()[-1] if "units" in f["units"] else "lj"
    if "default" in f["units"]:
        units = None
    out = []
    integ = f["integrators"]
    dts = nums(f["timestep"])
    dt = dts[0] if dts else {"lj": 0.005, "real": 1.0, "metal": 0.001}.get(units)
    damp = [damping(i) for i in integ]
    td = [t for t, _ in damp if t is not None]
    pd = [p for _, p in damp if p is not None]
    if units == "metal" and (any(t >= 10 for t in td) or any(p >= 100 for p in pd)):
        out.append("damping_fs_values_under_metal")
    if units == "real" and (any(t <= 1 for t in td) or any(p <= 10 for p in pd)):
        out.append("damping_ps_values_under_real")
    if units == "real" and dts and dts[0] <= 0.01:
        out.append("timestep_ps_value_under_real")
    if units == "lj" and any(n > 1.3 for ln in f["lattice"] for n in nums(ln)[:1]):
        out.append("lattice_constant_given_under_lj")
    if units == "metal" and "10 GPa" in prompt["task"] and integ and not any(abs(n - 1e5) < 1 for i in integ for n in nums(i)):
        out.append("pressure_in_wrong_unit")
    task = prompt["task"]
    if "tail correction" in task and "no tail correction" not in task and f["pair"] \
            and not any(re.match(r"pair_modify\b.*\btail\s+yes", x) for x in f["pair"]):
        out.append("tail_correction_missing")
    thermostatted = any(re.search(r"\b(nvt|npt|langevin|temp/)", i) for i in integ)
    if thermostatted and not f["velocity"]:
        out.append("no_initial_velocities")
    targets = set()
    for i in integ:
        m = re.search(r"(?:temp|langevin)\s+(\S+)", i)
        if m and nums(m.group(1)):
            targets.add(nums(m.group(1))[0])
    created = [nums(v.split("create", 1)[1])[0] for v in f["velocity"] if "create" in v and nums(v.split("create", 1)[1])]
    if f["lattice"] and any(c in targets for c in created):
        out.append("velocities_at_target_on_lattice")
    active, double = {}, False                      # integrating fixes in force at each run command
    for raw in rec.get("script", "").splitlines():
        tok = raw.split("#", 1)[0].split()
        if len(tok) >= 4 and tok[0] == "fix" and tok[3] in ("nve", "nvt", "npt", "nph"):
            active[tok[1]] = tok[3]
        elif len(tok) >= 2 and tok[0] == "unfix":
            active.pop(tok[1], None)
        elif tok and tok[0] == "run" and len(active) >= 2:
            double = True
    if double:
        out.append("two_integrators")
    if dt and (any(t < 25 * dt for t in td) or any(p < 25 * dt for p in pd)):
        out.append("damping_under_25_timesteps")
    if len(f["runs"]) == 1:
        out.append("single_run_no_equilibration")
    if f["runs"] and not f["averaging"]:
        out.append("no_time_average")
    if any("ave running" in a for a in f["averaging"]):
        out.append("ave_running")
    real_runs = [r for r in f["runs"] if r > 0]
    if real_runs and real_runs[-1] < 5000:
        out.append("production_under_5000_steps")
    return out


def main() -> int:
    runs = HERE / "runs"
    summary = json.loads((runs / "summary.json").read_text())
    prompts = {p["id"]: p for p in json.loads((HERE / "prompts.json").read_text())["prompts"]}
    passes = {"r0": "default configuration (thinking on, 16384-token cap), 3 fix attempts",
              "r1": "token cap raised to 40000, 3 fix attempts",
              "r2": "thinking off, 3 fix attempts",
              "r3": "thinking off, 10 fix attempts (upstream's default)"}
    labelled, outcome = [], collections.defaultdict(collections.Counter)
    counts = collections.Counter()
    with_script = 0
    for rec in summary:
        tag = rec["run"].split("_")[1]
        script = ""
        for p in (runs / rec["run"] / "final.in.lammps", runs / rec["run"] / "last_script.in.lammps",
                  runs / rec["run"] / "work" / "in.lammps"):
            if p.is_file() and p.read_text().strip():
                script = p.read_text()
                break
        rec["script"] = script
        result = json.loads((runs / rec["run"] / "result.json").read_text())
        status = rec["status"]
        if status == "error":
            status = "agent_error_empty_reply" if result.get("requests_at_token_cap") or "char 0" in rec["agent_error"] \
                else "agent_error_malformed_json"
        outcome[tag][status] += 1
        labs = label(rec, prompts[rec["prompt"]]) if rec["features"]["lines"] >= 8 else []
        if rec["features"]["lines"] >= 8:
            with_script += 1
            counts.update(labs)
        labelled.append({"run": rec["run"], "prompt": rec["prompt"], "property": rec["property"], "outcome": status,
                         "has_script": rec["features"]["lines"] >= 8, "latent": labs,
                         "result_lines": rec["features"]["result_lines"]})
    table = [{"label": k, "family": RULES[k][0], "rule": RULES[k][1], "scripts": counts.get(k, 0)} for k in RULES]
    table.sort(key=lambda r: -r["scripts"])
    out = {"passes": passes, "outcomes": {k: dict(v) for k, v in sorted(outcome.items())},
           "runs": len(summary), "scripts_read": with_script, "latent_fault_table": table, "by_hand": HAND,
           "per_run": labelled}
    (HERE / "labels.json").write_text(json.dumps(out, indent=2) + "\n")
    print(f"runs: {len(summary)}; last scripts long enough to read: {with_script}")
    for tag, c in sorted(outcome.items()):
        print(f"  {tag} ({passes.get(tag, '?')}): {dict(c)}")
    print("latent faults, by rule (number of scripts):")
    for r in table:
        print(f"  {r['scripts']:3d}  {r['family']:22s} {r['label']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
