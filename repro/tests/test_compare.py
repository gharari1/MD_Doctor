"""Host-only tests of the kit's Python pieces that read our committed files: run lists, the model configuration,
the cost estimate, the summary and the comparison. No Docker, no LAMMPS, no model.

    python3 repro/tests/test_compare.py          # from project_md_dr/

Checks: for each rewrite-first arm, the kit's four-arm test list, cut to that arm, equals our committed runlist.txt
of the Haiku batches of record line for line (with the arm named as ours); list sizes for four arms; make_model writes a configuration the harness
loads, through the forwarder, with our sampling and no key; the estimate is near our measured spend; summarize.py on
real committed run folders gives the scorer's verdicts and lists the container's known differences only as such;
compare.py on our own batch gives a difference of 0 with an interval containing 0 for every arm, and flags a
shifted copy; expected.json is the one make_expected.py builds now.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

REPRO = Path(__file__).resolve().parent.parent
PROJECT = REPRO.parent
# The full run records (the course repository) have each batch's _driver/; the public repository keeps only the
# run files its figure scripts read, so the checks against our run folders are skipped there.
HAVE_RUNS = (PROJECT / "runs/test_haiku55_b0d1vG1_2026-12-04/_driver/runlist.txt").is_file()
os.environ["MDDR_PROJECT"] = str(PROJECT)
sys.path.insert(0, str(REPRO / "container"))
sys.path.insert(0, str(PROJECT))
FAILS: list[str] = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


def quiet(fn, *a, **k):
    with redirect_stdout(io.StringIO()) as buf:
        rc = fn(*a, **k)
    return rc, buf.getvalue()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="repro_cmp_"))
    import runlist
    # ---- run lists ----
    _, lines = runlist.build("test", ["B0", "B1", "D1", "D2"])
    check(len(lines) == 336, "test list for the four arms: 336 runs")
    check(len(runlist.build("devpilot", ["B0", "B1", "D1", "D2"])[1]) == 56, "pilot list for the four arms: 56 runs")
    name = {"B1": "RVLC", "D1": "RVG1", "D2": "RVD2"}
    if not HAVE_RUNS:
        print("skip run lists against ours: no full run records in this tree (the public repository)")
    else:
        for arm, folders in (("B1", [f"test_haiku55_b0b2_s{k}_2026-12-04" for k in (0, 1, 2)]),
                             ("D1", ["test_haiku55_b0d1vG1_2026-12-04"]),
                             ("D2", [f"test_haiku55_b0d2o1_s{k}_2026-12-05" for k in (0, 1, 2)])):
            ours = [ln for f in folders for ln in (PROJECT / "runs" / f / "_driver/runlist.txt").read_text().splitlines()
                    if ln and not ln.startswith("#")]
            kit = [ln.replace(f" {arm} ", f" {name[arm]} ") for ln in lines if ln.split()[2] == arm]
            check(kit == ours, f"test list cut to {arm} equals our {name[arm]} run lists ({len(ours)} lines)")

    # ---- model configuration ----
    import make_model
    rc, out = quiet(make_model.main, ["write", "--provider", "openai", "--model", "claude-haiku-5.5", "--preset",
                                      "claude-haiku-5.5", "--price-in", "0.1", "--price-out", "0.5", "--fw",
                                      "http://mddr-fw:30050", "--endpoint", "course", "--upstream",
                                      "https://api.cs2680.com/v1", "--out", str(tmp / "model.json")])
    from harness.model import load_model_config, public_view
    cfg = load_model_config(tmp / "model.json")
    base = load_model_config(PROJECT / "harness/models/claude-haiku-5.5.json")
    check(rc == 0 and cfg["base_url"] == "http://mddr-fw:30050/v1" and cfg["api_key_env"] == "MDDR_REPRO_TOKEN",
          "make_model: through the forwarder, with the token variable")
    same = all(cfg.get(k) == base.get(k) for k in ("max_tokens", "replies", "temperature", "timeout_s", "max_retries",
                                                     "supports_seed", "tiktoken_model"))
    check(same, "make_model: sampling, token cap, retries and reply handling are our Haiku configuration's")
    check(cfg["server_info_url"].endswith("/mddr/info") and cfg["health_url"].endswith("/health"),
          "make_model: health and server description from the forwarder")
    check(cfg.get("forwarder_upstream") == "https://api.cs2680.com/v1" == base.get("forwarder_upstream"),
          "make_model: forwarder_upstream names the upstream, as our course configuration does (server check)")
    pv = public_view({**cfg, "server_info_url": None})
    check("MDDR_REPRO_TOKEN" == pv["api_key_env"] and "key" not in json.dumps(pv).lower().replace("api_key_env", ""),
          "make_model: no key in the configuration")
    rc, out = quiet(make_model.main, ["write", "--provider", "anthropic", "--model", "claude-haiku-5-5", "--preset",
                                      "claude-haiku-5.5", "--price-in", "1", "--price-out", "5", "--fw",
                                      "http://mddr-fw:30050", "--out", str(tmp / "model_a.json")])
    cfg_a = load_model_config(tmp / "model_a.json")
    check(cfg_a["provider"] == "anthropic" and cfg_a["base_url"] == "http://mddr-fw:30050", "make_model: native Anthropic")
    r = make_model.resolve("anthropic", "claude-haiku-5-5")
    check(r["PRESET"] == "claude-haiku-5.5" and r["PRICE_IN"] == "", "resolve: Anthropic alias maps to our Haiku, price asked")
    r = make_model.resolve("course", "claude-opus-5.5")
    check(r["CAP_TEST"] == 30.0 and r["PRICE_OUT"] == 20.0, "resolve: Opus at the course API has our cap and price")

    # ---- estimate ----
    import estimate
    rc, out = quiet(estimate.main, ["--reference", "haiku55", "--kind", "test", "--arms", "B1,D1,D2",
                                    "--runs", "252", "--price-in", "0.1", "--price-out", "0.5"])
    usd = float(out.split("EST_USD=")[1].split()[0])
    check(0.25 <= usd <= 0.9, f"estimate: Haiku rewrite-first arms, three seeds, ${usd} (our RVD2 batch alone: $0.15)")

    # ---- summarize on real run folders ----
    if not HAVE_RUNS:
        print("skip summarize on our run folders: no full run records in this tree")
    else:
        src = PROJECT / "runs/test_haiku55_b0d2o1_s0_2026-12-05"
        bd = tmp / "batch"
        (bd / "_meta").mkdir(parents=True)
        (bd / "_driver").mkdir()
        picks = ["t02__RVD2__s0", "t03__RVD2__s0", "t05__RVD2__s0"]
        for run in picks:
            t, _, s = run.split("__")
            meta = {"run": run, "out": str(src / run), "task": t, "arm": "D2", "variant": "RVD2", "seed": int(s[1:]),
                    "block": "0", "kind": "test", "code": "rv", "hook_hash": "x", "model_failure_class": "none",
                    "hung": False, "rc": 0}
            (bd / "_meta" / f"{run}.json").write_text(json.dumps(meta))
        import summarize
        s = summarize.summarize(bd)
        want = {r: json.loads((src / r / "score.json").read_text())["within_tolerance"] for r in picks}
        got = {r["run"]: r["repaired"] for r in s["runs"]}
        check(got == want and s["counted"] == 3, f"summarize: the scorer's verdicts of three real runs ({want})")
        check(all(r["known_differences"] == [] and r["integrity_failed"] == [] for r in s["runs"]),
              "summarize: our Mac runs have no container differences and no integrity failures")

    # ---- compare: our own batch against itself, then a shifted copy ----
    exp = json.loads((REPRO / "reference/expected.json").read_text())
    ref = exp["batches"]["haiku55/rv/test"]
    fake = {"schema": "mddr.repro.summary/1", "batch": "self", "configuration": "test", "kind": "test", "code": "rv",
            "model": "claude-haiku-5.5", "arms": {}, "runs": [], "hook_source_hashes": {}}
    for arm in ("B0", "B1", "D1", "D2"):
        fake["arms"][arm] = {k: ref["arms"][arm][k] for k in ("broken_repaired", "broken_counted", "controls_declared_broken",
                                                              "controls_outside_tolerance", "controls_counted", "per_task")}
    sd = tmp / "self"
    sd.mkdir()
    (sd / "summary.json").write_text(json.dumps(fake))
    import compare
    quiet(compare.main, ["--batch-dir", str(sd)])
    res = json.loads((sd / "compare.json").read_text())
    rows = res["layer3"]["rows"]
    check(res["reference_key"] == "haiku55/rv/test" and len(rows) == 4 and all(r["bootstrap"]["mean_difference"] == 0 and
          r["bootstrap"]["contains_zero"] for r in rows) and res["layer3"]["ok"],
          "compare: our batch against itself: d = 0, interval contains 0, consistent")
    fake["arms"]["D1"]["per_task"] = {t: [c[1], c[1]] for t, c in ref["arms"]["D1"]["per_task"].items()}
    (sd / "summary.json").write_text(json.dumps(fake))
    quiet(compare.main, ["--batch-dir", str(sd)])
    res = json.loads((sd / "compare.json").read_text())
    d1 = [r for r in res["layer3"]["rows"] if r["arm"] == "D1"][0]["bootstrap"]
    check(not d1["contains_zero"] and res["layer3"]["ok"] is False,
          f"compare: a copy where D1 repairs everything is flagged (d {d1['mean_difference']}, interval {d1['ci95']})")

    # ---- expected.json up to date ----
    if not HAVE_RUNS:
        print("skip expected.json rebuild: no full run records in this tree")
    else:
        r = subprocess.run([sys.executable, str(REPRO / "reference/make_expected.py"), "--check"], capture_output=True, text=True)
        check(r.returncode == 0, "expected.json equals what make_expected.py builds from runs/ now")
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{'ALL PASS' if not FAILS else f'{len(FAILS)} FAILED'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
