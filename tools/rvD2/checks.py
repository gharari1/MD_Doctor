"""Arm RVD2's checks, with stand-in models only (no course API, no paid request):

    ~/miniconda3/envs/mddr/bin/python -m tools.rvD2.checks                    # (a), (b), (c): two or three minutes
    ~/miniconda3/envs/mddr/bin/python -m tools.rvD2.checks --with-existing    # and (d): the harness's self-checks
                                                                              # and tools.cc.checks (much longer)

  pins   harness_source_hash and the D2 hook's hash are the ones of record (f10df7231723, 5617f5f7f9b0);
  (a)    with the hook off, RVD2 builds B0's agent: the same agent_config hash, graph and state schema;
  (b)    with the hook on, the graph is B0's with `_author` -> `_precheck` -> `_run_lammps` and `_run_lammps`
         "done_success" sent to `_verify`; `_verify`'s place and edges are D1's; `_verify` and the crash-fix budget
         condition are the harness's own code; the hook is D2's (md_doctor.hooks:get_hook("D2")), whose `verify` is
         D1's; with D1's hook (no `precheck`) the node does nothing;
  (c1)   the toy task through tools.rvD2.run_rvD2 with a rewrite that the script alone shows to be wrong (the
         stand-in of this folder, --author nve): the step before the run finds it, D1's correction is written, and
         only then LAMMPS runs, once; D1 after the run confirms; scored by suite/score.py with no failed manifest
         check; a wrong --expect-rvd2-hash is refused;
  (c2)   the toy task with a rewrite whose fault only the run shows (the stand-in's plain rewrite: the given
         thermostat at the wrong temperature): the step finds nothing and changes nothing, LAMMPS runs, and D1
         corrects after the run. The same task through tools.rvG1.run_rvG1 on the same stand-in gives the same
         final script, the same answer, the same number of LAMMPS runs and of requests, and the same decisions
         after the run: D1's behaviour is unchanged;
  (c3)   the arm's three settings on one stand-in whose conditions say the sample is a liquid, so that D1 asks for its
         diagnostic run: the statement request early (the default, named with --no-early-diagnostic), no overlap
         (--no-overlap), both overlaps (--early-diagnostic). Against no overlap, each of the other two gives the same
         decisions round by round, revisions, final script, answer, score, requests and LAMMPS runs. With the
         statement request early, that request was started before the rewrite ended and nothing of the early
         diagnostic happened (no event of it, never two LAMMPS runs at once). With both, the early run was used;
  (c4)   the same with a rewrite whose first LAMMPS run stops with an error at its end (crash, then the agent's fix).
         With the statement request early: everything as without overlap, the same four LAMMPS runs. With both: the
         early diagnostic run is discarded and D1's own is made for the fixed script; one LAMMPS run more;
  (d)    (--with-existing) python -m harness.testing.run_checks and python -m tools.cc.checks exit 0.

All LAMMPS runs here are on one MPI rank. Run from the project root. Scratch output in harness/_scratch/rvD2_checks/
(gitignored, outside the harness hash).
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

from . import ARM_FOR_HARNESS, CONFIG_LABEL, HOOK_OF_RECORD, PACKAGE_IN_RUN
from .fake_model import MARKER, NVE_LINE

ROOT = PROJECT_ROOT
SCRATCH = ROOT / "harness" / "_scratch" / "rvD2_checks"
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

    from .agent import PrecheckThenVerifyAgent, build_rvD2

    hs = harness_source_hash()
    d2 = (hook_source(hook_spec_for(ARM_FOR_HARNESS), TOY) or {}).get("hash") or ""
    check("pins: harness_source_hash and the D2 hook's hook_source_hash are the ones of record",
          hs.startswith(HARNESS_SOURCE_OF_RECORD) and d2.startswith(HOOK_OF_RECORD), f"harness {hs[:12]}, D2 hook {d2[:12]}")

    os.environ.setdefault("MDDR_QWEN_BASE_URL", "http://127.0.0.1:9/v1")      # never contacted: nothing is invoked
    task = load_task(TOY)
    cfg = load_model_config(ROOT / "harness" / "models" / "qwen.json")
    tmp = Path(tempfile.mkdtemp(prefix="rvD2_unit_", dir=SCRATCH))
    (tmp / "work").mkdir()
    spec = {"settings": Settings().as_dict(), "workdir": str(tmp / "work"), "guard_mpirun": str(tmp / "bin" / "mpirun"),
            "model": public_view(cfg), "ursa_metrics_dir": str(tmp / "ursa_metrics"), "given_dir": str(task.dir)}
    llm = build_chat_model(cfg, "stand-in", source="agent")
    hook_llm = build_chat_model(cfg, "stand-in", source="hook")
    inputs = agent_inputs(task)
    hook = load_hook(hook_spec_for(ARM_FOR_HARNESS), ARM_FOR_HARNESS)
    d1_hook = load_hook(hook_spec_for("D1"), "D1")

    b0 = build_b0(llm, task, spec)
    off = PrecheckThenVerifyAgent(llm, hook=None, hook_llm=None, task=task, spec=spec, events=None, **agent_kwargs(task, spec))
    d1a = build_hooked(llm, hook_llm, task, spec, d1_hook, None)
    on = build_rvD2(llm, hook_llm, task, spec, hook, None)
    cb0, coff, cd1, con = (agent_config(a, inputs, llm) for a in (b0, off, d1a, on))
    s_b0, s_off, s_d1, s_on = (shape(a) for a in (b0, off, d1a, on))

    # (a)
    check("(a) hook off: the same agent_config hash as B0 (settings, model, inputs)",
          coff["hash"] == cb0["hash"], f"B0 {cb0['hash'][:12]}, RVD2 hook off {coff['hash'][:12]}")
    check("(a) hook off: the same graph as B0 (nodes, edges, conditional edges, state schema LammpsState)",
          s_off == s_b0 and s_off["schema"] == "LammpsState", f"{len(s_off['nodes'])} nodes")
    st = {"run_returncode": 1, "fix_attempts": 0}
    off.harness_events = _Events(runs=10 ** 6)
    check("(a) hook off: upstream's crash-fix route (no budget condition: need_fix even past the run budget)",
          off._route_run(st) == "need_fix" == LammpsAgent._route_run(b0, st))

    # (b)
    want = json.loads(json.dumps(s_b0))
    want["nodes"] = sorted([*want["nodes"], "_precheck", "_verify"])
    want["edges"] = sorted([e for e in want["edges"] if list(e) != ["_author", "_run_lammps"]]
                           + [["_author", "_precheck"], ["_precheck", "_run_lammps"]])
    want["branches"]["_run_lammps"]["_route_run"]["done_success"] = "_verify"
    want["branches"]["_verify"] = s_d1["branches"]["_verify"]
    want["schema"] = s_d1["schema"]
    got = json.loads(json.dumps(s_on))
    got["edges"] = sorted(got["edges"])
    check("(b) hook on: B0's graph with _author -> _precheck -> _run_lammps and done_success -> _verify, plus D1's "
          "_verify edges (and D1's state schema)",
          got == want, f"nodes only in RVD2: {sorted(set(s_on['nodes']) - set(s_b0['nodes']))}, "
                                                f"only in B0: {sorted(set(s_b0['nodes']) - set(s_on['nodes']))}")
    check("(b) hook on: _verify's place is D1's (in: _run_lammps done_success; out: rerun/reverify/accept as D1)",
          s_on["branches"]["_run_lammps"]["_route_run"]["done_success"] == s_d1["branches"]["_run_lammps"]["_route_run"]["done_success"] == "_verify"
          and s_on["branches"]["_verify"] == s_d1["branches"]["_verify"]
          and s_on["branches"]["_post_run"] == s_d1["branches"]["_post_run"],
          json.dumps(s_on["branches"]["_verify"]))
    from unittest import mock
    marks = []
    with mock.patch.object(HookedLammpsAgent, "_verify", lambda self, st, config=None: marks.append("verify") or st), \
            mock.patch.object(LammpsAgent, "_author", lambda self, st, config=None: marks.append("author") or st), \
            mock.patch.object(LammpsAgent, "_run_lammps", lambda self, st, config=None: marks.append("run") or st):
        with_d1_tmp = build_rvD2(llm, hook_llm, task, spec, d1_hook, None)
        with_d1_tmp.harness_events = _Events(runs=0)
        st1 = {"input_script": "x", "run_returncode": 0}
        same = with_d1_tmp._author(st1) is st1 and with_d1_tmp._run_lammps(st1) is st1 and with_d1_tmp._verify(st1) is st1
    check("(b) hook on: _verify, _author and _run_lammps call the harness's and upstream's own methods and return what "
          "they return; the entry is upstream's _author",
          same and marks == ["author", "run", "verify"] and "_load_given_script" not in s_on["nodes"] and "_author" in s_on["nodes"],
          f"called: {marks}")
    on.harness_events = _Events(runs=spec["settings"]["run_budget"])
    d1a.harness_events = _Events(runs=spec["settings"]["run_budget"])
    check("(b) hook on: the crash-fix route has D1's budget condition (done_failed once the run budget is used up)",
          on._route_run(st) == d1a._route_run(st) == "done_failed")
    check("(b) hook on: agent_config hash equal to B0's and D1's (the arms differ only in entry and hook)",
          con["hash"] == cb0["hash"] == cd1["hash"], con["hash"][:12])
    check("(b) the hook is D2's: md_doctor.hooks:get_hook('D2'), MDDoctorPreRun md-doctor-d2-prerun-vG1, and its verify "
          "is D1's (MDDoctorFixed.verify)",
          hook_spec_for(ARM_FOR_HARNESS) == "md_doctor.hooks:get_hook" and type(hook).__name__ == "MDDoctorPreRun"
          and getattr(hook, "name", "") == "md-doctor-d2-prerun-vG1" and type(hook).verify is type(d1_hook).verify
          and type(d1_hook).__name__ == "MDDoctorFixed" and callable(getattr(hook, "precheck", None)),
          getattr(hook, "name", ""))
    with_d1 = build_rvD2(llm, hook_llm, task, spec, d1_hook, None)
    with_d1.harness_events = _Events(runs=0)
    st0 = {"input_script": "x"}
    check("(b) with D1's hook, which has no precheck, the node does nothing (the agent is then RVG1's)",
          with_d1._precheck(st0) is st0 and with_d1.harness_events.lines == [] and with_d1.decisions == [])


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


def _start_fake(port: int, log: Path, author: str) -> subprocess.Popen:
    log.write_text("")
    fake = subprocess.Popen([PY, str(ROOT / "tools" / "rvD2" / "fake_model.py"), "--port", str(port), "--script",
                             str(TOY / "in.lammps"), "--log", str(log), "--author", author], cwd=ROOT)
    for _ in range(50):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1)
            break
        except OSError:
            time.sleep(0.2)
    return fake


def _stop(fake: subprocess.Popen) -> None:
    fake.terminate()
    try:
        fake.wait(timeout=10)
    except subprocess.TimeoutExpired:
        fake.kill()


def _scripts(out: Path) -> list[str]:
    runs = sorted(d for d in (out / "lammps_runs").iterdir() if d.is_dir()) if (out / "lammps_runs").is_dir() else []
    return [(d / "in.lammps").read_text() if (d / "in.lammps").is_file() else "" for d in runs]


def _rounds(ev: list[dict]) -> list[dict]:
    return [e for e in ev if e.get("type") == "verify_round"]


def toy_checks() -> None:
    model = "harness/models/qwen.json"
    given = (TOY / "in.lammps").read_text()
    log = SCRATCH / "fake_model.log"

    # ---- (c1): a rewrite the script alone shows to be wrong -----------------------------------------------------
    port = free_port()
    fake = _start_fake(port, log, "nve")
    env = _env(port)
    try:
        p = subprocess.run([PY, "-m", "tools.rvD2.pin", "--model", model, *ONE_RANK], cwd=ROOT, env=env, capture_output=True, text=True)
        pins = dict(ln.split("=", 1) for ln in p.stdout.split() if "=" in ln)
        check("(c1) tools.rvD2.pin prints H_CONFIG, H_D2 (of record) and H_RVD2",
              p.returncode == 0 and set(pins) == {"H_CONFIG", "H_D2", "H_RVD2"} and pins["H_D2"].startswith(HOOK_OF_RECORD),
              " ".join(f"{k} {v[:12]}" for k, v in pins.items()) or p.stderr.strip()[-200:])

        out_bad = SCRATCH / "rvD2_refused"
        bad = subprocess.run([PY, "-m", "tools.rvD2.run_rvD2", "--task", str(TOY), "--out", str(out_bad), "--model", model, *ONE_RANK,
                              "--force", "--expect-rvd2-hash", "0" * 64], cwd=ROOT, env=env, capture_output=True, text=True)
        check("(c1) a wrong --expect-rvd2-hash is refused before anything starts",
              bad.returncode == 1 and "not the expected" in bad.stderr and not (out_bad / "manifest.json").exists(),
              bad.stderr.strip()[-160:])

        out = SCRATCH / "rvD2_toy_nve"
        log.write_text("")
        r = subprocess.run([PY, "-m", "tools.rvD2.run_rvD2", "--task", str(TOY), "--out", str(out), "--model", model, *ONE_RANK, "--force",
                            "--expect-config-hash", pins.get("H_CONFIG", ""), "--expect-hook-hash", pins.get("H_D2", ""),
                            "--expect-rvd2-hash", pins.get("H_RVD2", "")], cwd=ROOT, env=env, capture_output=True, text=True)
        (SCRATCH / "rvD2_toy_nve.stdout").write_text(r.stdout + r.stderr)
        kinds = [json.loads(ln)["kind"] for ln in log.read_text().splitlines() if ln.strip()]
        m, a = _load(out / "manifest.json"), _load(out / "final" / "answer.json")
        rv = m.get("rvd2") or {}
        ev = _events(out / "events.jsonl")
        v = (a.get("metric") or {}).get("value")
        check("(c1) the run completes (exit 0) and is labelled: arm D2, config_label RVD2, pin H_RVD2",
              r.returncode == 0 and m.get("exit_status") == "completed" and m.get("arm") == ARM_FOR_HARNESS == a.get("arm")
              and m.get("config_label") == CONFIG_LABEL and rv.get("pin_hash") == pins.get("H_RVD2"),
              f"exit {r.returncode}, status {m.get('exit_status')}, label {m.get('config_label')}; {r.stdout.strip()[-200:]}")
        check("(c1) the agent process was mddr_rvD2.worker with copies equal to tools/rvD2/; PrecheckThenVerifyAgent built",
              rv.get("agent_process") == ["-m", f"{PACKAGE_IN_RUN}.worker"] and rv.get("in_run_files_match_pin") is True
              and rv.get("agent_class") == "PrecheckThenVerifyAgent" and rv.get("config_hash_matches_pin") is True
              and rv.get("hook_source_hash_matches_pin") is True and rv.get("files_changed_during_run") is False
              and any(e.get("type") == "arm_variant" and e.get("config_label") == CONFIG_LABEL for e in ev),
              json.dumps({k: rv.get(k) for k in ("agent_process", "agent_class", "in_run_files_match_pin")}))
        nodes = set((m.get("agent_config") or {}).get("graph_nodes") or [])
        check("(c1) the hook and graph of the run: the D2 hook, B0's entry, _precheck and _verify",
              m.get("hook") == "md_doctor.hooks:get_hook" and (m.get("hook_source_hash") or "").startswith(HOOK_OF_RECORD)
              and {"_author", "_precheck", "_verify", "_post_run"} <= nodes and "_load_given_script" not in nodes,
              f"hook hash {(m.get('hook_source_hash') or '')[:12]}, nodes {sorted(nodes)}")
        by_src = (m.get("tokens") or {}).get("by_source") or {}
        check("(c1) requests: the agent's authoring step (1) and the hook's (2: the statement, the correction), all "
              "before the first LAMMPS run (the statement request is made while the script is written, so either "
              "may reach the model first)",
              sorted(kinds) == ["agent_input_script", "hook", "hook"] and kinds[-1] == "hook" and (by_src.get("agent") or {}).get("calls") == 1
              and (by_src.get("hook") or {}).get("calls") == 2, f"stand-in saw {kinds}")
        order = [e.get("type") for e in ev if e.get("type") in ("verify_round", "lammps_run_start", "lammps_run")]
        rounds = _rounds(ev)
        check("(c1) the order of events: the round before the run (revise, applied), then the first LAMMPS run, then D1's round",
              order[:2] == ["verify_round", "lammps_run_start"] and len(rounds) == 2
              and (rounds[0].get("stage"), rounds[0].get("round"), rounds[0].get("action"), rounds[0].get("applied"),
                   rounds[0].get("runs_used"), rounds[0].get("next")) == ("before_run", 1, "revise", True, 0, "run")
              and rounds[1].get("stage") is None and rounds[1].get("round") == 2 and rounds[1].get("action") == "accept",
              f"{order}; round 1: {rounds[0].get('stage') if rounds else None}, {rounds[0].get('action') if rounds else None}")
        scripts = _scripts(out)
        final = (out / "work" / "in.lammps").read_text() if (out / "work" / "in.lammps").is_file() else ""
        ver = m.get("verification") or {}
        check("(c1) LAMMPS ran once, and what it ran is the corrected script (the rewrite with the thermostat put back): "
              "the script with the nve line was never run",
              len(scripts) == 1 and scripts[0] == final and final.startswith(MARKER) and "thermo          500" in final
              and "nvt temp 1.0 1.0" in final and NVE_LINE not in final and (m.get("lammps") or {}).get("runs") == 1
              and ver.get("revisions") == 1 and ver.get("rounds") == 2 and not m.get("hook_errors") and not ver.get("unresolved")
              and not ver.get("unrequested_changes"),
              f"{len(scripts)} LAMMPS run(s), revisions {ver.get('revisions')}, rounds {ver.get('rounds')}, hook_errors {m.get('hook_errors')}")
        made = next((e for e in ev if e.get("type") == "hook_event" and e.get("kind") == "before_run"), {})
        failing = [c["check"] for c in ((rounds[0].get("evidence") or {}).get("checks") or []) if c.get("verdict") == "fail"] if rounds else []
        check("(c1) the finding before the run is the ensemble check's; the checks that read the log waited",
              failing == ["ensemble"] and "ensemble" in (made.get("made") or []) and "temperature" in (made.get("waiting") or []),
              f"failing {failing}; made before the run {made.get('made')}")
        check("(c1) the answer: declared broken, ensemble_thermostat, value within the toy tolerance; D1 after the run: "
              "after the correction no check fails",
              a.get("declared_broken") is True and a.get("fault_family") == "ensemble_thermostat" and v is not None
              and abs(v - REF["reference"]) <= REF["tolerance"] and "After the correction no check fails" in (rounds[1].get("diagnosis") or ""),
              f"value {v} (reference {REF['reference']} +/- {REF['tolerance']})")

        head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        sc = subprocess.run([PY, "suite/score.py", "--run", str(out), "--private", str(PRIVATE), "--expect-config-hash",
                             pins.get("H_CONFIG", ""), "--expect-hook-hash", pins.get("H_D2", ""), "--expect-git-commit", head,
                             "--out", str(SCRATCH / "rvD2_toy_nve.score.json")], cwd=ROOT, env=env, capture_output=True, text=True)
        s = json.loads(sc.stdout) if sc.returncode == 0 and sc.stdout.strip().startswith("{") else {}
        mc = s.get("manifest_checks") or {}
        check("(c1) scored by suite/score.py (mddr.score/8): no failed or unchecked manifest check, within tolerance, "
              "reproduces", s.get("schema") == "mddr.score/8" and s.get("arm") == ARM_FOR_HARNESS and mc.get("failed") == []
              and mc.get("not_checked") == [] and s.get("within_tolerance") is True and s.get("reproduces") is True,
              json.dumps({k: s.get(k) for k in ("arm", "completed", "within_tolerance", "reproduces", "repaired",
                                                "repaired_strict", "flagged")} | {"failed": mc.get("failed"),
                                                                                  "not_checked": mc.get("not_checked")})
              if s else sc.stderr.strip()[-300:])
    finally:
        _stop(fake)

    # ---- (c2): a rewrite whose fault only the run shows; RVD2 against RVG1 on the same stand-in ----------------
    port = free_port()
    fake = _start_fake(port, log, "rewrite")
    env = _env(port)
    try:
        out2, outg = SCRATCH / "rvD2_toy_rewrite", SCRATCH / "rvG1_toy_rewrite"
        log.write_text("")
        r2 = subprocess.run([PY, "-m", "tools.rvD2.run_rvD2", "--task", str(TOY), "--out", str(out2), "--model", model, *ONE_RANK,
                             "--force"], cwd=ROOT, env=env, capture_output=True, text=True)
        kinds2 = [json.loads(ln)["kind"] for ln in log.read_text().splitlines() if ln.strip()]
        log.write_text("")
        rg = subprocess.run([PY, "-m", "tools.rvG1.run_rvG1", "--task", str(TOY), "--out", str(outg), "--model", model, *ONE_RANK,
                             "--force"], cwd=ROOT, env=env, capture_output=True, text=True)
        kindsg = [json.loads(ln)["kind"] for ln in log.read_text().splitlines() if ln.strip()]
        m2, a2, ev2 = _load(out2 / "manifest.json"), _load(out2 / "final" / "answer.json"), _events(out2 / "events.jsonl")
        mg, ag, evg = _load(outg / "manifest.json"), _load(outg / "final" / "answer.json"), _events(outg / "events.jsonl")
        r2s, rgs = _rounds(ev2), _rounds(evg)
        s2, sg = _scripts(out2), _scripts(outg)
        check("(c2) both runs complete: RVD2 (arm D2) and RVG1 (arm D1) on the same stand-in",
              r2.returncode == 0 and rg.returncode == 0 and m2.get("exit_status") == mg.get("exit_status") == "completed"
              and m2.get("config_label") == CONFIG_LABEL and mg.get("config_label") == "RVG1",
              f"RVD2 exit {r2.returncode} {m2.get('exit_status')}, RVG1 exit {rg.returncode} {mg.get('exit_status')}; "
              f"{(r2.stdout + r2.stderr).strip()[-200:]}")
        check("(c2) the step before the run finds nothing and changes nothing: accept, not applied, no revision, the first "
              "LAMMPS run is the agent's rewrite as written",
              len(r2s) == 3 and (r2s[0].get("stage"), r2s[0].get("action"), r2s[0].get("applied"), r2s[0].get("declared_broken"))
              == ("before_run", "accept", False, False) and len(s2) == 2 and s2[0].startswith(MARKER) and "nvt temp 2.0 2.0" in s2[0]
              and s2[0] == (sg[0] if sg else None),
              f"{len(r2s)} rounds, {len(s2)} LAMMPS runs")
        same_script = bool(s2) and s2 == sg and (out2 / "work" / "in.lammps").read_text() == (outg / "work" / "in.lammps").read_text()
        check("(c2) the same LAMMPS runs and the same final script as RVG1 (run 1 the rewrite, run 2 D1's correction)",
              same_script and (m2.get("lammps") or {}).get("runs") == (mg.get("lammps") or {}).get("runs") == 2
              and "nvt temp 1.0 1.0" in s2[-1], f"RVD2 {len(s2)} runs, RVG1 {len(sg)} runs")
        check("(c2) the same requests as RVG1, in number and kind (the statement is read before the run, not after it)",
              sorted(kinds2) == sorted(kindsg) == ["agent_input_script", "hook", "hook"] and kinds2[-1] == kindsg[-1] == "hook",
              f"RVD2 {kinds2}, RVG1 {kindsg}")
        keys = ("action", "applied", "unresolved", "reason", "next", "files", "declared_broken", "fault_family", "diagnosis",
                "analysis_status", "analysis_value")
        after2 = [{k: e.get(k) for k in keys} for e in r2s[1:]]
        afterg = [{k: e.get(k) for k in keys} for e in rgs]
        checks2 = [[(c["check"], c["verdict"], c["summary"]) for c in (e.get("evidence") or {}).get("checks", [])] for e in r2s[1:]]
        checksg = [[(c["check"], c["verdict"], c["summary"]) for c in (e.get("evidence") or {}).get("checks", [])] for e in rgs]
        check("(c2) D1's rounds after the run are RVG1's: the same decisions, texts, files, and every check's verdict and summary",
              len(afterg) == 2 and after2 == afterg and checks2 == checksg,
              f"RVD2 rounds after the run {[x['action'] for x in after2]}, RVG1 {[x['action'] for x in afterg]}")
        v2, vg = (a2.get("metric") or {}).get("value"), (ag.get("metric") or {}).get("value")
        check("(c2) the same answer as RVG1: declared broken, ensemble_thermostat, the same value, the same changed files",
              a2.get("declared_broken") is True is ag.get("declared_broken") and a2.get("fault_family") == ag.get("fault_family")
              == "ensemble_thermostat" and v2 is not None and v2 == vg and a2.get("changed_files") == ag.get("changed_files")
              and abs(v2 - REF["reference"]) <= REF["tolerance"],
              f"RVD2 {v2}, RVG1 {vg}")
        ver2, verg = m2.get("verification") or {}, mg.get("verification") or {}
        check("(c2) revisions as RVG1 (1); rounds one more (the round before the run); no hook error, nothing changed "
              "outside a decision",
              ver2.get("revisions") == verg.get("revisions") == 1 and ver2.get("rounds") == verg.get("rounds", 0) + 1 == 3
              and not m2.get("hook_errors") and not ver2.get("unrequested_changes") and not ver2.get("unresolved"),
              f"RVD2 revisions {ver2.get('revisions')} rounds {ver2.get('rounds')}; RVG1 revisions {verg.get('revisions')} rounds {verg.get('rounds')}")

        out_b0 = SCRATCH / "b0_toy"
        rb = subprocess.run([PY, "-m", "harness.run_task", "--arm", "B0", "--task", str(TOY), "--out", str(out_b0), "--model",
                             model, *ONE_RANK, "--force"], cwd=ROOT, env=env, capture_output=True, text=True)
        mb = _load(out_b0 / "manifest.json")
        cb, cr = mb.get("agent_config") or {}, m2.get("agent_config") or {}
        check("(c2) B0 on the same stand-in: the same agent_config hash as the RVD2 run; graphs differ by _precheck and "
              "_verify only",
              mb.get("exit_status") == "completed" and cb.get("hash") == cr.get("hash") and cb.get("hash")
              and set(cr.get("graph_nodes") or []) - set(cb.get("graph_nodes") or []) == {"_precheck", "_verify"}
              and set(cb.get("graph_nodes") or []) <= set(cr.get("graph_nodes") or []),
              f"B0 {str(cb.get('hash'))[:12]}, RVD2 {str(cr.get('hash'))[:12]}; B0 exit {rb.returncode}")
    finally:
        _stop(fake)


# -- (c3), (c4): the overlaps against the same arm without them --------------------------------------------------------
ROUND_KEYS = ("round", "stage", "action", "applied", "unresolved", "reason", "next", "files", "declared_broken", "fault_family",
              "diagnosis", "analysis_status", "analysis_value", "revisions_done")
SCORE_KEYS = ("arm", "completed", "within_tolerance", "reproduces", "repaired", "repaired_strict", "flagged", "declared_broken",
              "fault_family", "value")


def _d2_run(name: str, env: dict, log: Path, *extra: str) -> dict:
    out = SCRATCH / name
    log.write_text("")
    t0 = time.time()
    r = subprocess.run([PY, "-m", "tools.rvD2.run_rvD2", "--task", str(TOY), "--out", str(out), "--model",
                        "harness/models/qwen.json", *ONE_RANK, "--force", *extra], cwd=ROOT, env=env, capture_output=True, text=True)
    wall = round(time.time() - t0, 1)
    ev = _events(out / "events.jsonl")
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    sc = subprocess.run([PY, "suite/score.py", "--run", str(out), "--private", str(PRIVATE), "--expect-git-commit", head,
                         "--out", str(SCRATCH / f"{name}.score.json")], cwd=ROOT, env=env, capture_output=True, text=True)
    score = json.loads(sc.stdout) if sc.returncode == 0 and sc.stdout.strip().startswith("{") else {}
    rounds = _rounds(ev)
    return {"rc": r.returncode, "tail": (r.stdout + r.stderr).strip()[-200:], "wall": wall, "events": ev,
            "manifest": _load(out / "manifest.json"), "answer": _load(out / "final" / "answer.json"), "score": score,
            "kinds": [json.loads(ln)["kind"] for ln in log.read_text().splitlines() if ln.strip()],
            "scripts": _scripts(out), "final": (out / "work" / "in.lammps").read_text() if (out / "work" / "in.lammps").is_file() else "",
            "rounds": [{k: e.get(k) for k in ROUND_KEYS} for e in rounds],
            "runs_used": [e.get("runs_used") for e in rounds],
            "checks": [[(c["check"], c["verdict"], c["summary"]) for c in (e.get("evidence") or {}).get("checks", [])] for e in rounds],
            "overlap": [(e.get("what"), e.get("phase")) for e in ev if e.get("type") == "overlap"]}


def _same_outcome(a: dict, b: dict) -> bool:
    """The same decisions round by round (with every check's verdict and summary), final script, answer and score."""
    return (a["rounds"] == b["rounds"] and a["checks"] == b["checks"] and a["final"] == b["final"] and bool(a["final"])
            and a["answer"].get("declared_broken") == b["answer"].get("declared_broken")
            and a["answer"].get("fault_family") == b["answer"].get("fault_family")
            and a["answer"].get("metric") == b["answer"].get("metric") and a["answer"].get("changed_files") == b["answer"].get("changed_files")
            and {k: a["score"].get(k) for k in SCORE_KEYS} == {k: b["score"].get(k) for k in SCORE_KEYS} and bool(a["score"]))


def _first(ev: list[dict], pred) -> float | None:
    return next((e.get("time") for e in ev if pred(e)), None)


def _fake_for(case_author: str, port: int, log: Path) -> subprocess.Popen:
    """A fresh stand-in per run (it counts its authoring replies), whose conditions say the sample is a liquid."""
    log.write_text("")
    fake = subprocess.Popen([PY, str(ROOT / "tools" / "rvD2" / "fake_model.py"), "--port", str(port), "--script",
                             str(TOY / "in.lammps"), "--log", str(log), "--author", case_author, "--phase", "liquid"], cwd=ROOT)
    for _ in range(50):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1)
            break
        except OSError:
            time.sleep(0.2)
    return fake


def overlap_checks() -> None:
    """The arm's three settings on the same stand-in: the statement request early (the default, named with
    --no-early-diagnostic), no overlap (--no-overlap), and both overlaps (--early-diagnostic)."""
    log = SCRATCH / "fake_model.log"
    settings = (("statement", "--no-early-diagnostic"), ("none", "--no-overlap"), ("both", "--early-diagnostic"))
    for case, author in (("c3", "rewrite"), ("c4", "crash")):
        got = {}
        for name, flag in settings:
            port = free_port()
            fake = _fake_for(author, port, log)
            try:
                got[name] = _d2_run(f"rvD2_{case}_{name}", _env(port), log, flag)
            finally:
                _stop(fake)
        st, off, on = got["statement"], got["none"], got["both"]
        blocks = {n: (g["manifest"].get("rvd2") or {}) for n, g in got.items()}
        check(f"({case}) the three runs complete; the manifests say which overlaps each had, and the three pins differ",
              all(g["rc"] == 0 and g["manifest"].get("exit_status") == "completed" and not g["manifest"].get("hook_errors") for g in got.values())
              and [(blocks[n].get("overlap"), blocks[n].get("early_diagnostic")) for n in ("statement", "none", "both")]
              == [(True, False), (False, False), (True, True)]
              and len({blocks[n].get("pin_hash") for n in blocks}) == 3 and all(blocks[n].get("pin_hash") for n in blocks),
              "; ".join(f"{n}: exit {g['rc']} {g['manifest'].get('exit_status')}" for n, g in got.items()) + f"; {st['tail'][-100:]}")

        # ---- the statement request early, against no overlap ----------------------------------------------------------
        runs_st, runs_off = (st["manifest"].get("lammps") or {}).get("runs"), (off["manifest"].get("lammps") or {}).get("runs")
        check(f"({case}) statement request early against no overlap: the same decisions round by round (every check's verdict "
              "and summary), revisions, final script, answer and score",
              _same_outcome(st, off) and (st["manifest"].get("verification") or {}).get("revisions")
              == (off["manifest"].get("verification") or {}).get("revisions"),
              f"rounds {[r['action'] for r in st['rounds']]} / {[r['action'] for r in off['rounds']]}; "
              f"value {(st['answer'].get('metric') or {}).get('value')} / {(off['answer'].get('metric') or {}).get('value')}; "
              f"score {json.dumps({k: st['score'].get(k) for k in ('within_tolerance', 'repaired', 'repaired_strict')})}")
        check(f"({case}) statement request early against no overlap: the same requests in number and kind, the same LAMMPS "
              "runs (number, scripts, and the run counts D1 saw at each round)",
              sorted(st["kinds"]) == sorted(off["kinds"]) and st["kinds"][2:] == off["kinds"][2:] and len(st["kinds"]) >= 3
              and runs_st == runs_off == (3 if case == "c3" else 4) and st["scripts"] == off["scripts"] and st["runs_used"] == off["runs_used"],
              f"requests {st['kinds']} / {off['kinds']}; LAMMPS runs {runs_st} / {runs_off}; counts at the rounds "
              f"{st['runs_used']} / {off['runs_used']}; wall {st['wall']} s / {off['wall']} s")
        ev = st["events"]
        t_req = _first(ev, lambda e: e.get("type") == "llm_request_start" and e.get("source") == "hook")
        t_auth_end = _first(ev, lambda e: e.get("type") == "llm_call" and e.get("source") == "agent")
        check(f"({case}) statement request early: it was started before the agent's rewrite request ended (without the "
              "overlap it starts after), and nothing of the early diagnostic happened: no such event, and D1's diagnostic "
              "run was made in its round, after the first run had ended",
              st["overlap"] == [("conditions", "start"), ("conditions", "end"), ("conditions", "joined")]
              and t_req is not None and t_auth_end is not None and t_req <= t_auth_end and not off["overlap"]
              and (_first(off["events"], lambda e: e.get("type") == "llm_request_start" and e.get("source") == "hook") or 0)
              >= (_first(off["events"], lambda e: e.get("type") == "llm_call" and e.get("source") == "agent") or 1e18)
              and _no_two_runs_at_once(ev) and _no_two_runs_at_once(off["events"]),
              f"overlap events with the setting: {st['overlap']}; without: {off['overlap']}")

        # ---- both overlaps, against no overlap --------------------------------------------------------------------------
        check(f"({case}) both overlaps against no overlap: the same decisions round by round, revisions, final script, answer "
              "and score; the same requests in number and kind",
              _same_outcome(on, off) and sorted(on["kinds"]) == sorted(off["kinds"]) and on["kinds"][2:] == off["kinds"][2:],
              f"rounds {[r['action'] for r in on['rounds']]} / {[r['action'] for r in off['rounds']]}; requests {on['kinds']}")
        diag = [p for w, p in on["overlap"] if w == "diagnostic"]
        runs_on = (on["manifest"].get("lammps") or {}).get("runs")
        if case == "c3":
            check("(c3) both overlaps: the early diagnostic run started while the first LAMMPS run was going, and D1 was given "
                  "its result (used); LAMMPS runs and the run counts D1 saw are as without the overlaps",
                  diag == ["planned", "start", "end", "used"] and not _no_two_runs_at_once(on["events"]) and runs_on == runs_off == 3
                  and on["runs_used"] == off["runs_used"] and on["scripts"] == off["scripts"],
                  f"{diag}; LAMMPS runs {runs_on} / {runs_off}; counts at the rounds {on['runs_used']} / {off['runs_used']}; "
                  f"wall {on['wall']} s with both, {st['wall']} s with the statement request early, {off['wall']} s without")
        else:
            first = next((e for e in on["events"] if e.get("type") == "lammps_run"), {})
            check("(c4) both overlaps: the first LAMMPS run failed, the early diagnostic run was discarded, and D1's own was "
                  "made for the fixed script; one LAMMPS run more than without the overlaps, none refused",
                  diag == ["planned", "start", "end", "discarded"] and runs_on == (runs_off or 0) + 1 == 5
                  and (on["manifest"].get("lammps") or {}).get("refused_over_budget") == 0
                  and any(e.get("type") == "lammps_run" and e.get("returncode") not in (0, None) for e in on["events"]),
                  f"{diag}; LAMMPS runs {runs_on} / {runs_off}; first run returncode {first.get('returncode')} after {first.get('seconds')} s")


def _no_two_runs_at_once(ev: list[dict]) -> bool:
    """Whether every LAMMPS run of the event log ended before the next one started."""
    open_runs = 0
    for e in ev:
        if e.get("type") == "lammps_run_start":
            if open_runs:
                return False
            open_runs += 1
        elif e.get("type") == "lammps_run":
            open_runs = max(0, open_runs - 1)
    return True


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
    overlap_checks()
    if "--with-existing" in sys.argv:
        existing_checks()
    passed = sum(ok for _, ok, _ in RESULTS)
    print(f"tools.rvD2.checks: {passed} of {len(RESULTS)} passed")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
