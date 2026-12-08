"""Score a reproduction batch (inside the scorer container: no network, suite/private and harness/toy/private
mounted read-only), then summarize it.

    python score_batch.py --batch-dir /out/<batch> [--rescore] [--allow-changed-private]

1. The mounted private halves are checked against reference/private_manifest.sha256 (our committed files, by
   sha256). A missing or changed file stops the scoring unless --allow-changed-private, and is recorded.
2. Every run folder of the batch with a manifest.json and no score.json (all of them with --rescore) is scored with
   suite/score.py, our scorer, unchanged: --expect-config-hash is the batch's pin (_driver/pins.txt, first line) and
   --expect-hook-hash the run's own pin (_meta/<run>.json); the toy task is scored against harness/toy/private.
   The scorer reruns the final files once (rule 2 of a repair); in the container that rerun has no kernel sandbox,
   like the run itself.
3. summarize.py writes SUMMARY.md and summary.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

PROJECT = Path(os.environ.get("MDDR_PROJECT", "/opt/mddr/project"))
REPRO = Path(__file__).resolve().parent.parent
PY = sys.executable


def check_private(allow: bool) -> dict:
    manifest = (REPRO / "reference" / "private_manifest.sha256").read_text().splitlines()
    missing, changed = [], []
    for line in manifest:
        want, rel = line.split("  ", 1)
        p = PROJECT / rel
        if not p.is_file():
            missing.append(rel)
        elif hashlib.sha256(p.read_bytes()).hexdigest() != want:
            changed.append(rel)
    res = {"files": len(manifest), "missing": missing, "changed": changed, "ok": not missing and not changed,
           "allowed_anyway": bool(allow and (missing or changed))}
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--batch-dir", required=True)
    ap.add_argument("--rescore", action="store_true")
    ap.add_argument("--allow-changed-private", action="store_true")
    a = ap.parse_args(argv)
    bd = Path(a.batch_dir)
    d, m = bd / "_driver", bd / "_meta"
    priv = check_private(a.allow_changed_private)
    (d / "private_check.json").write_text(json.dumps(priv, indent=2) + "\n")
    if not priv["ok"]:
        print(f"score: the mounted private files differ from ours: {len(priv['missing'])} missing, "
              f"{len(priv['changed'])} changed (first: {(priv['missing'] + priv['changed'])[:3]})")
        if not a.allow_changed_private:
            print("score: not scoring (--allow-changed-private scores anyway and records it)")
            return 2
    if not (d / "pins.txt").is_file():
        print("score: no pins.txt in _driver/: the batch never started a run, so there is nothing to score")
        return 3
    pins = (d / "pins.txt").read_text().splitlines()
    h_config = re.search(r"H_CONFIG=([0-9a-f]{64})", pins[0]).group(1)
    scored = failed = 0
    for meta_path in sorted(m.glob("*.json")):
        if meta_path.name.endswith((".score.json",)):
            continue
        meta = json.loads(meta_path.read_text())
        out = Path(meta["out"])
        if not (out / "manifest.json").is_file():
            continue
        if (out / "score.json").is_file() and not a.rescore:
            continue
        cmd = [PY, "suite/score.py", "--run", str(out), "--expect-config-hash", h_config,
               "--expect-hook-hash", meta["hook_hash"], "--out", str(out / "score.json")]
        if meta.get("kind") == "toy":
            cmd += ["--private", "harness/toy/private"]
        t0 = time.time()
        with open(m / f"{meta['run']}.score.stderr", "w") as err:
            r = subprocess.run(cmd, cwd=PROJECT, stdout=subprocess.DEVNULL, stderr=err)
        meta.update({"score_rc": r.returncode, "score_seconds": round(time.time() - t0, 1), "scored_at": time.time()})
        meta_path.write_text(json.dumps(meta, indent=2) + "\n")
        print(f"score: {meta['run']} rc={r.returncode} ({meta['score_seconds']} s)", flush=True)
        scored += 1
        failed += r.returncode != 0
    print(f"score: {scored} run(s) scored, {failed} with a non-zero exit")
    return subprocess.run([PY, str(REPRO / "container" / "summarize.py"), "--batch-dir", str(bd)]).returncode


if __name__ == "__main__":
    sys.exit(main())
