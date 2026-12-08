"""Arm RVLC's checks, with stand-in models only (no course API, no paid request):

    ~/miniconda3/envs/mddr/bin/python -m tools.rvlc.checks                    # (a), (b), (c): about a minute
    ~/miniconda3/envs/mddr/bin/python -m tools.rvlc.checks --with-existing    # and (d): the harness's self-checks
                                                                              # and tools.cc.checks (much longer)

  pins   harness_source_hash and B2's hook hash are the ones of record (f10df7231723, 2af3c1910953);
  (a)    with the hook off, RVLC builds B0's agent: the same agent_config hash, graph and state schema;
  (b)    with the hook on, the graph is B0's with `_run_lammps` "done_success" sent to `_verify`, and `_verify`'s
         place and edges are B2's; `_verify` and the crash-fix budget condition are the harness's own code; the hook
         is B2's (md_doctor.hooks:get_hook("B2"), GenericRecheck generic-recheck-b2, hash of record);
  (c)    the toy task through tools.rvlc.run_rvlc with tools/rv14's stand-in (tools/rv14/fake_model.py, whose
         review reply is tests/fake_model.py's B2 answer): the agent rewrites the script, the run exits 0, B2's hook
         corrects the rewritten script, the rerun is verified (B2's second round finds it right), the run is scored by
         suite/score.py as B2 with no failed manifest check; B2 through harness.run_task with the same stand-in has
         the same settings (run budget, max_revisions, timeouts), config hash, hook hash, agent_config hash and the
         same verification record (rounds, revisions, budget); B0 through harness.run_task builds an agent with the
         same agent_config hash; a wrong --expect-rvlc-hash is refused;
  (d)    (--with-existing) python -m harness.testing.run_checks and python -m tools.cc.checks exit 0.

Run from the project root. Scratch output in harness/_scratch/rvlc_checks/ (gitignored, outside the harness hash).
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from harness.settings import PROJECT_ROOT, SRC_DIR, Settings, harness_source_hash

from . import CONFIG_LABEL, HOOK_OF_RECORD, PACKAGE_IN_RUN
from tools.rv14.fake_model import MARKER          # the stand-in of tools/rv14, used as it is

ROOT = PROJECT_ROOT
SCRATCH = ROOT / "harness" / "_scratch" / "rvlc_checks"
TOY = ROOT / "harness" / "toy" / "tasks" / "toy_lj_temperature"
PRIVATE = ROOT / "harness" / "toy" / "private"
REF = json.loads((PRIVATE / "toy_lj_temperature" / "reference.json").read_text())
HARNESS_SOURCE_OF_RECORD = "f10df7231723"
PY = sys.executable
ONE_RANK = ("--mpi-procs", "1")     # the toy runs on one MPI rank (planner, 2026-12-04: one LAMMPS process, one rank)
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail else ""), flush=True)


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def shape(agent) -> dict:
    """The graph as data: nodes, plain edges, each conditional edge's map, the state schema."""
    g = agent.graph
    return {"nodes": sorted(g.nodes), "edges": sorted(g.edges),
            "branches": {s: {n: dict(b.ends or {}) for n, b in bs.items()} for s, bs in g.branches.items()},
            "schema": getattr(getattr(g, "state_schema", None), "__name__", None)}


class _Events:
    """The two calls HookedLammpsAgent makes on the harness's event log, with a given run count."""

    def __init__(self, runs: int):
        self.runs, self.lines = runs, []

    def count(self, kind: str) -> int:
        return self.runs if kind == "lammps_run" else 0

    def write(self, kind: str, **data) -> None:
        self.lines.append((kind, data))


# -- pins, (a), (b): in this process --------------------------------------------------------------------------------
def unit_checks() -> None:
    if str(SRC_DIR) not in sys.path:
        sys.path.append(str(SRC_DIR))
    from harness.agent import HookedLammpsAgent, agent_config, agent_inputs, agent_kwargs, build_b0, build_hooked
    from harness.hook import hook_spec_for, load_hook
    from harness.model import build_chat_model, load_model_config, public_view
    from harness.run_task import hook_source
    from harness.task import load_task
    from ursa.agents.lammps_agent import LammpsAgent

    from .agent import RewriteThenVerifyAgent, build_rvlc

    hs = harness_source_hash()
    b2 = (hook_source(hook_spec_for("B2"), TOY) or {}).get("hash") or ""
    check("pins: harness_source_hash and B2's hook_source_hash are the ones of record",
          hs.startswith(HARNESS_SOURCE_OF_RECORD) and b2.startswith(HOOK_OF_RECORD), f"harness {hs[:12]}, B2 hook {b2[:12]}")

    os.environ.setdefault("MDDR_QWEN_BASE_URL", "http://127.0.0.1:9/v1")      # never contacted: nothing is invoked
    task = load_task(TOY)
    cfg = load_model_config(ROOT / "harness" / "models" / "qwen.json")
    tmp = Path(tempfile.mkdtemp(prefix="rvlc_unit_", dir=SCRATCH))
    (tmp / "work").mkdir()
    spec = {"settings": Settings().as_dict(), "workdir": str(tmp / "work"), "guard_mpirun": str(tmp / "bin" / "mpirun"),
            "model": public_view(cfg), "ursa_metrics_dir": str(tmp / "ursa_metrics"), "given_dir": str(task.dir)}
    llm = build_chat_model(cfg, "stand-in", source="agent")
    hook_llm = build_chat_model(cfg, "stand-in", source="hook")
    inputs = agent_inputs(task)
    hook = load_hook(hook_spec_for("B2"), "B2")

    b0 = build_b0(llm, task, spec)
    off = RewriteThenVerifyAgent(llm, hook=None, hook_llm=None, task=task, spec=spec, events=None, **agent_kwargs(task, spec))
    b2a = build_hooked(llm, hook_llm, task, spec, hook, None)
    on = build_rvlc(llm, hook_llm, task, spec, hook, None)
    cb0, coff, cb2, con = (agent_config(a, inputs, llm) for a in (b0, off, b2a, on))
    s_b0, s_off, s_b2, s_on = (shape(a) for a in (b0, off, b2a, on))

    # (a)
    check("(a) hook off: the same agent_config hash as B0 (settings, model, inputs)",
          coff["hash"] == cb0["hash"], f"B0 {cb0['hash'][:12]}, RVLC hook off {coff['hash'][:12]}")
    check("(a) hook off: the same graph as B0 (nodes, edges, conditional edges, state schema LammpsState)",
          s_off == s_b0 and s_off["schema"] == "LammpsState", f"{len(s_off['nodes'])} nodes")
    st = {"run_returncode": 1, "fix_attempts": 0}
    off.harness_events = _Events(runs=10 ** 6)
    check("(a) hook off: upstream's crash-fix route (no budget condition: need_fix even past the run budget)",
          off._route_run(st) == "need_fix" == LammpsAgent._route_run(b0, st))

    # (b)
    want = json.loads(json.dumps(s_b0))
    want["nodes"] = sorted([*want["nodes"], "_verify"])
    want["branches"]["_run_lammps"]["_route_run"]["done_success"] = "_verify"
    want["branches"]["_verify"] = s_b2["branches"]["_verify"]
    want["schema"] = s_b2["schema"]
    check("(b) hook on: B0's graph with done_success -> _verify, plus B2's _verify edges (and B2's state schema)",
          json.loads(json.dumps(s_on)) == want, f"nodes only in RVLC: {sorted(set(s_on['nodes']) - set(s_b0['nodes']))}, "
                                                f"only in B0: {sorted(set(s_b0['nodes']) - set(s_on['nodes']))}")
    check("(b) hook on: _verify's place is B2's (in: _run_lammps done_success; out: rerun/reverify/accept as B2)",
          s_on["branches"]["_run_lammps"]["_route_run"]["done_success"] == s_b2["branches"]["_run_lammps"]["_route_run"]["done_success"] == "_verify"
          and s_on["branches"]["_verify"] == s_b2["branches"]["_verify"]
          and s_on["branches"]["_post_run"] == s_b2["branches"]["_post_run"],
          json.dumps(s_on["branches"]["_verify"]))
    check("(b) hook on: _verify is the harness's own (HookedLammpsAgent._verify), the entry is upstream's _author",
          type(on)._verify is HookedLammpsAgent._verify and type(on)._author is LammpsAgent._author
          and "_load_given_script" not in s_on["nodes"] and "_author" in s_on["nodes"])
    on.harness_events = _Events(runs=spec["settings"]["run_budget"])
    b2a.harness_events = _Events(runs=spec["settings"]["run_budget"])
    check("(b) hook on: the crash-fix route has B2's budget condition (done_failed once the run budget is used up)",
          on._route_run(st) == b2a._route_run(st) == "done_failed")
    check("(b) hook on: agent_config hash equal to B0's and B2's (the arms differ only in entry and hook)",
          con["hash"] == cb0["hash"] == cb2["hash"], con["hash"][:12])
    check("(b) the hook is B2's: md_doctor.hooks:get_hook('B2'), GenericRecheck generic-recheck-b2, no MD Doctor checks",
          hook_spec_for("B2") == "md_doctor.hooks:get_hook" and type(hook).__name__ == "GenericRecheck"
          and getattr(hook, "name", "") == "generic-recheck-b2" and type(hook).__module__ == "md_doctor.b2",
          f"{type(hook).__module__}.{type(hook).__name__} {getattr(hook, 'name', '')}")


# -- (c): toy runs through the real harness -------------------------------------------------------------------------
def _env(port: int) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("MDDR_")
           and not any(w in k.upper() for w in ("KEY", "TOKEN", "SECRET"))}
    env.update({"MDDR_QWEN_API_KEY": "dummy-value-for-plumbing-checks", "MDDR_QWEN_BASE_URL": f"http://127.0.0.1:{port}/v1"})
    return env


def _load(p: Path) -> dict:
    return json.loads(p.read_text()) if p.is_file() else {}


def _events(p: Path) -> list[dict]:
    out = []
    for ln in (p.read_text().splitlines() if p.is_file() else []):
        try:
            out.append(json.loads(ln))
        except json.JSONDecodeError:
            pass
    return out


def toy_checks() -> None:
    port = free_port()
    log = SCRATCH / "fake_model.log"
    log.write_text("")
    fake = subprocess.Popen([PY, str(ROOT / "tools" / "rv14" / "fake_model.py"), "--port", str(port), "--script",
                             str(TOY / "in.lammps"), "--log", str(log)], cwd=ROOT)
    env = _env(port)
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1)
                break
            except OSError:
                time.sleep(0.2)
        model = "harness/models/qwen.json"
        p = subprocess.run([PY, "-m", "tools.rvlc.pin", "--model", model, *ONE_RANK], cwd=ROOT, env=env, capture_output=True, text=True)
        pins = dict(ln.split("=", 1) for ln in p.stdout.split() if "=" in ln)
        check("(c) tools.rvlc.pin prints H_CONFIG, H_B2 (of record) and H_RVLC",
              p.returncode == 0 and set(pins) == {"H_CONFIG", "H_B2", "H_RVLC"} and pins["H_B2"].startswith(HOOK_OF_RECORD),
              " ".join(f"{k} {v[:12]}" for k, v in pins.items()))

        out_bad = SCRATCH / "rvlc_refused"
        bad = subprocess.run([PY, "-m", "tools.rvlc.run_rvlc", "--task", str(TOY), "--out", str(out_bad), "--model", model, *ONE_RANK,
                              "--force", "--expect-rvlc-hash", "0" * 64], cwd=ROOT, env=env, capture_output=True, text=True)
        check("(c) a wrong --expect-rvlc-hash is refused before anything starts",
              bad.returncode == 1 and "not the expected" in bad.stderr and not (out_bad / "manifest.json").exists(),
              bad.stderr.strip()[-160:])

        out = SCRATCH / "rvlc_toy"
        log.write_text("")
        r = subprocess.run([PY, "-m", "tools.rvlc.run_rvlc", "--task", str(TOY), "--out", str(out), "--model", model, *ONE_RANK, "--force",
                            "--expect-config-hash", pins.get("H_CONFIG", ""), "--expect-hook-hash", pins.get("H_B2", ""),
                            "--expect-rvlc-hash", pins.get("H_RVLC", "")], cwd=ROOT, env=env, capture_output=True, text=True)
        (SCRATCH / "rvlc_toy.stdout").write_text(r.stdout + r.stderr)
        kinds = [json.loads(ln)["kind"] for ln in log.read_text().splitlines() if ln.strip()]
        m, a = _load(out / "manifest.json"), _load(out / "final" / "answer.json")
        rv = m.get("rvlc") or {}
        ev = _events(out / "events.jsonl")
        v = (a.get("metric") or {}).get("value")
        check("(c) the run completes (exit 0) and is labelled: arm B2 for the scorer, config_label RVLC, pin H_RVLC",
              r.returncode == 0 and m.get("exit_status") == "completed" and m.get("arm") == "B2" and a.get("arm") == "B2"
              and m.get("config_label") == CONFIG_LABEL and rv.get("pin_hash") == pins.get("H_RVLC"),
              f"exit {r.returncode}, status {m.get('exit_status')}, label {m.get('config_label')}; {r.stdout.strip()[-200:]}")
        check("(c) the agent process was mddr_rvlc.worker with copies equal to tools/rvlc/; RewriteThenVerifyAgent built",
              rv.get("agent_process") == ["-m", f"{PACKAGE_IN_RUN}.worker"] and rv.get("in_run_files_match_pin") is True
              and rv.get("agent_class") == "RewriteThenVerifyAgent" and rv.get("config_hash_matches_pin") is True
              and rv.get("hook_source_hash_matches_pin") is True and rv.get("files_changed_during_run") is False
              and any(e.get("type") == "arm_variant" and e.get("config_label") == CONFIG_LABEL for e in ev),
              json.dumps({k: rv.get(k) for k in ("agent_process", "agent_class", "in_run_files_match_pin")}))
        nodes = set((m.get("agent_config") or {}).get("graph_nodes") or [])
        check("(c) the hook and graph of the run are B2's hook after B0's entry",
              m.get("hook") == "md_doctor.hooks:get_hook" and (m.get("hook_source_hash") or "").startswith(HOOK_OF_RECORD)
              and {"_author", "_verify", "_post_run"} <= nodes and "_load_given_script" not in nodes,
              f"hook hash {(m.get('hook_source_hash') or '')[:12]}, nodes {sorted(nodes)}")
        by_src = (m.get("tokens") or {}).get("by_source") or {}
        check("(c) requests: the agent's authoring step (1), then B2's (2: the review with a correction, the review "
              "of the rerun)",
              kinds == ["agent_input_script", "hook", "hook"] and (by_src.get("agent") or {}).get("calls") == 1
              and (by_src.get("hook") or {}).get("calls") == 2, f"stand-in saw {kinds}")

        runs = sorted(d for d in (out / "lammps_runs").iterdir() if d.is_dir()) if (out / "lammps_runs").is_dir() else []
        scripts = [(d / "in.lammps").read_text() if (d / "in.lammps").is_file() else "" for d in runs]
        final = (out / "work" / "in.lammps").read_text() if (out / "work" / "in.lammps").is_file() else ""
        given = (TOY / "in.lammps").read_text()
        ver = m.get("verification") or {}
        check("(c) run 1 is the agent's rewrite of the given script (marker, thermo 500, the given nvt 2.0)",
              len(scripts) == 2 and scripts[0] != given and scripts[0].startswith(MARKER) and "thermo          500" in scripts[0]
              and "nvt temp 2.0 2.0" in scripts[0], f"{len(scripts)} LAMMPS runs")
        check("(c) B2's correction is applied to the rewritten script: run 2 and the final in.lammps are the rewrite with "
              "nvt 1.0 1.0", len(scripts) == 2 and scripts[1] == final and final.startswith(MARKER)
              and "thermo          500" in final and "nvt temp 1.0 1.0" in final and "nvt temp 2.0" not in final
              and ver.get("revisions") == 1 and ver.get("rounds") == 2 and not m.get("hook_errors") and not ver.get("unresolved"),
              f"revisions {ver.get('revisions')}, rounds {ver.get('rounds')}, hook_errors {m.get('hook_errors')}")
        check("(c) the answer: declared broken, ensemble_thermostat, value within the toy tolerance",
              a.get("declared_broken") is True and a.get("fault_family") == "ensemble_thermostat" and v is not None
              and abs(v - REF["reference"]) <= REF["tolerance"], f"value {v} (reference {REF['reference']} +/- {REF['tolerance']})")

        head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        sc = subprocess.run([PY, "suite/score.py", "--run", str(out), "--private", str(PRIVATE), "--expect-config-hash",
                             pins.get("H_CONFIG", ""), "--expect-hook-hash", pins.get("H_B2", ""), "--expect-git-commit", head,
                             "--out", str(SCRATCH / "rvlc_toy.score.json")], cwd=ROOT, env=env, capture_output=True, text=True)
        s = json.loads(sc.stdout) if sc.returncode == 0 and sc.stdout.strip().startswith("{") else {}
        mc = s.get("manifest_checks") or {}
        check("(c) scored by suite/score.py (mddr.score/8): no failed or unchecked manifest check, within tolerance, "
              "reproduces", s.get("schema") == "mddr.score/8" and s.get("arm") == "B2" and mc.get("failed") == []
              and mc.get("not_checked") == [] and s.get("within_tolerance") is True and s.get("reproduces") is True,
              json.dumps({k: s.get(k) for k in ("arm", "completed", "within_tolerance", "reproduces", "repaired",
                                                "repaired_strict", "flagged")} | {"failed": mc.get("failed"),
                                                                                  "not_checked": mc.get("not_checked")})
              if s else sc.stderr.strip()[-300:])

        out_b2 = SCRATCH / "b2_toy"
        log.write_text("")
        r2 = subprocess.run([PY, "-m", "harness.run_task", "--arm", "B2", "--task", str(TOY), "--out", str(out_b2), "--model",
                             model, *ONE_RANK, "--force", "--expect-config-hash", pins.get("H_CONFIG", ""),
                             "--expect-hook-hash", pins.get("H_B2", "")], cwd=ROOT, env=env, capture_output=True, text=True)
        m2 = _load(out_b2 / "manifest.json")
        kinds2 = [json.loads(ln)["kind"] for ln in log.read_text().splitlines() if ln.strip()]
        v2 = m2.get("verification") or {}
        check("(c) B2 through harness.run_task on the same stand-in: the same settings (run budget, max_revisions, "
              "timeouts, ranks), config hash, hook spec and hash, and agent_config hash as the RVLC run",
              m2.get("exit_status") == "completed" and m2.get("arm") == "B2" and m2.get("settings") == m.get("settings")
              and m2.get("settings", {}).get("run_budget") == Settings().run_budget
              and m2.get("settings", {}).get("max_revisions") == Settings().max_revisions
              and m2.get("config_hash") == m.get("config_hash") and m2.get("hook") == m.get("hook")
              and m2.get("hook_source_hash") == m.get("hook_source_hash")
              and m2.get("arm_config_hash") == m.get("arm_config_hash")
              and (m2.get("agent_config") or {}).get("hash") == (m.get("agent_config") or {}).get("hash"),
              f"B2 exit {r2.returncode}, settings equal {m2.get('settings') == m.get('settings')}, "
              f"arm_config {str(m2.get('arm_config_hash'))[:12]} / {str(m.get('arm_config_hash'))[:12]}")
        keys = ("rounds", "revisions", "unresolved")
        check("(c) B2 through harness.run_task: the same verification record as the RVLC run (2 rounds, 1 revision, "
              "2 LAMMPS runs) and B2's hook requests only (2)",
              {k: v2.get(k) for k in keys} == {k: ver.get(k) for k in keys}
              and (m2.get("lammps") or {}).get("runs") == (m.get("lammps") or {}).get("runs") == 2
              and kinds2 == ["hook", "hook"],
              f"B2 {json.dumps({k: v2.get(k) for k in keys})}, RVLC {json.dumps({k: ver.get(k) for k in keys})}; "
              f"B2 stand-in saw {kinds2}")

        out_b0 = SCRATCH / "b0_toy"
        rb = subprocess.run([PY, "-m", "harness.run_task", "--arm", "B0", "--task", str(TOY), "--out", str(out_b0), "--model",
                             model, *ONE_RANK, "--force"], cwd=ROOT, env=env, capture_output=True, text=True)
        mb = _load(out_b0 / "manifest.json")
        cb, cr = mb.get("agent_config") or {}, m.get("agent_config") or {}
        check("(c) B0 on the same stand-in: the same agent_config hash as the RVLC run; graphs differ by _verify only",
              mb.get("exit_status") == "completed" and cb.get("hash") == cr.get("hash") and cb.get("hash")
              and set(cr.get("graph_nodes") or []) - set(cb.get("graph_nodes") or []) == {"_verify"}
              and set(cb.get("graph_nodes") or []) <= set(cr.get("graph_nodes") or []),
              f"B0 {str(cb.get('hash'))[:12]}, RVLC {str(cr.get('hash'))[:12]}; B0 exit {rb.returncode}")
    finally:
        fake.terminate()
        try:
            fake.wait(timeout=10)
        except subprocess.TimeoutExpired:
            fake.kill()


# -- (d) --------------------------------------------------------------------------------------------------------------
def existing_checks() -> None:
    for name, cmd in (("harness.testing.run_checks", [PY, "-m", "harness.testing.run_checks"]),
                      ("tools.cc.checks", [PY, "-m", "tools.cc.checks"])):
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        (SCRATCH / f"{name}.out").write_text(r.stdout + r.stderr)
        lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
        fails = [ln for ln in lines if ln.startswith("[FAIL]")]
        check(f"(d) {name} exits 0", r.returncode == 0 and not fails,
              (lines[-1] if lines else r.stderr.strip()[-200:]) + (f"; {len(fails)} FAIL lines" if fails else ""))


def main() -> int:
    SCRATCH.mkdir(parents=True, exist_ok=True)
    unit_checks()
    toy_checks()
    if "--with-existing" in sys.argv:
        existing_checks()
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"tools.rvlc.checks: {passed} of {len(RESULTS)} passed")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
