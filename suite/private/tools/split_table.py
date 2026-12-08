#!/usr/bin/env python3
"""The table the planner draws the dev/test split from: every simulation with its tasks.

    ~/miniconda3/envs/mddr/bin/python suite/private/tools/split_table.py [--md suite/private/SPLIT_TABLE.md]

The user's rule (2026-11-27): tasks that share a simulation stay on one side of the split. So the unit of the
split is the simulation, and this table lists, per simulation, its tasks with kind, family, fault-table entry,
both tier labels and property. Below it:

  * pairs of tasks on DIFFERENT simulations where a file of one shows most of the other's correct version. The
    measure is the second gate R2 re-check's (reviews/r2/recheck2/split_groups.py): for an ordered pair A, B, the
    smallest number of lines that differ (comments, blank lines and seeds aside; a changed line counts twice)
    between ANY of A's script files (public, twin, alternative variants: the implementer may read all of a dev
    task's files) and B's twin script, 8 or fewer; or, where B's fix is in analyze.py, between any of A's
    analysis files and B's correct analysis, 2 or fewer;
  * the groups that follow: tasks on one simulation, joined by those pairs. Each group must land on one side;
  * fault-table entries planted on more than one simulation: a split can put the same mechanism on both sides;
  * the counts by family, by both tier labels, by property and by system.

The output names faults and is private.
"""
import argparse
import collections
import difflib
import json
import re
import sys
from pathlib import Path

SUITE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SUITE))
import suitelib as S  # noqa: E402

PILOTS = ("t07", "t12", "t19", "t23", "t31", "t36")
NEAR = 8             # script lines
NEAR_ANALYSIS = 2    # analysis lines, counted only where the other task's fix is in its analysis


def norm(text: str) -> list[str]:
    out = []
    for ln in text.splitlines():
        ln = ln.split("#", 1)[0].rstrip()
        if not ln.strip():
            continue
        ln = re.sub(r"\s+", " ", ln.strip())
        if ln.split()[0] in ("velocity", "set") or "langevin" in ln or "random" in ln:
            ln = re.sub(r"(?<![\w.])\d{5,7}(?![\w.])", "SEED", ln)
        out.append(ln)
    return out


def distance(a: list[str], b: list[str]) -> int:
    return sum(1 for ln in difflib.unified_diff(a, b, lineterm="", n=0) if ln[:1] in "+-" and not ln.startswith(("+++", "---")))


def task_files(t: str) -> dict:
    """Every script and analysis file of a task, public and private, normalised."""
    setup = json.loads((S.PRIVATE / t / "setup.json").read_text())
    public_an = (S.TASKS / t / "analyze.py").read_text()
    correct = S.PRIVATE / t / "analyze.correct.py"
    scripts = {"public": (S.TASKS / t / "in.lammps").read_text(), "twin": (S.PRIVATE / t / "in.correct.lammps").read_text()}
    analyses = {"public": public_an, "twin": correct.read_text() if correct.is_file() else public_an}
    for v in setup.get("variants", []):
        scripts[v["name"]] = (S.PRIVATE / t / v["script"]).read_text()
        if v.get("analyze"):
            analyses[v["name"]] = (S.PRIVATE / t / v["analyze"]).read_text()
    return {"scripts": {k: norm(v) for k, v in scripts.items()}, "analyses": {k: norm(v) for k, v in analyses.items()}}


def near_pairs(index: dict) -> list[dict]:
    files = {t: task_files(t) for t in index}
    out = []
    for a in index:
        for b in index:
            if a == b or index[a]["base"] == index[b]["base"]:
                continue
            script = min(distance(x, files[b]["scripts"]["twin"]) for x in files[a]["scripts"].values())
            fix_in_analysis = files[b]["analyses"]["public"] != files[b]["analyses"]["twin"]
            analysis = min(distance(x, files[b]["analyses"]["twin"]) for x in files[a]["analyses"].values()) if fix_in_analysis else None
            if script <= NEAR or (analysis is not None and analysis <= NEAR_ANALYSIS):
                out.append({"A": a, "B": b, "script_lines": script, "analysis_lines": analysis})
    return out


def groups_of(index: dict, pairs: list[dict]) -> list[list[str]]:
    parent = {t: t for t in index}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    first: dict = {}
    for t, e in index.items():
        parent[find(t)] = find(first.setdefault(e["base"], t))
    for p in pairs:
        parent[find(p["A"])] = find(p["B"])
    groups: dict = {}
    for t in index:
        groups.setdefault(find(t), []).append(t)
    return sorted((sorted(g) for g in groups.values()), key=lambda g: g[0])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--md", help="write the table as Markdown to this file")
    args = ap.parse_args()
    index = json.loads((S.PRIVATE / "index.json").read_text())["tasks"]
    sims: dict = {}
    for t, e in index.items():
        sims.setdefault(e["base"], []).append(t)
    out = ["| Simulation | System | Task | Kind | Family | Fault-table entry | Tier | Tier by cheapest evidence | Property | Pilot |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for base, tasks in sorted(sims.items(), key=lambda kv: kv[1]):
        for i, t in enumerate(tasks):
            e = index[t]
            broken = e["kind"] == "broken"
            out.append(f"| {base if i == 0 else ''} | {e['system'] if i == 0 else ''} | {t} | {e['kind']} | {e['family'] if broken else ''} | "
                       f"{(e.get('table_entry') or '') if broken else ''} | {(e['tier'] or '') if broken else ''} | "
                       f"{(e.get('tier_by_cheapest_evidence') or '') if broken else ''} | {e['property']} | {'pilot' if t in PILOTS else ''} |")
    pairs = near_pairs(index)
    out += ["", f"**Pairs on different simulations: a file of the first is within {NEAR} lines of the second's correct script, or within "
            f"{NEAR_ANALYSIS} lines of its correct analysis where the fix is there:**", ""]
    out += [f"- {p['A']} ({index[p['A']]['base']}) -> {p['B']} ({index[p['B']]['base']}): script {p['script_lines']} lines"
            + (f", analysis {p['analysis_lines']} lines" if p["analysis_lines"] is not None else "")
            for p in sorted(pairs, key=lambda p: (min(p["A"], p["B"]), max(p["A"], p["B"]), p["A"]))] or ["- none"]
    groups = groups_of(index, pairs)
    out += ["", "**Groups: tasks on one simulation, joined by the pairs above. Each group must land on one side of the split.**", ""]
    for g in groups:
        broken = [t for t in g if index[t]["kind"] == "broken"]
        out.append(f"- {', '.join(g)}: {len(broken)} broken, {len(g) - len(broken)} unbroken; families "
                   + (", ".join(sorted({index[t]['family'] for t in broken})) or "none") + ("; holds a pilot" if set(g) & set(PILOTS) else ""))
    out += ["", "As a list for the draw:", "", "```json", json.dumps(groups), "```"]
    entries: dict = {}
    for t, e in index.items():
        if e["kind"] == "broken":
            key = (e.get("table_entry") or "?").split(" ")[0]
            key = "N3/Q1 (a crystal that never melts)" if key in ("N3", "Q1") else key
            entries.setdefault(key, []).append(t)
    out += ["", "**Fault-table entries planted on more than one simulation:**", ""]
    out += [f"- {k}: " + ", ".join(f"{t} ({index[t]['base']})" for t in ts) for k, ts in sorted(entries.items())
            if len({index[t]['base'] for t in ts}) > 1] or ["- none"]
    counts = {}
    broken = [e for e in index.values() if e["kind"] == "broken"]
    for key, rows in (("family", broken), ("tier", broken), ("tier_by_cheapest_evidence", broken), ("property", index.values()),
                      ("system", index.values())):
        counts[key] = dict(sorted(collections.Counter(str(e[key]) for e in rows).items()))
    by_property = collections.defaultdict(lambda: [0, 0])
    for e in index.values():
        by_property[e["property"]][e["kind"] == "unbroken"] += 1
    counts["property_broken_unbroken"] = {k: f"{v[0]} broken, {v[1]} unbroken" for k, v in sorted(by_property.items())}
    counts["simulations"] = len(sims)
    out += ["", f"**Counts** (families and tiers over the {len(broken)} broken tasks; properties and systems over all {len(index)}):", "", "```json",
            json.dumps(counts, indent=2), "```"]
    text = "\n".join(out)
    print(text)
    if args.md:
        Path(args.md).write_text("# Simulations and their tasks, for drawing the split (private)\n\nWritten by `tools/split_table.py` from "
                                 "`index.json` and the task files. Tasks on one simulation stay on one side of the split.\n\n" + text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
