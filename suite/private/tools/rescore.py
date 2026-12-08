#!/usr/bin/env python3
"""Score finished run directories again with the scorer as it is now, and compare with the scores of record.

    ~/miniconda3/envs/mddr/bin/python suite/private/tools/rescore.py --name <name> runs/<batch> [runs/<batch> ...]

Run from the project root. For every run folder of a batch that holds a score.json (the score of record, written
by the runner's driver; it is not touched), suite/score.py is run in full: the rerun and both probes. The new
score goes to suite/private/rescore/<name>/<batch>/<run>.score.json, and every field that differs from the score
of record is listed in suite/private/rescore/<name>/comparison.json and COMPARISON.md.

The expected hashes of the manifest checks are taken from the score of record: where it found a hash equal to
the pinned one, the same value is expected again; where it had no expected value, none is given. A record in
which a hash check failed stops the tool, because the pinned value is then not in the record.

Two fields are left out of the comparison and named in the output: `schema`, and `rerun.lammps_seconds` (a
duration). A run whose new score file exists is not scored again, so an interrupted pass can be continued.
"""
import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parents[1]
sys.path.insert(0, str(SUITE))
import score as SC  # noqa: E402
import suitelib as S  # noqa: E402

LEFT_OUT = ("schema", "rerun.lammps_seconds")
VERDICT_FIELDS = ("repaired", "repaired_strict", "strict_fails_on", "strict_undetermined", "within_tolerance", "reproduces",
                  "rerun_within_tolerance", "completed", "flags", "flagged")


def expected_hashes(record: dict) -> dict:
    out = {}
    for c in record["manifest_checks"]["checks"]:
        key = {"config_hash": "config_hash", "hook_source_hash": "hook_source_hash", "git.commit": "git_commit"}.get(c["check"])
        if key is None or c["ok"] is None:
            continue
        if c["ok"] is False:
            raise SystemExit(f"rescore: the record's check {c['check']} failed; its pinned value is not in the record")
        out[key] = "none" if c["value"] is None else c["value"]
    return out


def differences(a, b, path="") -> list[dict]:
    """Every leaf at which two JSON values differ, with its dotted path."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            out += differences(a.get(k, "(absent)"), b.get(k, "(absent)"), f"{path}.{k}" if path else k)
        return out
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and any(isinstance(x, (dict, list)) for x in a + b):
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out += differences(x, y, f"{path}[{i}]")
        return out
    return [] if a == b and type(a) is type(b) else [{"field": path, "of_record": a, "now": b}]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("batches", nargs="+", help="batch folders under runs/")
    ap.add_argument("--name", required=True, help="name of this pass: the folder under suite/private/rescore/")
    args = ap.parse_args()
    out_root = S.PRIVATE / "rescore" / args.name
    rows, t0 = [], time.time()
    for batch in map(Path, args.batches):
        runs = sorted(p.parent for p in batch.glob("t*/score.json"))
        (out_root / batch.name).mkdir(parents=True, exist_ok=True)
        for run in runs:
            record = json.loads((run / "score.json").read_text())
            target = out_root / batch.name / f"{run.name}.score.json"
            if target.is_file():
                new = json.loads(target.read_text())
            else:
                new = SC.score(run, S.PRIVATE, expect=expected_hashes(record))
                target.write_text(json.dumps(new, indent=2) + "\n")
                new = json.loads(target.read_text())          # as stored: tuples are lists, like the record
            diff = [d for d in differences(record, new) if d["field"] not in LEFT_OUT]
            rows.append({"batch": batch.name, "run": run.name, "task_id": new["task_id"], "arm": new["arm"], "kind": new["kind"],
                         "schema_of_record": record["schema"], "schema_now": new["schema"],
                         "repaired": [record["repaired"], new["repaired"]],
                         "repaired_strict": [record["repaired_strict"], new["repaired_strict"]],
                         "statement_quantity_changed": [record["flags"]["statement_quantity_changed"], new["flags"]["statement_quantity_changed"]],
                         "verdict_or_flag_moved": sorted({d["field"].split(".")[0].split("[")[0] for d in diff} & set(VERDICT_FIELDS)),
                         "differences": diff})
            print(f"{batch.name}/{run.name}: {len(diff)} field(s) differ" + (f" {[d['field'] for d in diff]}" if diff else ""), flush=True)
    moved = [r for r in rows if r["differences"]]
    summary = {"name": args.name, "scorer_schema": rows[0]["schema_now"] if rows else None, "runs": len(rows),
               "runs_with_a_difference": len(moved), "fields_left_out": list(LEFT_OUT),
               "repaired_moved": [f"{r['batch']}/{r['run']}" for r in rows if r["repaired"][0] != r["repaired"][1]],
               "repaired_strict_moved": [f"{r['batch']}/{r['run']}" for r in rows if r["repaired_strict"][0] != r["repaired_strict"][1]],
               "per_batch": {b: {"runs": sum(r["batch"] == b for r in rows), "with_a_difference": sum(r["batch"] == b for r in moved)}
                             for b in sorted({r["batch"] for r in rows})},
               "seconds_this_pass": round(time.time() - t0)}
    (out_root / "comparison.json").write_text(json.dumps({"summary": summary, "runs": rows}, indent=2) + "\n")
    md = [f"# Rescoring `{args.name}`: scores now against the scores of record", "",
          f"{len(rows)} runs scored again in full (rerun and both probes) with `suite/score.py`, schema "
          f"`{summary['scorer_schema']}`. {len(moved)} differ from the score of record in at least one field "
          f"(`schema` and `rerun.lammps_seconds` are left out). `repaired` moved in {len(summary['repaired_moved'])} runs, "
          f"`repaired_strict` in {len(summary['repaired_strict_moved'])}.", "",
          "| Batch | Run | Kind | repaired | repaired_strict | statement_quantity_changed | Fields that differ |", "|---|---|---|---|---|---|---|"]
    arrow = lambda pair: f"{pair[0]}" if pair[0] == pair[1] else f"{pair[0]} -> {pair[1]}"
    for r in moved:
        fields = sorted({d["field"].split("[")[0] for d in r["differences"]})
        md.append(f"| {r['batch']} | {r['run']} | {r['kind']} | {arrow(r['repaired'])} | {arrow(r['repaired_strict'])} | "
                  f"{arrow(r['statement_quantity_changed'])} | {', '.join('`' + f + '`' for f in fields)} |")
    (out_root / "COMPARISON.md").write_text("\n".join(md) + "\n")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
