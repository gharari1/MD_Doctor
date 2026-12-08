#!/usr/bin/env python3
"""Tables for suite/private/DECISIONS.md, computed from the private files. Nothing here changes a task.

KEPT FOR THE RECORD. The user decided on 2026-11-27 and the decisions were applied: the references now come from
16 seeds under rule (c), and several tasks were replaced. The tables in DECISIONS.md are those of commit d671657
and are frozen; do not run this with --write. Run without it, the tool compares the four candidate rules on
today's references, which is not what DECISIONS.md records.

    ~/miniconda3/envs/mddr/bin/python suite/private/tools/decision_tables.py            # print
    ~/miniconda3/envs/mddr/bin/python suite/private/tools/decision_tables.py --write    # refresh DECISIONS.md

DECISIONS.md holds the text; each table sits between `<!-- BEGIN name -->` and `<!-- END name -->` and is replaced
by --write. The tables:

  floors, floors_summary
            four candidate tolerance rules, per task: tolerance, which term sets it, the smallest miss of the given
            script (broken tasks) and the largest deviation of the correct runs (held-out twin seeds, variants,
            and the given script of an unbroken task)
  siblings  which tasks share a simulation, which of them measure the same property (one reference value), and
            whose public files are another task's twin
  near      pairs of tasks on different simulations whose scripts differ by a few lines
  seeds16_three, seeds16_all
            what reference, tolerance and margins become when the twin's 8 further seeds of more_seeds.json are
            added to the 8 that set them today: for t18, t37 and t38 under every rule, and for all tasks
"""
import argparse
import difflib
import json
import re
import statistics
import sys
from pathlib import Path

SUITE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SUITE))
import suitelib as S  # noqa: E402

KB = {"eV": 8.617333262e-5, "kcal/mol": 0.0019872043, "epsilon": 1.0, "epsilon_AA": 1.0}
ENERGY_FLOOR_KT = 0.01        # candidate (b): 0.01 k_B T per atom
CRYSTAL_FLOOR = 0.0002        # candidate (c): 0.02 % for lattice constants and crystal densities
CRYSTAL_DENSITY_TASKS_SYSTEMS = ("eam_metal", "eam_alloy", "lj_solid")
SHARED_SEEDS = (101, 202, 303, 404, 505, 606, 707)


def load() -> dict:
    out = {}
    for tid in S.task_ids():
        d = S.PRIVATE / tid
        out[tid] = {"setup": json.loads((d / "setup.json").read_text()), "fault": json.loads((d / "fault.json").read_text()),
                    "ref": json.loads((d / "reference.json").read_text()),
                    "task": json.loads((S.TASKS / tid / "task.json").read_text()),
                    "script": (S.TASKS / tid / "in.lammps").read_text(), "analyze": (S.TASKS / tid / "analyze.py").read_text(),
                    "twin_script": (d / "in.correct.lammps").read_text(),
                    "twin_analyze": (d / "analyze.correct.py").read_text() if (d / "analyze.correct.py").is_file()
                    else (S.TASKS / tid / "analyze.py").read_text()}
    return out


def no_seed(script: str) -> str:
    for pat in S.SEED_SYNTAX:
        script = re.sub(pat, lambda m: m.group(1) + "SEED", script, flags=re.M)
    return script


def temperature(statement: str, units: str) -> float:
    """The temperature a statement gives, in the units of the task (K, or reduced)."""
    m = re.search(r"T\* = (\d+(?:\.\d+)?)", statement) or re.search(r"(\d+(?:\.\d+)?) K\b", statement)
    return float(m.group(1))


def floor_term(t: dict, rule: str, ref: float) -> tuple[float, str]:
    prop, system = t["setup"]["property"], t["setup"]["system"]
    if rule != "a" and prop == "potential_energy_per_atom":
        return ENERGY_FLOOR_KT * KB[t["ref"]["units"]] * temperature(t["task"]["statement"], t["ref"]["units"]), "0.01 kT"
    if rule in ("c", "d") and (prop == "lattice_constant" or (prop == "density" and system in CRYSTAL_DENSITY_TASKS_SYSTEMS)):
        return CRYSTAL_FLOOR * abs(ref), "0.02 %"
    return S.TOL_FLOOR * abs(ref), "0.2 %"


OUTPUT_ONLY = ("variable", "compute", "thermo", "thermo_style", "thermo_modify", "reset_timestep")


def physics(script: str) -> str:
    """A twin script without its seeds, comments and output commands: two tasks with the same text here and the
    same seed run the same trajectory, whatever they write to disk."""
    keep = []
    for raw in no_seed(script).splitlines():
        tok = raw.split("#", 1)[0].split()
        if not tok or tok[0] in OUTPUT_ONLY or (tok[0] == "fix" and len(tok) > 3 and tok[3].startswith("ave/")):
            continue
        keep.append(" ".join(tok))
    return "\n".join(keep)


def pools(tasks: dict) -> list[list[str]]:
    """Tasks that measure the same property of the same simulation: one physical reference value."""
    groups: dict = {}
    for tid, t in tasks.items():
        groups.setdefault((t["setup"]["base"], t["setup"]["property"]), []).append(tid)
    return sorted(groups.values())


def twin_runs(tasks: dict, tid: str, extra: dict | None) -> list[tuple[int, float]]:
    """(seed, value) of the twin runs that set a task's reference: the 8 of reference.json, and with `extra`
    (more_seeds.json) the 8 further seeds as well."""
    r = tasks[tid]["ref"]
    runs = list(zip(r["seeds"], r["twin_values"]))
    if extra:
        runs += list(zip(extra["seeds"], extra["tasks"][tid]["twin_values"]))
    return runs


def pooled_runs(tasks: dict, group: list[str], extra: dict | None = None) -> list[float]:
    """The distinct twin runs of a pool over the reference seeds. Two tasks with the same seed and the same
    physics ran one trajectory, which counts once."""
    runs = {}
    for tid in group:
        sig = physics(tasks[tid]["twin_script"])
        for seed, v in twin_runs(tasks, tid, extra):
            runs.setdefault((seed, sig), v)
    return list(runs.values())


def rule_values(tasks: dict, rule: str, extra: dict | None = None) -> dict:
    """reference, s, tolerance and what sets it, for every task under one candidate rule."""
    pooled = {}
    if rule == "d":
        for g in pools(tasks):
            runs = pooled_runs(tasks, g, extra)
            for tid in g:
                pooled[tid] = runs
    out = {}
    for tid, t in tasks.items():
        values = pooled.get(tid, [v for _, v in twin_runs(tasks, tid, extra)])
        ref, sd = statistics.fmean(values), statistics.stdev(values)
        floor, floor_name = floor_term(t, rule, ref)
        tol = max(S.TOL_K * sd, floor)
        out[tid] = {"reference": ref, "s": sd, "tolerance": tol, "set_by": "5 s" if S.TOL_K * sd >= floor else floor_name,
                    "runs": len(values)}
    return out


def deviations(t: dict, v: dict) -> dict:
    ref, tol = v["reference"], v["tolerance"]
    dev = lambda x: abs(x - ref) / tol
    r = t["ref"]
    given = [dev(x) for x in r["given_values"]]
    return {"given_min": min(given), "given_max": max(given), "held_out_max": max(dev(x) for x in r["held_out_twin_values"]),
            "reference_seeds_max": max(dev(x) for x in r["twin_values"]),
            "variants_max": max(dev(x["value"]) for x in r["variants"])}


def fmt(x: float) -> str:
    return f"{x:.4g}"


def big(x: float) -> str:
    return f"{x:.2f}" if x < 1000 else f"{x:.0f}"


def table_floors(tasks: dict) -> tuple[str, str]:
    rules = {k: rule_values(tasks, k) for k in "abcd"}
    lines = ["| Task | Kind | Property | Units | (a) tol | set by | given | correct | (b) tol | set by | given | correct | "
             "(c) tol | set by | given | correct | (d) tol | set by | runs | given | correct |",
             "|---|---|---|---|" + "---|" * 17]
    fails = {k: [] for k in "abcd"}
    outside = {k: [] for k in "abcd"}
    for tid, t in tasks.items():
        control = t["fault"]["control"]
        cells = [tid, "unbroken" if control else "broken", t["setup"]["property"], t["ref"]["units"]]
        for k in "abcd":
            v = rules[k][tid]
            d = deviations(t, v)
            correct = max(d["held_out_max"], d["variants_max"], d["given_max"] if control else 0.0)
            cells += [fmt(v["tolerance"]), v["set_by"]] + ([str(v["runs"])] if k == "d" else []) + \
                     ["" if control else big(d["given_min"]), f"{correct:.2f}"]
            if not control and d["given_min"] < S.MARGIN:
                fails[k].append(f"{tid} ({d['given_min']:.2f})")
            if correct > 1.0:
                outside[k].append(f"{tid} ({correct:.2f})")
        lines.append("| " + " | ".join(cells) + " |")
    summary = ["| Rule | Tolerance set by the floor in | Broken tasks under 2 tolerances | Correct runs outside 1 tolerance | Smallest miss |",
               "|---|---|---|---|---|"]
    names = {"a": "(a) today", "b": "(b) 0.01 kT for energies", "c": "(c) and 0.02 % for lattice constants and crystal densities",
             "d": "(d) as (c), pooled over tasks on one simulation and property"}
    for k in "abcd":
        n_floor = sum(1 for v in rules[k].values() if v["set_by"] != "5 s")
        misses = {tid: deviations(t, rules[k][tid])["given_min"] for tid, t in tasks.items() if not t["fault"]["control"]}
        low = sorted(misses.items(), key=lambda kv: kv[1])[:3]
        summary.append(f"| {names[k]} | {n_floor} of {len(tasks)} | {', '.join(fails[k]) or 'none'} | {', '.join(outside[k]) or 'none'} | "
                       + ", ".join(f"{t} {m:.2f}" for t, m in low) + " |")
    return "\n".join(lines), "\n".join(summary)


def table_siblings(tasks: dict) -> str:
    bases: dict = {}
    for tid, t in tasks.items():
        bases.setdefault(t["setup"]["base"], []).append(tid)
    share = {tid: g for g in pools(tasks) if len(g) > 1 for tid in g}
    gives = {}
    for a, ta in tasks.items():
        for b, tb in tasks.items():
            if a == b or tb["fault"]["control"]:
                continue
            script = no_seed(ta["script"]) == no_seed(tb["twin_script"])
            analyze = ta["analyze"] == tb["twin_analyze"]
            where = set(tb["fault"]["fault_location"])
            if script and analyze:
                gives.setdefault(a, []).append(f"{b} (both files)")
            elif script and "in.lammps" in where:
                gives.setdefault(a, []).append(f"{b} (script)")
            elif analyze and "analyze.py" in where and ta["setup"]["base"] == tb["setup"]["base"]:
                gives.setdefault(a, []).append(f"{b} (analysis)")
    lines = ["| Simulation | Tasks (family) | Same property, so one reference value | Public files that are another task's twin |", "|---|---|---|---|"]
    for base, ids in sorted(bases.items(), key=lambda kv: kv[1]):
        label = ", ".join(f"{t} ({'unbroken' if tasks[t]['fault']['control'] else tasks[t]['fault']['family']})" for t in ids)
        groups = sorted({tuple(share[t]) for t in ids if t in share})
        same = "; ".join("/".join(g) + " = " + ", ".join(fmt(tasks[t]["ref"]["reference"]) for t in g) for g in groups) or "none"
        twin_of = "; ".join(f"{t} gives {', '.join(gives[t])}" for t in ids if t in gives) or "none"
        lines.append(f"| {base} | {label} | {same} | {twin_of} |")
    return "\n".join(lines)


def table_near(tasks: dict, limit: int = 6) -> str:
    """Pairs on different simulations: how many lines the public script of one differs from the twin script of the
    other, seeds aside. A small number means holding the first task shows most of the second's correct script."""
    rows = []
    for a, ta in tasks.items():
        for b, tb in tasks.items():
            if a == b or ta["setup"]["base"] == tb["setup"]["base"] or tb["fault"]["control"] or "in.lammps" not in tb["fault"]["fault_location"]:
                continue
            x, y = no_seed(ta["script"]).splitlines(), no_seed(tb["twin_script"]).splitlines()
            n = sum(1 for ln in difflib.unified_diff(x, y, lineterm="", n=0) if ln[:1] in "+-" and not ln.startswith(("+++", "---")) and ln[1:].strip())
            if n <= limit:
                rows.append((n, a, b))
    lines = ["| Public script of | Twin script of | Lines that differ |", "|---|---|---|"]
    lines += [f"| {a} ({tasks[a]['setup']['base']}) | {b} ({tasks[b]['setup']['base']}) | {n} |" for n, a, b in sorted(rows)]
    return "\n".join(lines) if rows else "No pair of tasks on different simulations is this close."


RULE_NAMES = {"a": "(a)", "b": "(b)", "c": "(c)", "d": "(d)"}


def correct_max(t: dict, v: dict) -> float:
    d = deviations(t, v)
    return max(d["held_out_max"], d["variants_max"], d["given_max"] if t["fault"]["control"] else 0.0)


def table_seeds16(tasks: dict, extra: dict) -> tuple[str, str]:
    """Reference, tolerance and margins with 8 and with 16 twin seeds."""
    r8 = {k: rule_values(tasks, k) for k in "abcd"}
    r16 = {k: rule_values(tasks, k, extra) for k in "abcd"}
    three = ["| Task | Rule | Reference, 8 → 16 seeds | Tolerance, 8 → 16 | Set by, with 16 | Smallest miss of the given script, 8 → 16 | "
             "Largest deviation of a correct run, 8 → 16 |", "|---|---|---|---|---|---|---|"]
    for tid in ("t18", "t37", "t38"):
        t = tasks[tid]
        for k in "abcd":
            a, b = r8[k][tid], r16[k][tid]
            three.append(f"| {tid} | {RULE_NAMES[k]} | {fmt(a['reference'])} → {fmt(b['reference'])} | {fmt(a['tolerance'])} → {fmt(b['tolerance'])} | "
                         f"{b['set_by']} ({b['runs']} runs) | {big(deviations(t, a)['given_min'])} → {big(deviations(t, b)['given_min'])} | "
                         f"{correct_max(t, a):.2f} → {correct_max(t, b):.2f} |")
    rows = ["| Task | Kind | s over 16 seeds / s over 8 | (a) tolerance, 8 → 16 | (a) given, 8 → 16 | (a) correct, 8 → 16 | "
            "(c) tolerance, 8 → 16 | (c) given, 8 → 16 | (c) correct, 8 → 16 | (d) given, 16 | (d) correct, 16 |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    under, outside, ratios = {k: [] for k in "abcd"}, {k: [] for k in "abcd"}, {}
    for tid, t in tasks.items():
        control = t["fault"]["control"]
        own8 = [v for _, v in twin_runs(tasks, tid, None)]
        own16 = [v for _, v in twin_runs(tasks, tid, extra)]
        ratios[tid] = statistics.stdev(own16) / statistics.stdev(own8)
        cells = [tid, "unbroken" if control else "broken", f"{ratios[tid]:.2f}"]
        for k in "ac":
            a, b = r8[k][tid], r16[k][tid]
            cells += [f"{fmt(a['tolerance'])} → {fmt(b['tolerance'])}",
                      "" if control else f"{big(deviations(t, a)['given_min'])} → {big(deviations(t, b)['given_min'])}",
                      f"{correct_max(t, a):.2f} → {correct_max(t, b):.2f}"]
        b = r16["d"][tid]
        cells += ["" if control else big(deviations(t, b)["given_min"]), f"{correct_max(t, b):.2f}"]
        rows.append("| " + " | ".join(cells) + " |")
        for k in "abcd":
            v = r16[k][tid]
            if not control and deviations(t, v)["given_min"] < S.MARGIN:
                under[k].append(f"{tid} ({deviations(t, v)['given_min']:.2f})")
            if correct_max(t, v) > 1.0:
                outside[k].append(f"{tid} ({correct_max(t, v):.2f})")
    rows += ["", "| Rule, with 16 seeds | Broken tasks under 2 tolerances | Correct runs outside 1 tolerance | Smallest misses |", "|---|---|---|---|"]
    for k in "abcd":
        misses = sorted(((deviations(t, r16[k][tid])["given_min"], tid) for tid, t in tasks.items() if not t["fault"]["control"]))[:3]
        rows.append(f"| {RULE_NAMES[k]} | {', '.join(under[k]) or 'none'} | {', '.join(outside[k]) or 'none'} | "
                    + ", ".join(f"{tid} {m:.2f}" for m, tid in misses) + " |")
    big_ratio = sorted(((r, tid) for tid, r in ratios.items() if r >= 1.25), reverse=True)
    rows += ["", "Tasks whose spread over 16 seeds is at least 1.25 times the spread over 8: "
             + (", ".join(f"{tid} ({r:.2f})" for r, tid in big_ratio) or "none") + "."]
    return "\n".join(three), "\n".join(rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="replace the tables in suite/private/DECISIONS.md")
    args = ap.parse_args()
    tasks = load()
    floors, floors_summary = table_floors(tasks)
    tables = {"floors_summary": floors_summary, "floors": floors, "siblings": table_siblings(tasks), "near": table_near(tasks)}
    more = S.PRIVATE / "more_seeds.json"
    if more.is_file():
        extra = json.loads(more.read_text())
        if set(extra["tasks"]) == set(tasks) and not any(v["failed_seeds"] for v in extra["tasks"].values()):
            tables["seeds16_three"], tables["seeds16_all"] = table_seeds16(tasks, extra)
    if not args.write:
        for name, text in tables.items():
            print(f"== {name}\n{text}\n")
        return 0
    doc = S.PRIVATE / "DECISIONS.md"
    text = doc.read_text()
    for name, table in tables.items():
        pattern = re.compile(rf"(<!-- BEGIN {name} -->\n)(?:.*?\n)??(<!-- END {name} -->)", re.S)
        if not pattern.search(text):
            raise SystemExit(f"DECISIONS.md has no place for the table '{name}'")
        text = pattern.sub(lambda m: m.group(1) + table + "\n" + m.group(2), text)
    doc.write_text(text)
    print(f"tables written into {doc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
