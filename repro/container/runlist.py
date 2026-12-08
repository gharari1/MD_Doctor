"""The run list of a reproduction batch, built from suite/split.json (adapted from runs/_prepared_*/_driver/runlist.py).

    python runlist.py --kind devpilot --arms B0,B1,D1,D2 --out runlist.txt
    python runlist.py --kind test --arms B0,B1,D1,D2 --out runlist.txt
    python runlist.py --kind toy --arms B0,B1,D1,D2 --out runlist.txt
    python runlist.py --kind task --task t05 --arms D1,D2 --seed 0 --out runlist.txt

The arms are the kit's: Baseline (B0), Full LLM check (B1, arm RVLC), MD Doctor (D1, RVG1), MD Doctor 2 (D2,
RVD2). Our batches of record ran each rewrite-first arm in its own folder, one seed per folder (B0 in two); the
kit runs them side by side in the same task order.

Lines are "block task arm seed", as in our batches:
- devpilot: the 14 dev tasks in split order (dev.broken, then dev.controls), each arm with seed 0;
- test: blocks 0, 1, 2 = seeds 0, 1, 2; in each, the 28 test tasks in split order (test.broken, then test.controls),
  each arm;
- the order of the arms turns by one at each task (with two arms: the first arm first at even task positions, as our
  lists did), so a stop leaves the arms within one task of each other.
An existing list is kept only if it equals the one built now (a resumed batch keeps its list).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

PROJECT = Path(os.environ.get("MDDR_PROJECT", "/opt/mddr/project"))
ARMS = ("B0", "B1", "D1", "D2")


def fail(msg: str):
    print(f"runlist: {msg}", file=sys.stderr)
    sys.exit(1)


def split() -> dict:
    s = json.loads((PROJECT / "suite" / "split.json").read_text())
    if s.get("schema") != "mddr.split/1" or s.get("frozen") is not True or (s.get("freeze") or {}).get("commit") != "a57959b":
        fail("suite/split.json is not the frozen split of a57959b")
    return s


def turn(arms: list[str], i: int) -> list[str]:
    k = i % len(arms)
    return arms[k:] + arms[:k]


def build(kind: str, arms: list[str], task: str | None = None, seed: int = 0) -> tuple[str, list[str]]:
    if kind == "toy":
        return "toy task, seed 0", [f"0 toy_lj_temperature {a} 0" for a in arms]
    if kind == "task":
        if not task or not (PROJECT / "suite" / "tasks" / task / "task.json").is_file():
            fail(f"no task {task!r} in suite/tasks")
        return f"one task, seed {seed}", [f"0 {task} {a} {seed}" for a in arms]
    s = split()
    if kind == "devpilot":
        ids = list(s["dev"]["broken"]) + list(s["dev"]["controls"])
        if len(set(ids)) != 14:
            fail("the split does not have 14 dev tasks")
        return ("dev pilot: dev.broken then dev.controls, seed 0",
                [f"0 {t} {a} 0" for i, t in enumerate(ids) for a in turn(arms, i)])
    ids = list(s["test"]["broken"]) + list(s["test"]["controls"])
    if (len(s["test"]["broken"]), len(s["test"]["controls"])) != (22, 6):
        fail("the split does not have 22 broken and 6 control test tasks")
    lines = []
    for blk in (0, 1, 2):
        for i, t in enumerate(ids):
            lines += [f"{blk} {t} {a} {blk}" for a in turn(arms, i)]
    return "test batch: test.broken then test.controls, blocks 0-2 = seeds 0-2", lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kind", choices=["toy", "task", "devpilot", "test"], required=True)
    ap.add_argument("--arms", required=True)
    ap.add_argument("--task")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    arms = [x for x in a.arms.split(",") if x]
    if not arms or any(x not in ARMS for x in arms) or len(set(arms)) != len(arms):
        fail(f"arms must be distinct names from {', '.join(ARMS)}")
    what, lines = build(a.kind, arms, a.task, a.seed)
    text = f"# block task arm seed  ({what}; arms {','.join(arms)}; built by repro/container/runlist.py)\n" + "\n".join(lines) + "\n"
    out = Path(a.out)
    if out.exists() and out.read_text() != text:
        fail(f"{out} exists and differs from the list built now (a batch folder keeps its list; use a new --out)")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    print(f"runlist: {len(lines)} runs ({a.kind}) written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
