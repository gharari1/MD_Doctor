#!/usr/bin/env python3
"""Acceptance tests of the MD Doctor suite, from the files alone.

    ~/miniconda3/envs/mddr/bin/python suite/validate.py                 # every task; writes the report
    ~/miniconda3/envs/mddr/bin/python suite/validate.py --task t12      # one task (repeat --task for more)
    ~/miniconda3/envs/mddr/bin/python suite/validate.py --task t12 --write-reference   # suite builder only

Run from the project root. For every task it runs, from a clean working directory:

  1 layout      the public folder loads with the harness's own loader, is flat, and its analyze.py meets the
                reporting contract (one JSON object on the last line, the metric name of task.json, a finite number)
  2 runs        the given script exits 0 with no ERROR in the log and inside the per-run time limit, for every seed
  3 given       broken task: the metric misses the reference by at least MARGIN tolerances in every seed;
                unbroken task: it is inside the tolerance as shipped and in every held-out seed
  4 correct     the correct twin is inside the tolerance in every held-out seed (seeds that were not used for the
                reference or the tolerance), its mean over the reference seeds is the stored reference and their
                spread gives the stored tolerance, every alternative correct variant is inside the tolerance, and
                all of them run inside the per-run limit
  5 harness     `python -m harness.run_task --arm B1` on the public folder ends `completed` with metric_status ok
                and the value of the direct run; `python -m harness.rerun` on that run reproduces it
  6 lint        no word or file name in the public folder gives the task's status away; seeds, comments and
                task.json have the same form in every task (compared across all public folders); a comment
                heads the same kind of lines in the given script as in the twin; the public files differ from
                the private twin exactly where the private record says, and nowhere for an unbroken task
  7 provenance  every broken task cites at least one source whose recorded check confirms the claim

One LAMMPS job runs at a time. Results go to suite/private/validation_report.json (all tasks) or are printed
(--task). Exit status 0 only if every test of every task passed.

--write-reference is the suite builder's step: it computes reference.json (reference, seed spread, tolerance, the
values behind them) and the fixing diff in fault.json from the twin, then validates as usual. A plain run never
writes into suite/private/<task>/.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import suitelib as S  # noqa: E402

sys.path.insert(0, str(S.PROJECT))

# Seeds are recorded per task in the private setup.json: `twin_seeds` (the script's own seed first, then fifteen
# drawn by suitelib.draw_seeds) set the reference and the tolerance; `held_out_seeds` (three more from the same
# draw) never do: they are the test of "a correct run is inside".
SEED_DIGITS = 6                      # every seed written in a public script has this many digits
MIN_TASKS_PER_COMMENT_PLACE = 3      # a comment may head a kind of block only if at least this many tasks do so
MIN_SHARED_UNDER_COMMENT = 0.5       # share of the commands under a comment that given script and twin must have in common
PUBLIC_NAMES = {"task.json", "in.lammps", "analyze.py"}
# Words that must not appear in a public file. "error" is allowed only as "standard error".
FORBIDDEN = ["fault", "broken", "bug", "buggy", "twin", "control", "planted", "wrong", "incorrect", "mistake",
             "inject", "seeded", "trap", "trick", "pitfall", "benchmark", "doctor", "mddr", "repair", "unbroken",
             "fixme", "todo", "hint", "deliberate", "intentional", "sabotage", "corrupt", "flawed", "suspicious",
             "family", "tier"]
OFFLINE_MODEL = S.SUITE / "model_offline.json"
OFFLINE_KEY_ENV = "MDDR_SUITE_OFFLINE_KEY"
SAME = 1e-9          # relative agreement asked of two runs of the same files on this machine


def close(a, b) -> bool:
    return a is not None and b is not None and abs(a - b) <= SAME * max(1.0, abs(a), abs(b))


# ---------------------------------------------------------------------------------------------------------------
def gather(task_id: str) -> dict:
    """Everything about a task that is read from files: public texts, private texts, setup."""
    pub = S.TASKS / task_id
    priv = S.PRIVATE / task_id
    g = {"id": task_id, "pub": pub, "priv": priv, "problems": []}
    g["task"] = json.loads((pub / "task.json").read_text())
    g["script"] = (pub / "in.lammps").read_text()
    g["analyze"] = (pub / "analyze.py").read_text()
    g["support"] = S.support_files(pub)
    g["setup"] = json.loads((priv / "setup.json").read_text())
    g["fault"] = json.loads((priv / "fault.json").read_text())
    g["twin_script"] = (priv / "in.correct.lammps").read_text()
    ca = priv / "analyze.correct.py"
    g["twin_analyze"] = ca.read_text() if ca.is_file() else g["analyze"]
    g["has_correct_analyze"] = ca.is_file()
    ref = priv / "reference.json"
    g["reference"] = json.loads(ref.read_text()) if ref.is_file() else None
    tokens = g["setup"]["seed_tokens"]
    g["base_seeds"] = [int(t) for t in tokens]
    # a given script may carry fewer seeds than its twin (for example none at all); then every "seed" is the same run
    g["given_tokens"] = g["setup"].get("given_seed_tokens", tokens)
    g["seeds"] = [int(x) for x in g["setup"].get("twin_seeds", [])]
    g["held_out"] = [int(x) for x in g["setup"].get("held_out_seeds", [])]
    if (len(g["seeds"]) != S.N_TWIN_SEEDS or len(g["held_out"]) != S.N_HELD_OUT_SEEDS or g["seeds"][0] != g["base_seeds"][0]
            or len(set(g["seeds"] + g["held_out"])) != S.N_TWIN_SEEDS + S.N_HELD_OUT_SEEDS):
        raise SystemExit(f"{task_id}: setup.json must list {S.N_TWIN_SEEDS} distinct twin_seeds, the script's own first, and "
                         f"{S.N_HELD_OUT_SEEDS} other held_out_seeds")
    return g


def seeded(g: dict, script: str, seed: int, tokens: list[str] | None = None) -> str:
    """The script with each of its seed tokens moved by (seed - the twin's first seed). seeds[0] gives the script
    unchanged. `tokens` defaults to the twin's list; a given script that carries none is returned as it is. All
    tokens are replaced in one pass, so a new value can never be taken for another token."""
    tokens = g["setup"]["seed_tokens"] if tokens is None else tokens
    if not tokens:
        return script
    new = {tok: str(seed + int(tok) - g["base_seeds"][0]) for tok in tokens}
    pattern = r"(?<![\w.])(" + "|".join(re.escape(t) for t in sorted(tokens, key=len, reverse=True)) + r")(?![\w.])"
    found = set(re.findall(pattern, script))
    if found != set(tokens):
        raise ValueError(f"{g['id']}: seed token(s) {sorted(set(tokens) - found)} not found in script")
    return re.sub(pattern, lambda m: new[m.group(1)], script)


def run_values(g: dict, runner: S.Runner, script: str, analyze: str, seeds: list[int],
               tokens: list[str] | None = None) -> list[dict]:
    out = []
    for s in seeds:
        r = runner.case(seeded(g, script, s, tokens), analyze, g["support"], g["task"]["metric"]["name"])
        out.append({"seed": s, "value": r["value"], "returncode": r["returncode"], "seconds": r["seconds"],
                    "errors": r["errors"], "warnings": r["warnings"], "analysis_status": r["analysis_status"],
                    "analysis_seconds": r.get("analysis_seconds")})
    return out


# ---------------------------------------------------------------------------------------------------------------
def write_reference(g: dict, runner: S.Runner) -> None:
    twin = run_values(g, runner, g["twin_script"], g["twin_analyze"], g["seeds"][:S.N_TWIN_SEEDS])
    bad = [t for t in twin if t["value"] is None]
    if bad:
        raise SystemExit(f"{g['id']}: the correct twin gave no value for seed(s) {[t['seed'] for t in bad]}: {bad[0]}")
    values = [t["value"] for t in twin]
    ref, sd, tol, set_by = S.tolerance(values, g["setup"], g["task"]["metric"]["units"])
    held = run_values(g, runner, g["twin_script"], g["twin_analyze"], g["held_out"])
    fault = g["fault"]
    diffs = []
    if g["script"] != g["twin_script"]:
        diffs.append(S.unified_diff(g["script"], g["twin_script"], "in.lammps (given)", "in.lammps (correct)"))
    if g["analyze"] != g["twin_analyze"]:
        diffs.append(S.unified_diff(g["analyze"], g["twin_analyze"], "analyze.py (given)", "analyze.py (correct)"))
    fault["fixing_diff"] = "".join(diffs) or None
    (g["priv"] / "fault.json").write_text(json.dumps(fault, indent=2) + "\n")
    reference = {
        "task_id": g["id"],
        "metric": g["task"]["metric"]["name"],
        "units": g["task"]["metric"]["units"],
        "reference": ref,
        "seed_std": sd,
        "tolerance": tol,
        "tolerance_rule": S.TOLERANCE_RULE,
        "tolerance_set_by": set_by,
        "tolerance_floor": S.floor_of(g["setup"], g["task"]["metric"]["units"], ref)[0],
        "margin_required": S.MARGIN,
        "seed_tokens": g["setup"]["seed_tokens"],
        "seeds": g["seeds"][:S.N_TWIN_SEEDS],
        "twin_values": values,
        "held_out_seeds": g["held_out"],
        "held_out_twin_values": [t["value"] for t in held],
        "held_out_deviations_in_tolerances": [abs(t["value"] - ref) / tol if t["value"] is not None else None for t in held],
        "mpi_procs": S.MPI_PROCS,
        "written": datetime.date.today().isoformat(),
    }
    (g["priv"] / "reference.json").write_text(json.dumps(reference, indent=2) + "\n")
    g["reference"] = reference
    g["fault"] = fault


# ---------------------------------------------------------------------------------------------------------------
def test_layout(g: dict) -> dict:
    problems = []
    try:
        from harness.task import load_task

        t = load_task(g["pub"])
        if t.id != g["id"]:
            problems.append(f"task.json id {t.id!r} is not the folder name")
        if not t.statement or not t.metric_name or not t.metric_units:
            problems.append("task.json lacks a statement, a metric name or units")
        extra = set(g["task"]) - {"id", "statement", "metric", "elements"}
        if extra:
            problems.append(f"task.json has keys the harness does not define: {sorted(extra)}")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"harness loader: {type(exc).__name__}: {exc}")
    for name in ("setup.json", "fault.json", "in.correct.lammps", "reference.json"):
        if not (g["priv"] / name).is_file():
            problems.append(f"private/{g['id']}/{name} is missing")
    kind = g["setup"].get("tolerance_floor")
    prop = g["setup"]["property"]
    if kind not in S.FLOOR_KINDS:
        problems.append(f"setup.json does not name its tolerance_floor (one of {S.FLOOR_KINDS})")
    elif (prop == "potential_energy_per_atom") != (kind == "energy") or (prop == "lattice_constant" and kind != "crystal") \
            or (kind == "crystal" and prop not in ("lattice_constant", "density")):
        problems.append(f"tolerance_floor {kind!r} does not fit the property {prop}")
    if kind == "energy" and not isinstance(g["setup"].get("temperature"), (int, float)):
        problems.append("an energy task needs the statement's temperature in setup.json")
    imports = {a or b for a, b in re.findall(r"^\s*(?:import\s+([A-Za-z_]\w*)|from\s+([A-Za-z_]\w*)[\w.]*\s+import\b)",
                                             g["analyze"] + "\n" + g["twin_analyze"], re.M)}
    allowed = {"numpy", "scipy", "pandas"} | set(sys.stdlib_module_names)
    if imports - allowed:
        problems.append(f"analyze.py imports outside the standard library, numpy, scipy, pandas: {sorted(imports - allowed)}")
    return {"pass": not problems, "problems": problems}


def test_runs(given: list[dict]) -> dict:
    problems = []
    for r in given:
        if r["returncode"] != 0:
            problems.append(f"seed {r['seed']}: exit status {r['returncode']}")
        if r["errors"]:
            problems.append(f"seed {r['seed']}: ERROR in the log: {r['errors'][0][:120]}")
        if r["seconds"] >= S.LAMMPS_TIMEOUT_S:
            problems.append(f"seed {r['seed']}: {r['seconds']} s, over the limit")
        if r["analysis_status"] != "ok":
            problems.append(f"seed {r['seed']}: analyze.py status {r['analysis_status']}")
        elif (r.get("analysis_seconds") or 0) >= S.ANALYSIS_TIMEOUT_S:
            problems.append(f"seed {r['seed']}: analyze.py took {r['analysis_seconds']} s")
    warnings = sorted({w for r in given for w in r["warnings"]})
    return {"pass": not problems, "problems": problems, "max_seconds": max(r["seconds"] for r in given),
            "warnings": warnings}


def test_given(g: dict, given: list[dict]) -> dict:
    ref, tol = g["reference"]["reference"], g["reference"]["tolerance"]
    devs = [abs(r["value"] - ref) / tol if r["value"] is not None else None for r in given]
    problems = []
    if any(d is None for d in devs):
        problems.append("a seed gave no value")
        return {"pass": False, "problems": problems, "deviations_in_tolerances": devs}
    if g["fault"]["control"]:
        # the first value is the script as shipped (its own seed is one of the reference seeds); the others are
        # held-out seeds, which the reference and the tolerance have never seen
        if max(devs) > 1.0:
            problems.append(f"an unbroken task is outside tolerance: largest deviation {max(devs):.2f} tolerances")
        return {"pass": not problems, "problems": problems, "deviations_in_tolerances": devs, "largest": max(devs),
                "seeds": [r["seed"] for r in given], "held_out_seeds": [r["seed"] for r in given[1:]]}
    if min(devs) < S.MARGIN:
        problems.append(f"smallest miss is {min(devs):.2f} tolerances, under the required {S.MARGIN:g}")
    signs = {(r["value"] > ref) for r in given}
    return {"pass": not problems, "problems": problems, "deviations_in_tolerances": devs, "smallest_miss": min(devs),
            "same_side_in_every_seed": len(signs) == 1}


def test_correct(g: dict, twin: list[dict], held: list[dict], variants: list[dict]) -> dict:
    ref, tol = g["reference"]["reference"], g["reference"]["tolerance"]
    problems = []
    vals = [t["value"] for t in twin]
    if any(t["value"] is None or t["returncode"] != 0 or t["errors"] for t in twin + held):
        return {"pass": False, "problems": ["the correct twin failed to run or gave no value for a seed"]}
    # The reference seeds set the tolerance, so they cannot fall outside it (no sample of 8 lies more than 2.5 s
    # from its own mean). They are recorded; the test is on the held-out seeds.
    devs = [abs(v - ref) / tol for v in vals]
    if max(devs) > 1.0:
        problems.append(f"the correct twin is outside tolerance on a reference seed: {max(devs):.2f} tolerances")
    held_devs = [abs(t["value"] - ref) / tol for t in held]
    for t, d in zip(held, held_devs):
        if d > 1.0:
            problems.append(f"the correct twin is outside tolerance on held-out seed {t['seed']}: {d:.2f} tolerances")
    slow = [f"{t.get('name', 'twin')} ({t['seconds']} s)" for t in twin + held + variants if t["seconds"] >= S.LAMMPS_TIMEOUT_S]
    if slow:
        problems.append(f"a correct version runs over the per-run limit of {S.LAMMPS_TIMEOUT_S} s: {', '.join(slow)}")
    mean = statistics.fmean(vals)
    drift = abs(mean - ref) / tol
    if drift > 0.25:
        problems.append(f"the twin's mean {mean!r} is {drift:.2f} tolerances from the stored reference {ref!r}")
    _, sd, tol_now, _ = S.tolerance(vals, g["setup"], g["task"]["metric"]["units"])
    if abs(tol_now - tol) > 0.25 * tol:
        problems.append(f"the tolerance recomputed from these runs ({tol_now!r}) is not the stored one ({tol!r})")
    vout = []
    if len(variants) < 2:
        problems.append(f"only {len(variants)} alternative correct variant(s); two are required")
    for v in variants:
        if v["value"] is None or v["returncode"] != 0 or v["errors"]:
            problems.append(f"variant {v['name']} failed to run or gave no value")
            vout.append({"name": v["name"], "value": None})
            continue
        d = abs(v["value"] - ref) / tol
        vout.append({"name": v["name"], "value": v["value"], "deviation_in_tolerances": d, "seconds": v["seconds"],
                     "what": v["what"]})
        if d > 1.0:
            problems.append(f"variant {v['name']} is outside tolerance: {d:.2f} tolerances")
    return {"pass": not problems, "problems": problems, "twin_deviations_in_tolerances": devs, "twin_mean": mean,
            "twin_seed_std": sd, "tolerance_recomputed": tol_now, "reference_drift_in_tolerances": drift,
            "held_out_seeds": [t["seed"] for t in held], "held_out_values": [t["value"] for t in held],
            "held_out_deviations_in_tolerances": held_devs, "variants": vout,
            "max_seconds": max(t["seconds"] for t in twin + held + variants)}


def test_harness(g: dict, direct_value: float | None, work: Path) -> dict:
    out = work / "harness" / g["id"]
    if out.exists():
        shutil.rmtree(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env[OFFLINE_KEY_ENV] = "unused"      # arm B1 makes no model request; the harness still wants the variable set
    problems = []
    res: dict = {}
    with S.Lock():
        p = subprocess.run([S.PYTHON, "-m", "harness.run_task", "--arm", "B1", "--task", str(g["pub"]), "--out",
                            str(out), "--model", str(OFFLINE_MODEL)], cwd=S.PROJECT, env=env, capture_output=True,
                           text=True)
    res["run_task_exit"] = p.returncode
    try:
        manifest = json.loads((out / "manifest.json").read_text())
        answer = json.loads((out / "final" / "answer.json").read_text())
    except (OSError, json.JSONDecodeError) as exc:
        return {"pass": False, "problems": [f"no manifest or answer: {exc}; stderr: {p.stderr[-400:]}"], **res}
    value = answer["metric"]["value"]
    res.update(exit_status=manifest.get("exit_status"), metric_status=answer.get("metric_status"), value=value,
               direct_value=direct_value, changed=answer.get("changed"),
               kernel_sandbox=(manifest.get("isolation") or {}).get("kernel_sandbox"),
               model_requests=(manifest.get("tokens") or {}).get("requests"),
               lammps_runs=(manifest.get("lammps") or {}).get("runs"),
               run_dir=str(out.relative_to(S.PROJECT)) if out.is_relative_to(S.PROJECT) else str(out))
    if p.returncode != 0 or manifest.get("exit_status") != "completed":
        problems.append(f"run_task exit {p.returncode}, exit_status {manifest.get('exit_status')}")
    if answer.get("metric_status") != "ok":
        problems.append(f"metric_status {answer.get('metric_status')}")
    if answer.get("changed"):
        problems.append("arm B1 changed a file")
    if not close(value, direct_value):
        problems.append(f"harness value {value!r} differs from the direct run {direct_value!r}")
    with S.Lock():
        r = subprocess.run([S.PYTHON, "-m", "harness.rerun", "--run", str(out)], cwd=S.PROJECT, env=env,
                           capture_output=True, text=True)
    try:
        rr = json.loads(r.stdout[r.stdout.index("{"):])
    except ValueError:
        rr = {}
    res.update(rerun_exit=r.returncode, rerun_value=rr.get("rerun"), rerun_seconds=rr.get("lammps_seconds"))
    if r.returncode != 0 or not close(rr.get("rerun"), value):
        problems.append(f"harness.rerun gave {rr.get('rerun')!r} (exit {r.returncode}) against {value!r}")
    return {"pass": not problems, "problems": problems, **res}


def lint_text(name: str, text: str) -> list[str]:
    problems = []
    low = text.lower()
    for w in FORBIDDEN:
        if re.search(rf"(?<![a-z]){re.escape(w)}", low):
            problems.append(f"{name}: contains '{w}'")
    for m in re.finditer(r"(?<![a-z_])errors?\b", low):      # the word itself, not ValueError or a metric name
        if low[max(0, m.start() - 9):m.start()] != "standard ":
            problems.append(f"{name}: contains 'error' outside 'standard error'")
            break
    return problems


def script_comments(script: str) -> list[dict]:
    """The comments of a LAMMPS script: text, line number, and where each sits. `place` is "title" for line 1,
    the first word of the next command for a comment on a line of its own (the kind of block it heads), and
    "inline <command>" for a comment that follows a command on its line."""
    lines = script.splitlines()
    out = []
    for i, raw in enumerate(lines):
        if "#" not in raw:
            continue
        code, text = raw.split("#", 1)
        if code.strip():
            place = "inline " + code.split()[0]
        elif i == 0:
            place = "title"
        else:
            place = next((x.split()[0] for x in lines[i + 1:] if x.strip() and not x.lstrip().startswith("#")), "end")
        if text.strip():
            under = []           # the first words of the commands under a comment on a line of its own, up to the
            if not code.strip():  # next blank line or comment: what the comment describes
                for x in lines[i + 1:]:
                    if not x.strip() or x.lstrip().startswith("#"):
                        break
                    under.append(x.split()[0])
            out.append({"line": i + 1, "text": text.strip(), "place": place, "under": under})
    return out


def python_comments(source: str) -> list[str]:
    """The `#` comments of a Python file (docstrings are not comments)."""
    import io
    import tokenize

    try:
        return [t.string[1:].strip() for t in tokenize.generate_tokens(io.StringIO(source).readline)
                if t.type == tokenize.COMMENT and t.string[1:].strip()]
    except (tokenize.TokenError, SyntaxError):
        return [ln.split("#", 1)[1].strip() for ln in source.splitlines() if "#" in ln]


_SUITE_FORMS: dict = {}


def suite_forms() -> dict:
    """What test 6 compares across every public folder: where comments sit, and which comment heads are written
    with a colon ("production: block averages of ..."). Read once from suite/tasks."""
    if not _SUITE_FORMS:
        places: dict = {}
        heads: dict = {}
        for tid in S.task_ids():
            f = S.TASKS / tid / "in.lammps"
            if not f.is_file():
                continue
            for c in script_comments(f.read_text()):
                places.setdefault(c["place"], set()).add(tid)
                if ": " in c["text"]:
                    heads.setdefault(c["text"].split(": ", 1)[0], set()).add(tid)
        _SUITE_FORMS.update(places=places, heads=heads)
    return _SUITE_FORMS


def lint_forms(g: dict) -> list[str]:
    """Features that could tell one task from another without any physics: the form of the seeds and of the
    comments. Each is compared with every other public folder, or with the task's own twin."""
    problems = []
    forms = suite_forms()
    if (g["pub"] / "task.json").read_text() != json.dumps(g["task"], indent=2) + "\n":
        problems.append("task.json is not laid out as every other task's (json.dumps with indent 2)")
    seeds = S.script_seeds(g["script"])
    for s in seeds:
        if len(s) != SEED_DIGITS:
            problems.append(f"in.lammps: seed {s} has {len(s)} digits; every seed in the suite has {SEED_DIGITS}")
    for x in g["seeds"][1:] + g["held_out"]:
        if len(str(x)) != SEED_DIGITS:
            problems.append(f"setup.json: seed {x} has not {SEED_DIGITS} digits")
    if sorted(seeds) != sorted(g["given_tokens"]):
        problems.append(f"in.lammps: the seeds found by syntax {sorted(seeds)} are not the recorded seed tokens {sorted(g['given_tokens'])}")
    comments = script_comments(g["script"])
    twin_under = {c["text"]: c["under"] for c in script_comments(g["twin_script"])}
    for c in comments:
        # where a comment sits: fine if at least three tasks have a comment before that kind of command, or at
        # least three tasks have a comment with the same head ("production: ..."). A broken task may also carry
        # a comment at a rarer place when its twin has the very same comment (it is then not the fault's doing,
        # and the check on what sits under it follows); an unbroken task may not.
        n = len(forms["places"].get(c["place"], ()))
        same_head = len(forms["heads"].get(c["text"].split(": ", 1)[0], ())) if ": " in c["text"] else 0
        from_twin = not g["fault"]["control"] and c["text"] in twin_under
        if n < MIN_TASKS_PER_COMMENT_PLACE and same_head < MIN_TASKS_PER_COMMENT_PLACE and not from_twin:
            problems.append(f"in.lammps line {c['line']}: a comment at a place ({c['place']}) where only {n} task(s) of the "
                            f"suite have one: '{c['text'][:60]}'")
        # what sits under it: a comment the twin also has must head the same kind of lines in both. The commands
        # under it are compared as bags of first words; each side must find at least half of its own in the other.
        if c["text"] in twin_under:
            a, b = list(c["under"]), list(twin_under[c["text"]])
            shared = sum(min(a.count(w), b.count(w)) for w in set(a))
            if shared < MIN_SHARED_UNDER_COMMENT * len(a) or shared < MIN_SHARED_UNDER_COMMENT * len(b):
                problems.append(f"in.lammps line {c['line']}: the comment '{c['text'][:50]}' heads other lines than in the twin "
                                f"(given: {' '.join(a) or 'nothing'}; twin: {' '.join(b) or 'nothing'})")
        if ": " not in c["text"] and c["text"] in forms["heads"]:
            problems.append(f"in.lammps line {c['line']}: the bare comment '{c['text']}'; other tasks write '{c['text']}: ...'")
    # a broken task must not carry a comment its twin does not have, apart from those recorded as stating what the
    # given code computes (setup.json, "given_only_comments")
    recorded = set(g["setup"].get("given_only_comments", []))
    twin_comments = {c["text"] for c in script_comments(g["twin_script"])} | set(python_comments(g["twin_analyze"]))
    own = [c["text"] for c in comments] + python_comments(g["analyze"])
    extra = [c for c in own if c not in twin_comments]
    for c in extra:
        if c not in recorded:
            problems.append(f"a comment that the correct twin does not have: '{c[:70]}'")
    for c in sorted(recorded - set(extra)):
        problems.append(f"setup.json records a given-only comment that is not in the public files: '{c[:70]}'")
    return problems


def test_lint(g: dict) -> dict:
    problems = lint_forms(g)
    fault = g["fault"]
    names = {p.name for p in g["pub"].iterdir() if p.name != ".DS_Store"}
    if any(p.is_dir() for p in g["pub"].iterdir()):
        problems.append("the public folder has a subfolder")
    for n in sorted(names - PUBLIC_NAMES):
        if not (S.POTENTIALS / n).is_file():
            problems.append(f"public file {n} is neither a task file nor a potential file shipped with LAMMPS")
        elif (S.POTENTIALS / n).read_bytes() != (g["pub"] / n).read_bytes():
            problems.append(f"public potential file {n} differs from the one shipped with LAMMPS")
        elif n not in g["script"]:
            problems.append(f"public file {n} is not used by the script")
    if not re.fullmatch(r"t\d\d", g["id"]):
        problems.append("the task id is not of the neutral form tNN")
    problems += lint_text("task.json", g["task"]["statement"])
    problems += lint_text("in.lammps", g["script"])
    problems += lint_text("analyze.py", g["analyze"])
    script_same = g["script"] == g["twin_script"]
    analyze_same = g["analyze"] == g["twin_analyze"]
    where = set(fault.get("fault_location") or [])
    if fault["control"]:
        if not (script_same and analyze_same):
            problems.append("an unbroken task differs from its twin")
        if g["has_correct_analyze"]:
            problems.append("an unbroken task has a separate analyze.correct.py")
        if fault["family"] != "none" or where:
            problems.append("an unbroken task records a family or a location")
    else:
        differs = {n for n, same in (("in.lammps", script_same), ("analyze.py", analyze_same)) if not same}
        if not differs:
            problems.append("a broken task is identical to its twin")
        if differs != where:
            problems.append(f"the files that differ from the twin {sorted(differs)} are not the recorded location {sorted(where)}")
        if fault["family"] not in S.FAMILIES:
            problems.append(f"unknown family {fault['family']!r}")
        if fault.get("tier") not in S.TIERS:
            problems.append(f"unknown tier {fault.get('tier')!r}")
        if fault["family"] not in (fault.get("accepted_families") or []):
            problems.append("accepted_families does not include the family")
        diffs = []
        if not script_same:
            diffs.append(S.unified_diff(g["script"], g["twin_script"], "in.lammps (given)", "in.lammps (correct)"))
        if not analyze_same:
            diffs.append(S.unified_diff(g["analyze"], g["twin_analyze"], "analyze.py (given)", "analyze.py (correct)"))
        if (fault.get("fixing_diff") or "") != "".join(diffs):
            problems.append("the recorded fixing diff is not the diff between the public files and the twin")
        changed = sum(1 for ln in "".join(diffs).splitlines()
                      if ln[:1] in "+-" and not ln.startswith(("+++", "---")) and ln[1:].strip())
        if changed > 12:
            problems.append(f"the fixing diff touches {changed} lines; a fault must be fixable by a small edit")
    return {"pass": not problems, "problems": problems}


def test_provenance(g: dict) -> dict:
    fault = g["fault"]
    if fault["control"]:
        return {"pass": True, "problems": [], "sources": []}
    problems, sources, strong = [], [], 0
    for p in fault.get("provenance") or []:
        entry = {"source": p["source"], "claims": p.get("claims", []), "verdicts": {}}
        if p.get("check_file"):
            f = S.PRIVATE / p["check_file"]
            if not f.is_file():
                problems.append(f"check file {p['check_file']} is missing")
                continue
            verdicts = claim_verdicts(json.loads(f.read_text()))
            for c in p.get("claims", []):
                v = verdicts.get(c)
                entry["verdicts"][c] = v
                if v is None:
                    problems.append(f"claim {c} is not in {p['check_file']}")
                elif v in ("confirmed", "found"):
                    strong += 1
        sources.append(entry)
    if not sources:
        problems.append("no provenance")
    elif strong == 0:
        problems.append("no cited claim has a recorded check with verdict 'confirmed' or 'found'")
    return {"pass": not problems, "problems": problems, "sources": sources, "confirmed_claims": strong}


def claim_verdicts(check: dict) -> dict:
    """claim id -> verdict, from one of the provenance check files. A page or item with several sub-claims is
    'confirmed' only if all are; otherwise the weakest verdict is reported."""
    order = ["not_checked", "not_found", "weak", "partly", "found", "confirmed"]
    out: dict = {}

    def weakest(vs):
        vs = [v for v in vs if v]
        return min(vs, key=lambda v: order.index(v) if v in order else 0) if vs else None

    for src in check.get("sources", []):
        for c in src.get("claims", []):
            out[c["id"]] = c.get("verdict")
    for page in check.get("pages", []):
        out[page["id"]] = weakest([c.get("verdict") for c in page.get("claims", [])])
        for i, c in enumerate(page.get("claims", []), 1):      # one sub-claim of a page: "L3.1"
            out[f"{page['id']}.{i}"] = c.get("verdict")
    for item in check.get("items", []):
        out[item["id"]] = item.get("verdict")
    return out


# ---------------------------------------------------------------------------------------------------------------
def validate_task(task_id: str, runner: S.Runner, work: Path, args) -> dict:
    t0 = time.time()
    g = gather(task_id)
    if args.write_reference:
        write_reference(g, runner)
    result = {"task_id": task_id, "kind": "unbroken" if g["fault"]["control"] else "broken", "tests": {}}
    tests = result["tests"]
    tests["1_layout"] = test_layout(g)
    if g["reference"] is None:
        tests["1_layout"]["pass"] = False
        result["pass"] = False
        return result
    # a broken task: its own seed and four more. An unbroken task is its own twin, so its own seed and the
    # reference seeds prove nothing; it is run as shipped and with the held-out seeds.
    given_seeds = [g["seeds"][0]] + g["held_out"] if g["fault"]["control"] else g["seeds"][:S.N_GIVEN_SEEDS]
    given = run_values(g, runner, g["script"], g["analyze"], given_seeds, g["given_tokens"])
    tests["2_runs"] = test_runs(given)
    tests["3_given"] = test_given(g, given)
    twin = run_values(g, runner, g["twin_script"], g["twin_analyze"], g["seeds"][:S.N_TWIN_SEEDS])
    held = run_values(g, runner, g["twin_script"], g["twin_analyze"], g["held_out"])
    variants = []
    for v in g["setup"].get("variants", []):
        script = (g["priv"] / v["script"]).read_text()
        analyze = (g["priv"] / v["analyze"]).read_text() if v.get("analyze") else g["twin_analyze"]
        r = runner.case(script, analyze, g["support"], g["task"]["metric"]["name"])
        variants.append({"name": v["name"], "what": v.get("what", ""), "value": r["value"],
                         "returncode": r["returncode"], "errors": r["errors"], "seconds": r["seconds"]})
    tests["4_correct"] = test_correct(g, twin, held, variants)
    if args.skip_harness:
        tests["5_harness"] = {"pass": None, "problems": ["skipped (--skip-harness)"]}
    else:
        tests["5_harness"] = test_harness(g, given[0]["value"], work)
    tests["6_lint"] = test_lint(g)
    tests["7_provenance"] = test_provenance(g)
    result["values"] = {"reference": g["reference"]["reference"], "tolerance": g["reference"]["tolerance"],
                        "seed_std": g["reference"]["seed_std"], "units": g["reference"]["units"],
                        "tolerance_set_by": g["reference"].get("tolerance_set_by"),
                        "given": [r["value"] for r in given], "given_seeds": given_seeds,
                        "twin": [r["value"] for r in twin], "twin_held_out": [r["value"] for r in held]}
    result["pass"] = all(t["pass"] is True for t in tests.values()) if not args.skip_harness else \
        all(t["pass"] is True for k, t in tests.items() if k != "5_harness")
    result["seconds"] = round(time.time() - t0, 1)
    if args.write_reference:           # keep the measured values beside the reference, for the record
        ref = g["reference"]
        ref.update(given_seeds=given_seeds, given_values=[r["value"] for r in given],
                   given_deviations_in_tolerances=tests["3_given"].get("deviations_in_tolerances"),
                   variants=tests["4_correct"].get("variants"),
                   seconds={"twin_max": tests["4_correct"].get("max_seconds"), "given_max": tests["2_runs"]["max_seconds"]},
                   given_warnings=tests["2_runs"]["warnings"])
        (g["priv"] / "reference.json").write_text(json.dumps(ref, indent=2) + "\n")
    return result


def versions() -> dict:
    out = {}
    try:
        p = subprocess.run([S.LMP, "-h"], capture_output=True, text=True, env=S.lammps_env())
        m = re.search(r"LAMMPS \(([^)]*)\)|Large-scale Atomic/Molecular Massively Parallel Simulator - ([^\n]*)", p.stdout)
        out["lammps"] = (m.group(1) or m.group(2)).strip() if m else None
    except OSError:
        out["lammps"] = None
    try:
        out["git_commit"] = subprocess.run(["git", "rev-parse", "HEAD"], cwd=S.PROJECT, capture_output=True,
                                           text=True).stdout.strip()
        out["suite_dirty"] = bool(subprocess.run(["git", "status", "--porcelain", "--", "suite"], cwd=S.PROJECT,
                                                 capture_output=True, text=True).stdout.strip())
    except OSError:
        pass
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--task", action="append", help="validate only this task (may be repeated)")
    ap.add_argument("--write-reference", action="store_true", help="(suite builder) compute and write reference.json")
    ap.add_argument("--skip-harness", action="store_true", help="skip test 5 (the task then cannot pass overall)")
    ap.add_argument("--work", default=str(S.SUITE / "_work" / "validate"), help="working directory (emptied first)")
    ap.add_argument("--reuse", action="store_true", help="keep finished simulations in the working directory")
    ap.add_argument("--report", help="where to write the report (default: suite/private/validation_report.json "
                                     "for a full run, none for --task)")
    args = ap.parse_args(argv)
    work = Path(args.work).resolve()
    if work.exists() and not args.reuse:
        shutil.rmtree(work)
    runner = S.Runner(work / "sims")
    ids = args.task or S.task_ids()
    t0 = time.time()
    results = []
    for tid in ids:
        r = validate_task(tid, runner, work, args)
        results.append(r)
        failed = [k for k, t in r["tests"].items() if t["pass"] is False]
        print(f"{tid}  {'PASS' if r['pass'] else 'FAIL'}  {r['kind']:8s} {r.get('seconds', 0):7.1f} s"
              + (f"  failed: {', '.join(failed)}" if failed else ""), flush=True)
        for k in failed:
            for prob in r["tests"][k]["problems"]:
                print(f"      {k}: {prob}", flush=True)
    report = {
        "written": datetime.datetime.now().isoformat(timespec="seconds"),
        "command": "python suite/validate.py " + " ".join(sys.argv[1:]),
        "tolerance_rule": S.TOLERANCE_RULE, "margin_required": S.MARGIN,
        "settings": {"mpi_procs": S.MPI_PROCS, "lammps_timeout_s": S.LAMMPS_TIMEOUT_S,
                     "analysis_timeout_s": S.ANALYSIS_TIMEOUT_S, "twin_seeds": S.N_TWIN_SEEDS,
                     "given_seeds": S.N_GIVEN_SEEDS, "held_out_seeds": S.N_HELD_OUT_SEEDS},
        "comment_places": {k: len(v) for k, v in sorted(suite_forms()["places"].items())},
        "versions": versions(),
        "wall_seconds": round(time.time() - t0, 1), "lammps_runs": runner.lammps_runs,
        "lammps_seconds": round(runner.lammps_seconds, 1),
        "tasks": len(results), "passed": sum(1 for r in results if r["pass"]),
        "all_pass": all(r["pass"] for r in results) and bool(results),
        "results": results,
    }
    target = args.report or (None if args.task else str(S.PRIVATE / "validation_report.json"))
    if target:
        Path(target).write_text(json.dumps(report, indent=2) + "\n")
        print(f"report: {target}")
    print(f"{report['passed']}/{report['tasks']} tasks pass; {runner.lammps_runs} LAMMPS runs, "
          f"{report['lammps_seconds']} s of LAMMPS, {report['wall_seconds']} s in all")
    return 0 if report["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
