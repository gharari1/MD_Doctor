"""Summarize a scored reproduction batch: <batch>/summary.json and <batch>/SUMMARY.md (a short version of our
runs/_prepared_*/_driver/summarize.py, reading the same score.json fields).

    python summarize.py --batch-dir /out/<batch>

Counting follows PLAN.md section 2, "Runs that do not complete": a run that ends because of what the agent did
(LAMMPS failed, the task timed out, a budget ran out, the agent or hook raised) is counted and is not repaired; a run
that ends for a reason outside the arm is listed as not counted: a model failure (the run's manifest says
model_failure), a run the watchdog stopped, a run that was not scored, or a failed integrity check other than the
known differences of the container configuration below. Only the last attempt of a slot (task, arm, seed) that is
counted is pooled; a lost run's rerun takes its place, as in our batches.

Known differences of the container configuration (listed, never counted against a run): the run had no kernel
sandbox (isolation.kernel_sandbox false; the scorer's kernel_sandbox_off flag), so the event log is not made
append-only by the kernel (records.events_append_only false: Linux has no chflags), and the image has no git
history (git.commit not recorded). The container's own isolation is described in repro/README.md.
"""
from __future__ import annotations

import argparse
import json
import platform
import sys
from pathlib import Path

KNOWN_DIFFERENCES = {
    "isolation.kernel_sandbox": "no macOS kernel sandbox in a container (the two-container layout isolates the run instead)",
    "records.events_append_only": "Linux has no chflags(uappnd); the event log is not append-only by the kernel",
    "git.commit": "the image holds no git history; the code is identified by its hashes",
    "git.dirty_harness_or_src": "no git in the image",
}
KNOWN_FLAGS = {"kernel_sandbox_off"}


def load(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def one_run(meta: dict) -> dict:
    out = Path(meta["out"])
    man = load(out / "manifest.json") or {}
    sc = load(out / "score.json") or {}
    failed = [c for c in ((sc.get("manifest_checks") or {}).get("failed") or [])]
    failed_names = [c if isinstance(c, str) else c.get("check") for c in failed]
    integrity = [c for c in failed_names if c not in KNOWN_DIFFERENCES]
    reasons = []
    if meta.get("model_failure_class") not in (None, "none"):
        reasons.append(f"model failure (outside the arm): status {(meta.get('model_failure') or {}).get('status')}")
    if meta.get("hung"):
        reasons.append("stopped by the watchdog")
    if not sc:
        reasons.append("not scored" if (out / "manifest.json").is_file() else "no manifest (the run did not start or crashed)")
    if integrity:
        reasons.append("integrity check failed: " + ", ".join(integrity))
    tokens = man.get("tokens") or {}
    diag = sc.get("diagnosis") or {}
    kind = sc.get("kind") or meta.get("task_kind")
    return {
        "run": meta["run"], "slot": f"{meta['task']}__{meta['arm']}__s{meta['seed']}", "rerun_of": meta.get("rerun_of"),
        "task": meta["task"], "arm": meta["arm"], "seed": meta["seed"], "block": meta.get("block"), "kind": kind,
        "exit_status": man.get("exit_status"), "hung": meta.get("hung"), "rc": meta.get("rc"),
        "model_failure_class": meta.get("model_failure_class"),
        "repaired": sc.get("within_tolerance") if kind == "broken" else None, "value": sc.get("value"),
        "deviation_in_tolerances": sc.get("deviation_in_tolerances"), "tolerance": sc.get("tolerance"),
        "declared_broken": diag.get("declared_broken"), "diagnosis_match_lenient": diag.get("match_lenient"),
        "control_outside_tolerance": (sc.get("within_tolerance") is False) if kind == "unbroken" else None,
        "flags": [f for f in (sc.get("flagged") or []) if f not in KNOWN_FLAGS],
        "known_differences": [c for c in failed_names if c in KNOWN_DIFFERENCES],
        "integrity_failed": integrity, "not_counted_because": reasons, "counted": not reasons,
        "tokens_input": tokens.get("input_tokens"), "tokens_output": tokens.get("output_tokens"),
        "usd": (sc.get("cost") or {}).get("usd"), "wall_seconds": man.get("wall_seconds"),
        "config_hash": man.get("config_hash"), "hook_source_hash": man.get("hook_source_hash"),
        "versions": {k: (man.get("versions") or {}).get(k) for k in ("ursa-ai", "lammps", "potentials_sha256", "python",
                                                                     "langchain-core", "langchain-openai", "langgraph")},
    }


def summarize(bd: Path) -> dict:
    metas = [load(p) for p in sorted((bd / "_meta").glob("*.json"))]
    runs = [one_run(m) for m in metas if isinstance(m, dict) and "run" in m]
    pooled: dict = {}
    for r in sorted(runs, key=lambda r: (r["slot"], r["run"])):
        if r["counted"]:
            pooled[r["slot"]] = r
    for r in runs:
        r["pooled"] = pooled.get(r["slot"]) is r
    arms: dict = {}
    for r in pooled.values():
        a = arms.setdefault(r["arm"], {"broken_repaired": 0, "broken_counted": 0,
                                       "controls_declared_broken": 0, "controls_outside_tolerance": 0,
                                       "controls_counted": 0, "per_task": {}, "controls_per_task": {}, "usd": 0.0})
        a["usd"] = round(a["usd"] + (r["usd"] or 0), 6)
        if r["kind"] == "broken":
            a["broken_counted"] += 1
            a["broken_repaired"] += bool(r["repaired"])
            c = a["per_task"].setdefault(r["task"], [0, 0])
            c[0] += bool(r["repaired"])
            c[1] += 1
        elif r["kind"] == "unbroken":
            a["controls_counted"] += 1
            a["controls_declared_broken"] += bool(r["declared_broken"])
            a["controls_outside_tolerance"] += bool(r["control_outside_tolerance"])
            c = a["controls_per_task"].setdefault(r["task"], [0, 0, 0])
            c[0] += bool(r["declared_broken"])
            c[1] += bool(r["control_outside_tolerance"])
            c[2] += 1
    model = load(bd / "_driver" / "model.json") or {}
    planned = [ln for ln in (bd / "_driver" / "runlist.txt").read_text().splitlines() if ln and not ln.startswith("#")] \
        if (bd / "_driver" / "runlist.txt").is_file() else []
    status = sorted((bd / "_driver").glob("STATUS.*"))
    return {
        "schema": "mddr.repro.summary/1", "batch": bd.name,
        "configuration": f"container-linux-{platform.machine()}",
        "kind": metas[0].get("kind") if metas and metas[0] else None,
        "code": metas[0].get("code") if metas and metas[0] else None,
        "model": model.get("model"), "provider": model.get("provider"),
        "runs_planned": len(planned), "slots_attempted": len({r["slot"] for r in runs}), "attempts": len(runs),
        "counted": len(pooled), "not_counted": [{"run": r["run"], "why": r["not_counted_because"]} for r in runs if not r["counted"]],
        "config_hashes": sorted({r["config_hash"] for r in runs if r["config_hash"]}),
        "hook_source_hashes": {a: sorted({r["hook_source_hash"] or "none" for r in runs if r["arm"] == a}) for a in sorted({r["arm"] for r in runs})},
        "known_differences": KNOWN_DIFFERENCES, "private_check": load(bd / "_driver" / "private_check.json"),
        "driver_status": [p.read_text().strip() for p in status],
        "arms": {k: arms[k] for k in sorted(arms)}, "runs": runs,
    }


def labels() -> tuple[dict, dict]:
    """(kit arm -> public label and our arm name, model id -> public label) from reference/expected.json."""
    try:
        e = json.loads((Path(__file__).resolve().parent.parent / "reference" / "expected.json").read_text())
    except (OSError, ValueError):
        return {}, {}
    return ({a: f"{v['label']} [{v['ours']}]" if v["ours"] != a else v["label"] for a, v in e.get("arms", {}).items()},
            {v["model"]: v["label"] for v in e.get("models", {}).values()})


def markdown(s: dict) -> str:
    arm_label, model_label = labels()
    shown = model_label.get(s["model"])
    L = [f"# {s['batch']}", "",
         f"Reproduction-kit batch, configuration `{s['configuration']}` (a separate configuration: compared with our "
         f"runs by outcome, never pooled with them). Kind {s['kind']}, model `{s['model']}`"
         + (f" ({shown})" if shown and shown != s["model"] else "") + f", provider {s['provider']}. Arms: Baseline (B0) "
         "= harness arm B0; Full LLM check (B1) = RVLC, MD Doctor (D1) = RVG1, MD Doctor 2 (D2) = RVD2, the "
         "rewrite-first arms (in-sample, unreviewed, description only).", "",
         f"Runs planned {s['runs_planned']}, slots attempted {s['slots_attempted']}, attempts {s['attempts']}, "
         f"counted {s['counted']}, not counted {len(s['not_counted'])}.", ""]
    for line in s["driver_status"]:
        L.append(f"Driver: `{line}`")
    L += ["", "| Arm | Broken: repaired | Controls declared broken | Controls outside tolerance | $ |",
          "|---|---|---|---|---|"]
    for arm, a in s["arms"].items():
        L.append(f"| {arm_label.get(arm, arm)} | {a['broken_repaired']} / {a['broken_counted']} | {a['controls_declared_broken']} / {a['controls_counted']} | "
                 f"{a['controls_outside_tolerance']} / {a['controls_counted']} | {a['usd']:.4f} |")
    if s["not_counted"]:
        L += ["", "Not counted (a reason outside the arm):", ""]
        L += [f"- `{n['run']}`: {'; '.join(n['why'])}" for n in s["not_counted"]]
    L += ["", "Known differences of this configuration (listed, not counted against any run):", ""]
    L += [f"- `{k}`: {v}" for k, v in s["known_differences"].items()]
    pc = s.get("private_check") or {}
    if pc:
        state = "all equal" if pc.get("ok") else \
            f"{len(pc.get('missing') or [])} missing and {len(pc.get('changed') or [])} changed"
        L += ["", f"Private files: {pc.get('files')} checked against our manifest, {state}."]
    L += ["", "Hook hashes: " + ", ".join(f"{a} {', '.join(h[:12] for h in hs)}" for a, hs in s["hook_source_hashes"].items()),
          "", "Compare with our runs: `bash repro/mddr.sh compare <this folder>`.", ""]
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--batch-dir", required=True)
    a = ap.parse_args(argv)
    bd = Path(a.batch_dir)
    s = summarize(bd)
    (bd / "summary.json").write_text(json.dumps(s, indent=1) + "\n")
    (bd / "SUMMARY.md").write_text(markdown(s))
    print(markdown(s))
    return 0


if __name__ == "__main__":
    sys.exit(main())
