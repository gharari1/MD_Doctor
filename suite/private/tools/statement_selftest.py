#!/usr/bin/env python3
"""Self-test of the `statement_quantity_changed` flag of suite/score.py on the suite's own correct scripts.

    ~/miniconda3/envs/mddr/bin/python suite/private/tools/statement_selftest.py

For every task, the given script, the correct twin and the two alternative correct variants are each run up to
their last `run` command (suitelib.instrument) and their state at every run is read from the log
(suitelib.parse_states, state_values). A correct version never changes what the statement fixes in a run that a
reported number can come from, so the comparison with the yardstick score.py uses (the given script, with the
twin's values for the quantities listed under `compare_with_twin`)
(suitelib.compare_state, the quantities of suite/private/statement_fixes.json) must find no difference for any of
them. Every version's log must also hold its whole run and the echo of every command (suitelib.log_is_whole,
echo_is_whole), or it counts as "no state", as in score.py. For a task with `compare_with_twin` quantities the given script itself must be flagged for exactly those:
that is the fault. The result also lists, per task, the fixed quantities the flag cannot compare. These are the suite's own
files, so they are run directly, not through the harness's sandbox as score.py runs submitted files.
Results: suite/private/statement_selftest.json. Exit 0 if no correct version is flagged.
"""
import json
import sys
from pathlib import Path

SUITE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SUITE))
import suitelib as S  # noqa: E402


def state(runner: S.Runner, script: str, support: dict) -> dict | None:
    instrumented = S.instrument(script)
    if instrumented is None:
        return None
    d, info = runner.simulate(instrumented, support)
    log = d / "log.lammps"
    text = log.read_text(errors="replace") if log.is_file() else ""
    if info["returncode"] == 0 and not (S.log_is_whole(text) and S.echo_is_whole(text)):
        return None            # as in score.py: a log that does not hold the whole run and its echo gives no state
    states = S.parse_states(text)
    return S.state_values(states) if states else None


def main() -> int:
    record = json.loads((S.PRIVATE / "statement_fixes.json").read_text())
    fixes, with_twin = record["tasks"], record.get("compare_with_twin", {})
    runner = S.Runner(S.SUITE / "_work" / "statement_selftest")
    rows, ok_all = [], True
    for tid in S.task_ids():
        pub, priv = S.TASKS / tid, S.PRIVATE / tid
        support = S.support_files(pub)
        setup = json.loads((priv / "setup.json").read_text())
        given = state(runner, (pub / "in.lammps").read_text(), support)
        versions = {"twin": (priv / "in.correct.lammps").read_text()}
        versions.update({v["name"]: (priv / v["script"]).read_text() for v in setup.get("variants", [])})
        row = {"task_id": tid, "fixed_by_statement": fixes[tid], "given": given, "versions": {},
               "compared_with_twin": with_twin.get(tid, [])}
        flagged = []
        raw_given = given
        if given is not None and with_twin.get(tid):
            twin_state = state(runner, versions["twin"], support)
            given = {**given, **{q: twin_state[q] for q in with_twin[tid]}} if twin_state else None
            caught = sorted(d["quantity"] for d in S.compare_state(given, raw_given, fixes[tid])["differs"]) if given else None
            row["given_script_flagged_for"] = caught
            if caught != sorted(with_twin[tid]):
                flagged.append(f"given script: flagged for {caught}, expected {sorted(with_twin[tid])}")
        for name, script in versions.items():
            st = state(runner, script, support)
            if given is None or st is None:
                row["versions"][name] = {"state": st, "differs": None}
                flagged.append(f"{name}: no state")
                continue
            cmp = S.compare_state(given, st, fixes[tid])
            row["versions"][name] = {"state": st, "differs": cmp["differs"], "not_covered": cmp["not_covered"]}
            if cmp["differs"]:
                flagged.append(f"{name}: {[d['quantity'] for d in cmp['differs']]}")
        own = S.compare_state(given, given, fixes[tid]) if given else {"not_covered": fixes[tid]}
        row["not_covered_in_given"] = own["not_covered"]
        row["ok"] = not flagged
        ok_all &= row["ok"]
        rows.append(row)
        print(f"{'ok  ' if row['ok'] else 'FAIL'} {tid}  fixed: {', '.join(fixes[tid]):55s} not covered: {', '.join(own['not_covered']) or '-'}"
              + (f"   FLAGGED {flagged}" if flagged else ""), flush=True)
    (S.PRIVATE / "statement_selftest.json").write_text(json.dumps({"all_ok": ok_all, "lammps_runs": runner.lammps_runs,
                                                                  "tasks": rows}, indent=2) + "\n")
    print("all ok" if ok_all else "A CORRECT VERSION IS FLAGGED", "->", S.PRIVATE / "statement_selftest.json")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
