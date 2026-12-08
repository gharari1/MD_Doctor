"""Does a reproduction batch match ours? Three layers (repro/README.md, "Does my run match yours?").

    python compare.py --batch-dir /out/<batch> [--check-dir /out/<check folder>] [--reference haiku55]

1. Exact: the hook source hash of every run equals ours of record for its arm (B1 and D1: src at 71c4cee06; D2: src
   at 1f39d7254; B0: none);
   the recorded potentials, ursa-ai, LangChain and LAMMPS versions equal those of our runs. A mismatch here means
   the code or the environment is not ours, and the other layers are not a reproduction.
2. LAMMPS on this CPU (from the check level, if --check-dir is given): the melt example within 1e-4 * max(1, |ref|)
   of the LAMMPS developers' logs; the correct twins inside tolerance in every held-out seed and their mean within
   0.25 tolerance of the stored reference; broken scripts at least 2 tolerances off.
3. Agent outcomes: repairs (a broken run is repaired when its reported value is within the task's tolerance of the
   reference: the scorer's `within_tolerance`) per arm against our three-seed test batches of the same model (the arms are
   Baseline (B0), Full LLM check (B1) = RVLC, MD Doctor (D1) = RVG1, MD Doctor 2 (D2) = RVD2; the rewrite-first
   arms are in-sample, unreviewed, description only; there is no dev pilot of record for them). For each arm, d is
   theirs minus ours in the share of runs repaired, per task, over the tasks both have; the estimate is the mean of
   d and the interval a 95% bootstrap over tasks (10,000 resamples, fixed seed). "Consistent" means every
   interval contains 0 and the arms come in the same order. Our own three seeds agree on 20 of 22 tasks per arm,
   which is the size of the noise to expect. A run through another route (the native Anthropic API instead of the
   course router, another server for the same open model) is a different configuration: compared descriptively.
Writes <batch>/compare.json and <batch>/compare.md and prints the markdown.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

REPRO = Path(__file__).resolve().parent.parent
B = 10_000


def load(p: Path):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


def share(c) -> float:
    return c[0] / c[1] if c and c[1] else float("nan")


def bootstrap(theirs: dict, ours: dict, seed: int = 2680) -> dict:
    tasks = sorted(set(theirs) & set(ours))
    if not tasks:
        return {"tasks": 0}
    d = [share(theirs[t]) - share(ours[t]) for t in tasks]
    rng = random.Random(seed)
    means = sorted(sum(d[rng.randrange(len(d))] for _ in d) / len(d) for _ in range(B))
    lo, hi = means[int(0.025 * B)], means[int(0.975 * B) - 1]
    return {"tasks": len(tasks), "mean_difference": round(sum(d) / len(d), 4), "ci95": [round(lo, 4), round(hi, 4)],
            "contains_zero": lo <= 0 <= hi,
            "theirs": [sum(theirs[t][0] for t in tasks), sum(theirs[t][1] for t in tasks)],
            "ours": [sum(ours[t][0] for t in tasks), sum(ours[t][1] for t in tasks)]}


def pick_reference(summary: dict, ref_name: str | None, expected: dict) -> tuple[str | None, dict | None]:
    kind = summary.get("kind")
    if kind != "test":
        return None, None
    names = [ref_name] if ref_name else []
    if not names:
        model = summary.get("model") or ""
        sys.path.insert(0, str(REPRO / "container"))
        from make_model import find_preset  # noqa: E402
        for endpoint in ("course", "anthropic", "custom"):
            name, entry = find_preset(model, endpoint)
            if entry.get("reference"):
                names = [entry["reference"]]
                break
    for n in names:
        key = f"{n}/rv/{kind}"
        if key in expected["batches"]:
            return key, expected["batches"][key]
    return None, None


def layer1(summary: dict, expected: dict) -> dict:
    arms, want_v = expected["arms"], expected["versions_of_our_runs"]
    items = []
    for arm, hs in (summary.get("hook_source_hashes") or {}).items():
        want = (arms.get(arm) or {}).get("hook") or "none"
        items.append({"item": f"hook source hash, {arm}", "theirs": [h[:12] for h in hs],
                      "ours": (want or "")[:12], "ok": hs == [want]})
    seen: dict = {}
    for r in summary.get("runs") or []:
        for k, v in (r.get("versions") or {}).items():
            if v is not None:
                seen.setdefault(k, set()).add(v)
    for k, vs in sorted(seen.items()):
        if k in want_v:
            items.append({"item": f"version: {k}", "theirs": sorted(vs), "ours": want_v[k], "ok": vs == {want_v[k]}})
    pc = summary.get("private_check") or {}
    if pc:
        items.append({"item": "private files equal to ours", "theirs": f"{pc.get('files')} checked, "
                      f"{len(pc.get('missing') or [])} missing, {len(pc.get('changed') or [])} changed",
                      "ours": "all equal", "ok": bool(pc.get("ok"))})
    return {"items": items, "ok": all(i["ok"] for i in items) and bool(items)}


def layer2(summary: dict, check: dict | None, ref: dict | None) -> dict:
    items = []
    if check:
        sm = check.get("smoke") or {}
        items.append({"item": "LAMMPS smoke (melt vs developers' logs, Cu EAM energy, pair styles)",
                      "theirs": f"largest scaled melt difference {sm.get('melt_largest_difference')}",
                      "ours": "0 on our Mac (tolerance 1e-4)", "ok": bool(sm.get("pass"))})
        for t, v in (check.get("tasks") or {}).items():
            items.append({"item": f"suite task {t} ({v.get('kind')}): given, twin, held-out seeds",
                          "theirs": f"held-out max {v.get('held_out_max_deviation_in_tolerances')} tol, reference drift "
                                    f"{v.get('reference_drift_in_tolerances')} tol, given miss {v.get('given_smallest_miss_in_tolerances')} tol",
                          "ours": "held-out inside 1 tol, drift within 0.25 tol, broken miss at least 2 tol",
                          "ok": bool(v.get("pass"))})
    b1 = [r for r in summary.get("runs") or [] if r["arm"] == "B1" and r.get("pooled")]
    if b1 and ref and "values_seed0" in ref["arms"].get("B1", {}):
        ours = ref["arms"]["B1"]["values_seed0"]
        repaired = sum(bool(r.get("repaired")) for r in b1 if r.get("kind") == "broken")
        items.append({"item": "B1 repairs nothing", "theirs": repaired, "ours": 0, "ok": repaired == 0})
        for r in b1:
            o, v, tol = ours.get(r["task"]), r.get("value"), r.get("tolerance")
            if o is None or v is None or not tol:
                continue
            items.append({"item": f"B1 value {r['task']} (the given script, seed 0)", "theirs": v, "ours": o,
                          "ok": abs(v - o) <= tol, "difference_in_tolerances": round(abs(v - o) / tol, 3)})
    return {"items": items, "ok": all(i["ok"] is not False for i in items) if items else None}


def layer3(summary: dict, ref: dict | None, route: str | None) -> dict:
    if not ref:
        return {"ok": None, "why": "no batch of ours to compare with: our references are the three-seed test batches of "
                                   "Haiku 5.5, Sonnet 5.5, Opus 5.5 and Qwen (API) (repro/reference/expected.json); a toy, "
                                   "a single task or a dev pilot is reported without a comparison"}
    rows, ok = [], True
    for arm, a in (summary.get("arms") or {}).items():
        if arm not in ref["arms"]:
            continue
        o = ref["arms"][arm]
        bs = bootstrap(a["per_task"], o["per_task"])
        rows.append({"arm": arm, "theirs": f"{a['broken_repaired']} / {a['broken_counted']}",
                     "ours": f"{o['broken_repaired']} / {o['broken_counted']}",
                     "controls_declared_broken": f"{a['controls_declared_broken']} / {a['controls_counted']} "
                                                 f"(ours {o['controls_declared_broken']} / {o['controls_counted']})",
                     "controls_outside_tolerance": f"{a['controls_outside_tolerance']} / {a['controls_counted']} "
                                                   f"(ours {o['controls_outside_tolerance']} / {o['controls_counted']})",
                     "bootstrap": bs, "folders": o.get("folders")})
        ok = ok and bool(bs.get("contains_zero"))

    def order(key):
        vals = {r["arm"]: (r["bootstrap"][key][0] / r["bootstrap"][key][1]) if r["bootstrap"].get(key) and r["bootstrap"][key][1] else None
                for r in rows}
        return [a for a, _ in sorted(((a, v) for a, v in vals.items() if v is not None), key=lambda x: -x[1])]
    same_order = order("theirs") == order("ours") if rows else None
    return {"reference": ref.get("model"), "sample": ref.get("sample"), "rows": rows, "same_order": same_order,
            "ok": (ok and same_order) if rows else None, "route": route}


def markdown(res: dict) -> str:
    def mark(v):
        return "yes" if v else "no" if v is False else "n/a"
    exp = load(REPRO / "reference" / "expected.json") or {}
    lab = {a: v["label"] for a, v in (exp.get("arms") or {}).items()}
    mlab = {v["model"]: v["label"] for v in (exp.get("models") or {}).values()}
    shown = mlab.get(res["model"])
    L = [f"# Comparison: {res['batch']}", "",
         f"Their configuration: `{res['configuration']}`, model `{res['model']}`"
         + (f" ({shown})" if shown and shown != res["model"] else "") + f", kind {res['kind']}. "
         f"Our batch: {res['reference_key'] or 'none'}.", ""]
    L += ["## 1. Exact (code and environment)", "", "| Item | Theirs | Ours | Same |", "|---|---|---|---|"]
    L += [f"| {i['item']} | {i['theirs']} | {i['ours']} | {mark(i['ok'])} |" for i in res["layer1"]["items"]]
    L += ["", f"Layer 1: **{'pass' if res['layer1']['ok'] else 'FAIL'}**", "", "## 2. LAMMPS on this CPU", ""]
    if res["layer2"]["items"]:
        L += ["| Item | Theirs | Ours | Pass |", "|---|---|---|---|"]
        L += [f"| {i['item']} | {i['theirs']} | {i['ours']} | {mark(i['ok'])} |" for i in res["layer2"]["items"]]
    else:
        L.append("Not run (run `bash repro/mddr.sh check` and pass its folder with --check).")
    L += ["", "## 3. Agent outcomes (repairs on broken tasks)", ""]
    l3 = res["layer3"]
    if l3.get("rows"):
        L += [f"Our batch: {l3['reference']} ({l3['sample']}).", "",
              "| Arm | Theirs | Ours | Tasks | Mean d | 95% interval | Contains 0 | Controls declared broken | Controls outside tol. |",
              "|---|---|---|---|---|---|---|---|---|"]
        for r in l3["rows"]:
            b = r["bootstrap"]
            L.append(f"| {lab.get(r['arm'], r['arm'])} | {r['theirs']} | {r['ours']} | {b.get('tasks')} | {b.get('mean_difference')} | "
                     f"{b.get('ci95')} | {mark(b.get('contains_zero'))} | {r['controls_declared_broken']} | {r['controls_outside_tolerance']} |")
        L += ["", f"Same order of the arms: {mark(l3['same_order'])}. Layer 3: **"
              + ("consistent with ours" if l3["ok"] else "not consistent with ours" if l3["ok"] is False else "n/a") + "**"]
        if res.get("route_note"):
            L += ["", res["route_note"]]
    else:
        L.append(l3.get("why", "n/a"))
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--batch-dir", required=True)
    ap.add_argument("--check-dir")
    ap.add_argument("--reference", help="our reference model tag (haiku55, sonnet55, opus55, standard, qwen)")
    ap.add_argument("--route", help="the route the batch used (course, anthropic, custom)")
    a = ap.parse_args(argv)
    expected = load(REPRO / "reference" / "expected.json")
    summary = load(Path(a.batch_dir) / "summary.json")
    if not summary:
        print(f"compare: no summary.json in {a.batch_dir} (score the batch first)")
        return 2
    check = load(Path(a.check_dir) / "check.json") if a.check_dir else None
    key, ref = pick_reference(summary, a.reference, expected)
    res = {"batch": summary["batch"], "configuration": summary.get("configuration"), "model": summary.get("model"),
           "code": summary.get("code"), "kind": summary.get("kind"), "reference_key": key,
           "layer1": layer1(summary, expected), "layer2": layer2(summary, check, ref),
           "layer3": layer3(summary, ref, a.route)}
    if ref and a.route and a.route != "course" and key and not key.startswith("qwen"):
        res["route_note"] = (f"Route: {a.route}. Our runs of this model went through the CS2680 course API, so this is a "
                             "different configuration and the comparison is descriptive.")
    if key and key.startswith("qwen"):
        res["route_note"] = ("Our Qwen runs used Qwen3.6-35B-A3B in NVFP4 on SGLang with the sampling values of "
                             "harness/models/qwen.json; another server or weights format makes this descriptive.")
    md = markdown(res)
    bd = Path(a.batch_dir)
    (bd / "compare.json").write_text(json.dumps(res, indent=1) + "\n")
    (bd / "compare.md").write_text(md)
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
