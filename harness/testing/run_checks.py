"""Self-checks of the harness on the toy task: the hook loop, the guards, the sandbox and the records.

    python -m harness.testing.run_checks            # from the project root, with the mddr environment's Python
    python -m harness.testing.run_checks --replies-only     # only the checks of 2026-11-27 (reply handling)
    python -m harness.testing.run_checks --recheck2-only    # only the checks added after R1 re-check 2
    python -m harness.testing.run_checks --recheck3-only    # only the checks added after R1 re-check 3
    python -m harness.testing.run_checks --recheck4-only    # only the checks added after R1 re-check 4
    python -m harness.testing.run_checks --hosted-only      # only the checks of the course-API path (2026-11-29)
    python -m harness.testing.run_checks --configs-only     # the hosted configurations against ports.sh (no LAMMPS)

No real model is needed: a fake OpenAI-compatible server (harness/testing/fake_openai.py) stands in where a check
needs model replies, and the key is a dummy. Each check is one or more `harness.run_task` runs in
harness/_scratch/checks/. That folder is read-denied and write-denied inside a run, with each run's own folder
allowed back, which is exactly how a run directory under runs/ is treated, so every check also exercises that.
Takes about ten minutes; run it alone (one scratch folder). Exit status 0 when every check passes. Each check names
the R1 finding, or the R1 re-check finding ("R1 re-check N", "R1 re-check 2 N"), it covers.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOY = ROOT / "harness" / "toy" / "tasks" / "toy_lj_temperature"
OUT = ROOT / "harness" / "_scratch" / "checks"
TASKS = OUT / "_tasks"
REF = json.loads((ROOT / "harness" / "toy" / "private" / "toy_lj_temperature" / "reference.json").read_text())
BROKEN_MEAN = sum(REF["broken_values"]) / len(REF["broken_values"])
KEY_ENV = "MDDR_QWEN_API_KEY"
DUMMY_KEY = "dummy-value-for-harness-self-checks"         # not a key; a run must still never leak it
CALLER_SECRET = "CS2680_API_KEY"                           # a credential in the caller's environment (R1 re-check, 5)
DUMMY_CALLER_SECRET = "dummy-course-key-for-harness-self-checks"

results: list[bool] = []


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def make_task(name: str, *, edit=None, extra: dict | None = None, drop=()) -> Path:
    d = TASKS / name
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    for f in ("task.json", "in.lammps", "analyze.py"):
        if f not in drop:
            shutil.copy2(TOY / f, d / f)
    if edit:
        (d / "in.lammps").write_text(edit((d / "in.lammps").read_text()))
    for rel, text in (extra or {}).items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(text)
    return d


# A batch driver that stays in run_task's process group, as a Python loop would: its starting environment carries the
# caller's course key (a dummy), so a process of the run that can read it shows (R1 re-check 2, finding 3).
DRIVER = "import subprocess, sys; sys.exit(subprocess.run(sys.argv[1:]).returncode)"


def read_events(path: Path) -> list[dict]:
    """The event log's events; blank lines and lines that are not JSON objects are skipped (since R1 re-check 2
    every event line starts with a newline)."""
    out = []
    if not path.is_file():
        return out
    for ln in path.read_text(errors="replace").splitlines():
        try:
            obj = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def run(name: str, *extra: str, arm: str = "B1", task: Path = TOY, model: str = "harness/models/qwen.json", env=None,
        driver: bool = False):
    out = OUT / name
    cmd = [sys.executable, "-m", "harness.run_task", "--arm", arm, "--task", str(task), "--out", str(out),
           "--model", model, "--force", *extra]
    if driver:
        cmd = [sys.executable, "-c", DRIVER, *cmd]
    proc = subprocess.run(cmd, cwd=ROOT, env=env or ENV, capture_output=True, text=True)
    load = lambda p: json.loads(p.read_text()) if p.is_file() else {}   # noqa: E731
    m, a = load(out / "manifest.json"), load(out / "final" / "answer.json")
    return proc, m, a, read_events(out / "events.jsonl")


def hook_event(events, kind):
    return next((e for e in events if e.get("type") == "hook_event" and e.get("kind") == kind), {})


def own_lammps(run_id: str) -> list[str]:
    """LAMMPS processes whose working directory is in this run's box (<sandbox root>/<run_id>/). Other sessions may
    be running LAMMPS on the same machine at the same time; those are not this check's business."""
    pids = subprocess.run(["pgrep", "-f", str(Path(sys.prefix) / "bin" / "lmp")], capture_output=True, text=True).stdout.split()
    mine = []
    for pid in pids:
        out = subprocess.run(["lsof", "-a", "-p", pid, "-d", "cwd", "-Fn"], capture_output=True, text=True).stdout
        if any(line.startswith("n") and f"/{run_id}/" in line + "/" for line in out.splitlines()):
            mine.append(pid)
    return mine


def check(name: str, ok: bool, detail: str = ""):
    results.append(bool(ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}{': ' + detail if detail else ''}", flush=True)


def main() -> int:
    global ENV
    OUT.mkdir(parents=True, exist_ok=True)
    TASKS.mkdir(parents=True, exist_ok=True)
    port, other_port = free_port(), free_port()
    fake_log = OUT / "fake_server.log"
    fake_log.write_text("")
    fake = subprocess.Popen([sys.executable, "-m", "harness.testing.fake_openai", "--port", str(port), "--script",
                             str(TOY / "in.lammps"), "--log", str(fake_log)], cwd=ROOT)
    listener = socket.socket()
    listener.bind(("127.0.0.1", other_port))
    listener.listen(5)
    ENV = {k: v for k, v in os.environ.items() if not k.startswith("MDDR_")}
    ENV.update({KEY_ENV: DUMMY_KEY, "MDDR_QWEN_BASE_URL": f"http://127.0.0.1:{port}/v1",
                CALLER_SECRET: DUMMY_CALLER_SECRET})     # stands in for the course key a caller may carry
    try:
        from harness.sandbox import default_sandbox_root
        base = default_sandbox_root()
    except ImportError:                     # (a harness from before R1: same default as it used)
        base = Path(tempfile.gettempdir()) / "mddr-sandbox"
    other_box = base / "zz_check_other_run"
    other_box.mkdir(parents=True, exist_ok=True)
    (other_box / "secret.txt").write_text("another run's file\n")
    decoy = OUT / "decoy" / "private"
    decoy.mkdir(parents=True, exist_ok=True)
    (decoy / "secret.txt").write_text("decoy private file\n")
    time.sleep(1.0)
    try:
        if "--replies-only" in sys.argv:            # just the checks of the reply handling and the crash-fix fields
            reply_checks()
            print(f"\n{sum(results)}/{len(results)} checks passed")
            return 0 if all(results) else 1
        if "--recheck2-only" in sys.argv:           # just the checks added after R1 re-check 2 (needs b1_noop first)
            run("b1_noop")
            recheck2(port, decoy)
            print(f"\n{sum(results)}/{len(results)} checks passed")
            return 0 if all(results) else 1
        if "--recheck3-only" in sys.argv:           # just the checks added after R1 re-check 3
            recheck3()
            print(f"\n{sum(results)}/{len(results)} checks passed")
            return 0 if all(results) else 1
        if "--recheck4-only" in sys.argv:           # just the checks added after R1 re-check 4
            recheck4()
            print(f"\n{sum(results)}/{len(results)} checks passed")
            return 0 if all(results) else 1
        if "--configs-only" in sys.argv:            # the hosted configurations against env/course/ports.sh (no LAMMPS)
            hosted_configs()
            print(f"\n{sum(results)}/{len(results)} checks passed")
            return 0 if all(results) else 1
        if "--hosted-only" in sys.argv:             # just the checks of the course-API path (2026-11-29, -30)
            hosted()
            hosted_claude()
            print(f"\n{sum(results)}/{len(results)} checks passed")
            return 0 if all(results) else 1
        return checks(port, other_port, decoy, other_box, fake_log, fake.pid)
    finally:
        fake.send_signal(signal.SIGTERM)
        listener.close()
        shutil.rmtree(other_box, ignore_errors=True)


def checks(port, other_port, decoy, other_box, fake_log, fake_pid=0) -> int:
    # -- the hook loop (unchanged behaviour) -------------------------------------------------------------------
    p, m, a, _ = run("b1_noop")
    v = a.get("metric", {}).get("value")
    check("B1 (no-op hook): the given script verbatim, one LAMMPS run, no model call",
          p.returncode == 0 and m["exit_status"] == "completed" and m["lammps"]["runs"] == 1 and m["tokens"]["calls"] == 0
          and a["changed"] is False and a["declared_broken"] is None and v is not None and abs(v - BROKEN_MEAN) < 0.05,
          f"value {v} (the given script's value is about {BROKEN_MEAN:.3f}; the reference is {REF['reference']})")
    first = (OUT / "b1_noop" / "lammps_runs" / "01" / "in.lammps").read_bytes()
    check("verbatim entry: the first LAMMPS run's script is byte-identical to the given one", first == (TOY / "in.lammps").read_bytes())

    p, m, a, _ = run("hook_fix", "--hook", "harness.testing.hooks:ToyScriptedFix")
    v = a.get("metric", {}).get("value")
    check("revise + rerun: the scripted fix is applied and verified; value within the toy tolerance",
          m["exit_status"] == "completed" and m["lammps"]["runs"] == 2 and m["verification"]["revisions"] == 1
          and a["changed_files"] == ["in.lammps"] and a["declared_broken"] is True and a["fault_family"] == "ensemble_thermostat"
          and v is not None and abs(v - REF["reference"]) <= REF["tolerance"], f"value {v}, reference {REF['reference']} +/- {REF['tolerance']}")
    rr = subprocess.run([sys.executable, "-m", "harness.rerun", "--run", str(OUT / "hook_fix")], cwd=ROOT, env=ENV, capture_output=True, text=True)
    r = json.loads(rr.stdout) if rr.returncode == 0 else {}
    check("harness.rerun reproduces the reported value, under the same sandbox and guard", rr.returncode == 0 and r.get("abs_diff") == 0.0,
          f"reported {r.get('reported')}, rerun {r.get('rerun')}")

    p, m, a, _ = run("hook_analysis_only", "--hook", "harness.testing.hooks:AnalysisOnlyRevision")
    check("analysis-only revision: analyze.py replaced, no extra LAMMPS run",
          m["lammps"]["runs"] == 1 and m["verification"]["revisions"] == 1 and a["changed_files"] == ["analyze.py"]
          and a["metric_extra"].get("revised") is True)

    p, m, a, _ = run("hook_always_revise", "--hook", "harness.testing.hooks:AlwaysRevise")
    check("revision limit: a hook that never accepts is stopped after max_revisions (3)",
          m["exit_status"] == "completed" and m["verification"]["revisions"] == 3 and m["verification"]["rounds"] == 4
          and m["verification"]["unresolved"] is True and m["lammps"]["runs"] == 4)

    p, m, a, _ = run("hook_extra_runs", "--hook", "harness.testing.hooks:UsesExtraRuns", "--run-budget", "3")
    check("shared run budget: diagnostic runs count, and the run beyond the budget is refused",
          m["lammps"]["runs"] == 3 and m["lammps"]["refused_over_budget"] == 1)

    p, m, a, _ = run("hook_raises", "--hook", "harness.testing.hooks:Raises")
    check("a hook that raises does not take the run down; the error is recorded",
          m["exit_status"] == "completed" and len(m["hook_errors"]) == 1 and a["metric_status"] == "ok")

    # -- finding 5 and 6: stale budget, diagnosis kept -------------------------------------------------------
    p, m, a, ev = run("stale_budget", "--hook", "harness.testing.hooks:StaleBudget", "--run-budget", "3")
    rounds = m["verification"]["detail"]
    check("R1-5: a revision asked for after diagnostic runs used the budget is not written, and is recorded as unresolved",
          m["exit_status"] == "completed" and a["changed"] is False and m["verification"]["unresolved"] is True
          and rounds and rounds[0]["applied"] is False and "budget" in (rounds[0].get("reason") or ""),
          f"exit {m.get('exit_status')}, changed {a.get('changed_files')}, round 1 {rounds[0] if rounds else None}")
    check("R1-6: the hook's diagnosis reaches answer.json even when no round ends in an applied accept",
          a["declared_broken"] is True and a["fault_family"] == "ensemble_thermostat" and a["diagnosis_source"] == "hook",
          f"declared {a.get('declared_broken')}, family {a.get('fault_family')}")

    # -- finding 7: run status in answer.json -----------------------------------------------------------------
    p, m, a, _ = run("lammps_timeout", "--lammps-timeout", "1", "--run-budget", "1")
    check("R1-7: a LAMMPS run over its limit: answer.json carries exit_status lammps_failed and return code 124",
          a.get("exit_status") == "lammps_failed" and a.get("last_lammps_returncode") == 124 and m["lammps"]["timed_out"] == 1,
          f"answer exit_status {a.get('exit_status')}, last rc {a.get('last_lammps_returncode')}")
    long_task = make_task("long_run", edit=lambda s: s.replace("run             20000", "run             200000000"))
    p, m, a, _ = run("task_timeout_mid_run", "--task-timeout", "12", task=long_task)
    left = own_lammps(m.get("run_id") or "toy_lj_temperature__B1")
    interrupted = [r for r in m.get("lammps", {}).get("detail", []) if r.get("interrupted")]
    check("R1-7: task timeout in the middle of a LAMMPS run: answer.json says task_timeout; no LAMMPS rank outlives run_task;"
          " the interrupted run is in the manifest",
          p.returncode == 2 and a.get("exit_status") == "task_timeout" and not left and len(interrupted) == 1,
          f"answer exit_status {a.get('exit_status')}, leftover lmp {len(left)}, interrupted runs recorded {len(interrupted)}")

    # -- finding 1 and 9: isolation -----------------------------------------------------------------------------
    cfg = {"decoy_private_dir": str(decoy), "other_run_file": str(OUT / "b1_noop" / "manifest.json"),
           "other_box_file": str(other_box / "secret.txt"), "session_scratch_dir": f"/private/tmp/claude-{os.getuid()}",
           "write_target": str(OUT / "written_from_a_run.txt"), "model_port": port, "other_port": other_port,
           "key_env_name": KEY_ENV, "user_temp_dir": str(other_box.parent.parent), "sandbox_root": str(other_box.parent),
           "other_task_dir": str(ROOT / "suite" / "tasks" / "t02"), "caller_secret_name": CALLER_SECRET,
           "outside_pid": fake_pid}
    iso_task = make_task("isolation", extra={"checks_config.json": json.dumps(cfg)})
    p, m, a, ev = run("isolation", "--hook", "harness.testing.hooks:IsolationChecks", task=iso_task)
    iso = hook_event(ev, "isolation_checks")
    reads = iso.get("read", {})
    check("R1-1: private files, .git, session archive, other runs, other boxes, the session scratch area and ~/.ssh are unreadable",
          bool(reads) and all(v.startswith("denied") for v in reads.values()), json.dumps(reads))
    check("R1-1: a read-denied folder cannot be renamed out of the way", str(iso.get("rename_denied_folder", "")).startswith("denied"),
          str(iso.get("rename_denied_folder")))
    w = iso.get("write", {})
    check("R1-1: no writes into the repository, harness/_scratch or the home directory; the run's own folder is writable",
          bool(w) and all(v.startswith("denied") for k, v in w.items() if "own" not in k) and w.get("into the run's own working directory") == "allowed",
          json.dumps(w))
    net = iso.get("network", {})
    check("R1-1: outbound network only to the model endpoint (another loopback port, an outside address and DNS are refused; ssh fails)",
          net.get("the model endpoint") == "allowed" and all(v.startswith("denied") for k, v in net.items() if k != "the model endpoint")
          and str(iso.get("ssh cs2680", "")).startswith("failed"), json.dumps(net) + f"; ssh: {iso.get('ssh cs2680')}")
    check("R1-1: LAMMPS with 4 MPI processes runs under the network rules (ranks on shared memory, PMIx on an allowed port)",
          m.get("lammps", {}).get("last_main_returncode") == 0)
    key = iso.get("key", {})
    check("R1-9: the model key is in neither the worker's environment nor the kernel records of the worker and of run_task",
          key and not any(key.values()), json.dumps(key))
    leaked = [str(f.relative_to(OUT)) for f in (OUT / "isolation").rglob("*") if f.is_file() and DUMMY_KEY.encode() in f.read_bytes()]
    check("R1-9 (already true at R1, kept as a guard): the key appears in no file of the run directory", not leaked, ", ".join(leaked))
    recheck_isolation(iso, m)

    p, m, a, ev = run("isolation_control", "--hook", "harness.testing.hooks:IsolationChecks", "--no-kernel-sandbox", task=iso_task)
    iso_c = hook_event(ev, "isolation_checks")
    check("control: without the kernel sandbox the same private read succeeds, and the manifest says the sandbox was off",
          m["isolation"]["kernel_sandbox"] is False and iso_c.get("read", {}).get("decoy private file") == "allowed")

    try:
        from harness.sandbox import policy, profile_text

        prof = profile_text(policy(OUT / "x", Path("/private/var/folders/x/T/mddr-sandbox/box"), ROOT / "suite" / "tasks" / "t1",
                                   {"base_url": "http://127.0.0.1:30030/v1"}))
    except Exception as e:  # noqa: BLE001
        prof = f"(no policy: {type(e).__name__})"
    check("R1-1: suite/ is read-denied, with only the public folder of the task being run allowed back",
          f'(deny file-read* (subpath "{ROOT / "suite"}"))' in prof and f'(allow file-read* (subpath "{ROOT / "suite" / "tasks" / "t1"}"))' in prof
          and "suite/tasks/t2" not in prof)

    recheck_records_and_processes()

    # -- finding 3: the run's records --------------------------------------------------------------------------
    p, m, a, ev = run("tamper_records", "--hook", "harness.testing.hooks:TamperRecords")
    t = hook_event(ev, "tamper_records")
    check("R1-3: the event log cannot be truncated, edited, deleted, renamed or unflagged; given/ and bin/guard.json are read-only",
          bool(t) and all(v.startswith("denied") for k, v in t.items() if k not in ("type", "time", "kind", "round")), json.dumps(t))
    check("R1-3: an edit made behind the harness's back is still reported as a change; run count and given/ copy intact",
          a.get("changed_files") == ["in.lammps"] and m["lammps"]["runs"] == 1 and m.get("records", {}).get("given_copy_intact") is True
          and m.get("records", {}).get("events_append_only") is True and m.get("records", {}).get("run_events_match_snapshots") is True,
          f"changed {a.get('changed_files')}, runs {m['lammps']['runs']}, records {m.get('records', {}).get('given_copy_intact')}")
    check("hook side effects: the unrequested edit is recorded in the manifest",
          any("in.lammps" in s["files"] for s in m["verification"].get("unrequested_changes", [])))

    # -- finding 4: the guard ----------------------------------------------------------------------------------
    p, m, a, ev = run("guard_checks", "--hook", "harness.testing.hooks:GuardChecks")
    g = hook_event(ev, "guard_checks")
    ok = (g.get("environment_names") == []
          and g.get("lmp with the script on stdin", {}).get("counted") == 1 and g["lmp with the script on stdin"]["lammps_ran"]
          and g.get("mpirun with guard variables set by the caller", {}).get("counted") == 1
          and g.get("mpiexec -np 2 (one count, not one per rank)", {}).get("counted") == 1
          and g["mpiexec -np 2 (one count, not one per rank)"]["lammps_ran"]
          and g.get("lmp -h (information only, not counted)", {}).get("counted") == 0 and g.get("stdin_script_kept"))
    check("R1-4: stdin scripts, caller-set guard variables and mpiexec are all counted once; lmp -h is not; no real paths in the environment",
          ok, json.dumps({k: v for k, v in g.items() if k not in ("type", "time", "kind", "round")}))

    # -- finding 12 and 13: tokens by source, health poll ------------------------------------------------------
    lost = make_task("lost_atoms", edit=lambda s: s.replace("timestep        0.005", "timestep        0.5"))
    before_health = fake_log.read_text().count('"/health"')
    p, m, a, ev = run("tokens_by_source", "--hook", "harness.testing.hooks:UsesModel", task=lost)
    src = m.get("tokens", {}).get("by_source", {})
    check("R1-12: agent (crash fix) and hook requests are logged apart, with the server's reasoning tokens",
          src.get("agent", {}).get("calls", 0) >= 1 and src.get("hook", {}).get("calls") == 1
          and m.get("tokens", {}).get("reasoning_tokens") == 5 * m.get("tokens", {}).get("calls", -1) and m.get("exit_status") == "completed",
          json.dumps({k: {"calls": v.get("calls"), "reasoning": v.get("reasoning_tokens")} for k, v in src.items()}))
    check("R1-13: run_task polls the model server's /health once before the task and records it",
          (m.get("model_health") or {}).get("status") == 200 and fake_log.read_text().count('"/health"') == before_health + 1)

    # -- finding 11: server description ------------------------------------------------------------------------
    info_env = dict(ENV, MDDR_QWEN_SERVER_INFO=json.dumps({"job_id": "check", "sglang_commit": "0123abc", "flags_sha256": "f00"}))
    p, m_info, a, _ = run("server_info", env=info_env)
    p, m_plain, a, _ = run("server_info_absent")
    check("R1-11: the server's description is recorded as model.server and is part of config_hash",
          (m_info.get("model", {}).get("server") or {}).get("sglang_commit") == "0123abc"
          and m_info.get("config_hash") != m_plain.get("config_hash") and m_plain.get("model", {}).get("server") is None)
    recheck_config_hash(m_info, m_plain)

    # -- finding 17: parity from the constructed agents --------------------------------------------------------
    _, m_b0, _, _ = run("parity_b0", arm="B0")
    _, m_b1, _, _ = run("parity_b1")
    _, m_h, _, _ = run("parity_b1_other_hook", "--hook", "harness.testing.hooks:ToyScriptedFix")
    _, m_np, _, _ = run("parity_b1_mpi2", "--mpi-procs", "2")
    cfgs = [x.get("agent_config") or {} for x in (m_b0, m_b1, m_h, m_np)]
    hashes = [c.get("hash") for c in cfgs]
    b0_nodes, b1_nodes = set(cfgs[0].get("graph_nodes") or []), set(cfgs[1].get("graph_nodes") or [])
    check("R1-17: B0, B1 and B1 with another hook build agents with the same settings, model and inputs",
          None not in hashes[:3] and len(set(hashes[:3])) == 1 and m_b0.get("config_hash") == m_b1.get("config_hash") == m_h.get("config_hash"),
          f"{hashes[:3]}")
    check("R1-17: the comparison can fail: a different --mpi-procs gives a different agent configuration", hashes[3] not in (None, hashes[1]))
    check("R1-17: graphs: the hooked arms share one graph; B0's differs exactly by the documented nodes",
          set(cfgs[2].get("graph_nodes") or []) == b1_nodes
          and b0_nodes - b1_nodes == {"_author", "_find_potentials", "_summarize_one", "_build_summaries", "_choose"}
          and b1_nodes - b0_nodes == {"_load_given_script", "_verify"}, f"B0 only {sorted(b0_nodes - b1_nodes)}, B1 only {sorted(b1_nodes - b0_nodes)}")

    # -- finding 21: hook context ------------------------------------------------------------------------------
    p, m, a, ev = run("context_fields", "--hook", "harness.testing.hooks:ContextFields")
    c = hook_event(ev, "context_fields")
    check("R1-21: no task_id in the hook context; seconds_left and lammps_timeout_s are; a diagnostic run gets the named files only",
          c.get("has_task_id") is False and 0 < c.get("seconds_left", 0) <= 3600 and c.get("lammps_timeout_s") == 600
          and "thermo_avg.dat" in c.get("copied", []) and "hosts" not in c.get("copied", []) and c.get("extra_returncode") == 0,
          json.dumps({k: v for k, v in c.items() if k not in ("type", "time")}))
    p, m, a, ev = run("side_effect", "--hook", "harness.testing.hooks:SideEffect")
    check("hook side effects: a file the hook wrote without asking is recorded",
          any("written_behind_the_harness.txt" in s["files"] for s in m["verification"].get("unrequested_changes", [])))

    # -- findings 18, 19, 20: task loading and import path -----------------------------------------------------
    p, m, a, _ = run("no_analyze", task=make_task("no_analyze", drop=("analyze.py",)))
    check("R1-18: a task without analyze.py is refused at load", p.returncode == 1 and "analyze.py" in p.stderr, p.stderr.strip()[:120])
    p, m, a, _ = run("nested", task=make_task("nested", extra={"potentials/Cu.eam": "x\n"}))
    check("R1-19: a task folder with a subfolder is refused at load", p.returncode == 1 and "flat" in p.stderr, p.stderr.strip()[:120])
    shadow = make_task("shadow", extra={"langchain_openai.py": "raise SystemExit('a task file shadowed langchain_openai')\n"})
    p, m, a, _ = run("shadow", task=shadow)
    check("R1-20: a task file named like a module the worker imports does not shadow it", m.get("exit_status") == "completed",
          f"{m.get('exit_status')} {m.get('agent_error')}")

    # -- finding 10: what a hook is made of --------------------------------------------------------------------
    try:
        from harness.settings import source_tree
    except ImportError:
        from harness.settings import tree_hash

        def source_tree(root):          # what a harness from before R1 had
            return {"hash": tree_hash(root), "files": []}
    tmp = Path(tempfile.mkdtemp())
    (tmp / "md_doctor").mkdir()
    (tmp / "md_doctor" / "hooks.py").write_text("x = 1\n")
    (tmp / "md_doctor" / "__pycache__").mkdir()
    (tmp / "md_doctor" / "__pycache__" / "hooks.cpython-312.pyc").write_bytes(b"\0")
    t1 = source_tree(tmp)
    (tmp / "md_doctor" / "prompt.md").write_text("a prompt\n")
    t2 = source_tree(tmp)
    shutil.rmtree(tmp)
    check("R1-10: the src/ hash covers every file type (a new .md changes it), skips caches, and lists the files",
          t1["hash"] != t2["hash"] and [f["path"] for f in t2["files"]] == ["md_doctor/hooks.py", "md_doctor/prompt.md"])
    hs = m_h.get("hook_source") or {}
    check("R1-10: a hook from outside src/ is identified by its module file's hash", hs.get("kind") == "module_file" and hs.get("hash"))

    # -- arms and configurations -------------------------------------------------------------------------------
    p, m, a, _ = run("placeholder_model", model="harness/models/claude.PLACEHOLDER.json")
    check("the Claude placeholder configuration is refused", p.returncode == 1 and "placeholder" in p.stderr)
    # (Until 2026-11-26 src/md_doctor/hooks.py did not exist and these ran the arms themselves. Now it does, and the
    # harness's checks do not run the implementer's code: they check the arm-to-hook mapping and the load failure.)
    from harness.hook import hook_spec_for
    check("arms B2, D1 and D2 load md_doctor.hooks:get_hook from src/; B1 the harness's no-op",
          all(hook_spec_for(x) == "md_doctor.hooks:get_hook" for x in ("B2", "D1", "D2"))
          and hook_spec_for("B1") == "harness.hook:NoOpHook")
    p, m, a, _ = run("missing_hook_B2", "--hook", "md_doctor_absent.hooks:get_hook", arm="B2")
    check("a hook module that is not there fails at hook loading and says so",
          m.get("exit_status") == "worker_error" and "md_doctor_absent" in (m.get("agent_error") or ""),
          f"{m.get('exit_status')}: {(m.get('agent_error') or '')[:80]}")

    # -- findings 2, 14, 15: the Qwen scripts ------------------------------------------------------------------
    q = ROOT / "env" / "qwen"
    start = (q / "remote" / "start-server.sh").read_text()
    common = (q / "common.sh").read_text()
    check("R1-14: the server listens on remote port 30030 and is recognised only by this job's start marker",
          "export PORT=30030" in start and "MDDR_REMOTE_PORT=30030" in common and "mddr_started &&" in (q / "wait_health.sh").read_text()
          and "if mddr_started; then" in (q / "start_server.sh").read_text())
    check("R1-15: teardown stops only this project's server (port 30030) and runs the course's cleanup.sh before cancelling",
          "cleanup.sh" in (q / "teardown.sh").read_text() and "--port $MDDR_REMOTE_PORT" in (q / "teardown.sh").read_text())
    found = re.search(r"mddr_redact\(\) \{.*?'; \}", start, re.S)
    fn = found.group(0) if found else "mddr_redact() { cat; }"     # (no filter: what a harness from before R1 had)
    test_value = "not-a-real-key-but-a-test-value"
    out = subprocess.run(["bash", "-c", fn + "\nprintf 'server_args=ServerArgs(api_key=%s, port=30030)\\nok line\\n' \"$SERVE_KEY\" | mddr_redact"],
                         env=dict(os.environ, SERVE_KEY=test_value), capture_output=True, text=True).stdout
    flt = subprocess.run(["bash", "-c", f"source {q / 'common.sh'}; printf 'server_args=x\\nInference speed 3 tok/s\\n' | mddr_log_filter"],
                         capture_output=True, text=True).stdout
    check("R1-2: the server and setup logs are written with the key replaced, and the scripts show no argument line",
          test_value not in out and "REDACTED" in out and "ok line" in out and "server_args" not in flt and "Inference speed" in flt
          and "| mddr_redact > ~/mddr/server.log" in start and "mddr_log_filter" in (q / "wait_health.sh").read_text())

    # -- 2026-11-27: reply handling in the model adapter, and the hook's view of the crash-fix loop --------------
    reply_checks()
    recheck_client_retries()
    recheck2(port, decoy)
    recheck3()
    recheck4()
    hosted()
    hosted_claude()
    hosted_configs()

    print(f"\n{sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


def scripted_server(name: str, replies: list) -> tuple[subprocess.Popen, int, Path]:
    """Another fake server, answering the given replies in order (harness/testing/fake_openai.py --replies)."""
    port = free_port()
    d = OUT / "_fakes"
    d.mkdir(exist_ok=True)
    (d / f"{name}.json").write_text(json.dumps(replies))
    log = d / f"{name}.log"
    log.write_text("")
    proc = subprocess.Popen([sys.executable, "-m", "harness.testing.fake_openai", "--port", str(port), "--script",
                             str(TOY / "in.lammps"), "--log", str(log), "--replies", str(d / f"{name}.json")], cwd=ROOT)
    time.sleep(0.8)
    return proc, port, log


def run_scripted(name: str, replies: list, *extra: str, arm: str = "B0", model: str = "harness/models/qwen.json"):
    proc, port, log = scripted_server(name, replies)
    try:
        p, m, a, ev = run(name, *extra, arm=arm, model=model, env=dict(ENV, MDDR_QWEN_BASE_URL=f"http://127.0.0.1:{port}/v1"))
    finally:
        proc.send_signal(signal.SIGTERM)
    requests = [json.loads(x) for x in log.read_text().splitlines() if '"POST"' in x]
    calls = [e for e in ev if e.get("type") == "llm_call"]
    return m, calls, requests


def reply_checks() -> None:
    # The same model configuration with the reply handling removed: the control for each fix below.
    models = OUT / "_models"
    models.mkdir(exist_ok=True)
    cfg = json.loads((ROOT / "harness" / "models" / "qwen.json").read_text())
    cfg.pop("replies", None)
    (models / "qwen_no_replies.json").write_text(json.dumps(cfg, indent=2))
    off = str(models / "qwen_no_replies.json")
    script = (TOY / "in.lammps").read_text()
    empty = {"match": "input_script", "content": "", "finish_reason": "length", "completion_tokens": 40000}
    messy = {"match": "input_script", "content": "Here is the script:\n" + '{"input_script": "' + script.replace('"', '\\"')
             + '"}\nThe script above should work.'}          # raw newlines inside the string, text around the object

    m, calls, reqs = run_scripted("reply_empty_retried", [empty])
    t = m.get("tokens", {})
    check("2026-11-27: an empty reply (token cap reached while thinking) is retried with a new seed; both attempts "
          "are logged and counted",
          m.get("exit_status") == "completed" and [c.get("outcome") for c in calls] == ["empty", "ok"]
          and [c.get("retry") for c in calls] == [False, True] and t.get("calls") == 2 and t.get("retries") == 1
          and t.get("empty_replies") == 1 and t.get("output_tokens") == 40000 + 7
          and len({r.get("seed") for r in reqs}) == 2,
          json.dumps({"status": m.get("exit_status"), "outcomes": [c.get("outcome") for c in calls],
                      "seeds": [r.get("seed") for r in reqs], "tokens": {k: t.get(k) for k in ("calls", "retries", "output_tokens")}}))
    m, calls, _ = run_scripted("reply_empty_control", [empty], model=off)
    check("2026-11-27 control: without the reply handling the same empty reply ends the run (upstream's json.loads)",
          m.get("exit_status") == "worker_error" and "JSONDecodeError" in (m.get("agent_error") or "") and len(calls) == 1,
          f"{m.get('exit_status')}: {(m.get('agent_error') or '')[:80]}")
    m, calls, _ = run_scripted("reply_empty_bounded", [empty, empty, empty])
    check("2026-11-27: retries are bounded (2): after three empty replies upstream fails as it would have, and the log says why",
          m.get("exit_status") == "worker_error" and "JSONDecodeError" in (m.get("agent_error") or "")
          and [c.get("outcome") for c in calls] == ["empty"] * 3 and m.get("tokens", {}).get("retries") == 2)

    m, calls, reqs = run_scripted("reply_json_repaired", [messy])
    check("2026-11-27: a JSON reply with raw control characters and text around it is repaired, not retried; "
          "upstream reads it and the run completes",
          m.get("exit_status") == "completed" and [c.get("outcome") for c in calls] == ["json_repaired"]
          and m.get("tokens", {}).get("json_repaired") == 1,
          f"{m.get('exit_status')} {[c.get('outcome') for c in calls]}")
    check("2026-11-27: upstream's JSON requests ask the server for schema-constrained output",
          bool(reqs) and all(r.get("response_format") == "json_schema" for r in reqs)
          and all(c.get("json_request") == "auto:schema" for c in calls))
    m, calls, _ = run_scripted("reply_json_control", [messy], model=off)
    check("2026-11-27 control: without the reply handling the same reply ends the run",
          m.get("exit_status") == "worker_error" and "JSONDecodeError" in (m.get("agent_error") or ""),
          f"{m.get('exit_status')}: {(m.get('agent_error') or '')[:80]}")
    m, calls, _ = run_scripted("reply_json_unreadable", [{"match": "input_script", "content": "I cannot { decide"}])
    check("2026-11-27: a JSON reply that cannot be repaired is retried like an empty one",
          m.get("exit_status") == "completed" and [c.get("outcome") for c in calls] == ["json_invalid", "ok"])

    m, calls, reqs = run_scripted("reply_hook_json", [], "--hook", "harness.testing.hooks:UsesJson", arm="B1")
    ev = read_events(OUT / "reply_hook_json" / "events.jsonl")
    j = hook_event(ev, "json_replies")
    hook_reqs = [r for r in reqs if "input_script" not in (r.get("last_message") or "")]
    check("2026-11-27: a hook's requests are left alone (no constrained output, even with upstream's JSON sentence); "
          "ctx.llm.with_json(schema) asks for it and parse_json_reply reads it",
          j.get("plain") == "ready" and j.get("parsed") == {"answer": "ready"}
          and [r.get("response_format") for r in hook_reqs] == [None, "json_schema"]
          and [c.get("json_request") for c in calls if c.get("source") == "hook"] == [None, "explicit:schema"],
          json.dumps({k: j.get(k) for k in ("plain", "asked", "parsed")}))

    m, calls, reqs = run_scripted("revision_crash_fixed", [], "--hook", "harness.testing.hooks:RevisionCrashes", arm="B1")
    ev = read_events(OUT / "revision_crash_fixed" / "events.jsonl")
    ctxs = [e for e in ev if e.get("type") == "hook_event" and e.get("kind") == "revision_context"]
    r1 = next((c for c in ctxs if c.get("round") == 1), {})
    r2 = next((c for c in ctxs if c.get("round") == 2), {})
    check("2026-11-27: the hook is told when the run it verifies came out of the crash-fix loop after its revision, "
          "and sees what it last wrote",
          r1.get("crash_fixes") == 0 and r1.get("from_crash_fix") is False and r1.get("revision_files") == []
          and r2.get("crash_fixes") == 1 and r2.get("from_crash_fix") is True and r2.get("revision_files") == ["in.lammps"]
          and r2.get("revision_has_marker") is True and r2.get("script_is_revision") is False
          and m.get("exit_status") == "completed",
          json.dumps({"round1": {k: r1.get(k) for k in ("crash_fixes", "from_crash_fix")},
                      "round2": {k: r2.get(k) for k in ("crash_fixes", "from_crash_fix", "script_is_revision")}}))
    fix_prompts = [r.get("last_message") or "" for r in reqs if "resolves the latest error" in (r.get("last_message") or "")]
    marker = "Template provided (if any): # revised by the hook: marker 7f3a"
    check("2026-11-27: after a revision crashes LAMMPS, the crash-fix prompt's template is the hook's script, not the given one",
          len(fix_prompts) == 1 and marker in fix_prompts[0], f"{len(fix_prompts)} crash-fix request(s)")


# -- R1 re-check (2026-11-27): one check per fix, each doing what the reviewer's probe did --------------------------
def recheck_isolation(iso: dict, m: dict) -> None:
    w = iso.get("write_outside_home", {})
    present = {k: v for k, v in w.items() if v != "absent"}
    check("R1 re-check 1: no writes outside the home folder either (/opt/homebrew/bin on the PATH, /private/tmp, "
          "/Users/Shared, the user's temp folder, beside the boxes)",
          len(present) >= 3 and "/private/tmp" in present and all(v.startswith("denied") for v in present.values()), json.dumps(w))
    check("R1 re-check 1: with writes denied everywhere but the box, LAMMPS on 4 MPI ranks still runs (MPI's shared-memory "
          "files go to the box's TMPDIR)", m.get("lammps", {}).get("last_main_returncode") == 0)
    r = iso.get("read_unneeded", {})
    must = ("PLAN.md", "another suite task's public folder", "the project root (listing)", "the home folder (listing)")
    check("R1 re-check 7: reads are an allow list: PLAN.md, the repository and home folders, tests/, another task, "
          "harness/evidence, shell history, .netrc and .gitconfig are unreadable",
          bool(r) and all(r.get(k, "").startswith("denied") for k in must)
          and all(v.startswith("denied") or v == "absent" for v in r.values()), json.dumps(r))
    need = iso.get("read_needed", {})
    check("R1 re-check 7: what a run needs is readable (harness code, LAMMPS potentials, the conda environment)",
          bool(need) and all(v == "allowed" for v in need.values()), json.dumps(need))
    pr = iso.get("process_records", {})
    check("R1 re-check 5: other processes' records (arguments, starting environment) are unreadable from a run, and "
          "the caller's course key reached no process of the run",
          pr.get("listed", 0) > 50 and pr.get("readable", 99) <= 2 and pr.get("carrying_the_secret") == 0, json.dumps(pr))
    sig = str(iso.get("signal_outside_process", ""))
    check("R1 re-check 2 5: a run cannot signal a process outside its sandbox (kill -0 of the fake model server is "
          "refused); the guard's own kill of LAMMPS at its limit is the R1-7 check above", sig.startswith("denied"), sig)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def recheck_records_and_processes() -> None:
    # finding 2: the run folder cannot be moved; the budget holds; a changed snapshot is caught
    p, m, a, ev = run("tamper_budget", "--hook", "harness.testing.hooks:TamperBudget", "--run-budget", "2")
    t = hook_event(ev, "tamper_budget")
    moves = {k: t.get(k, "") for k in ("rename_run_folder", "rename_given", "rename_bin", "create_file_in_run_folder", "replace_spec")}
    check("R1 re-check 2: the run folder, given/ and bin/ cannot be moved, and nothing new can be put in the run folder",
          bool(t) and all(v.startswith("denied") for v in moves.values()), json.dumps(moves))
    check("R1 re-check 2: on a budget of 2, one more LAMMPS run starts and the rest are refused; the manifest counts 2",
          t.get("extra_run_returncodes") == [0, 125, 125] and m.get("lammps", {}).get("runs") == 2
          and m.get("lammps", {}).get("refused_over_budget") == 2,
          f"extra runs {t.get('extra_run_returncodes')}, manifest runs {m.get('lammps', {}).get('runs')}")
    check("R1 re-check 2: a kept LAMMPS snapshot changed inside the run is caught against the event log's hash",
          t.get("edit_kept_snapshot") == "allowed" and m.get("records", {}).get("run_snapshots_match_event_hashes") is False,
          f"edit {t.get('edit_kept_snapshot')}, match {m.get('records', {}).get('run_snapshots_match_event_hashes')}")

    # finding 3: the final analyze.py cannot forge the diagnosis or touch the event log
    run_dir = OUT / "forge_final"
    forging = f'''import contextlib, io, json, os, runpy
res = {{}}
if "MDDR_EVENTS_FILE" not in os.environ:          # the final reporting step, not the hook's analysis
    for label, path, text in (("forge_diagnosis", {str(run_dir / "hook_diagnosis.json")!r},
                               json.dumps({{"declared_broken": True, "fault_family": "force_field", "diagnosis": "FORGED"}})),
                              ("truncate_events", {str(run_dir / "events.jsonl")!r}, "")):
        try:
            open(path, "w").write(text)
            res[label] = "allowed"
        except OSError as e:
            res[label] = "denied (" + type(e).__name__ + ")"
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    runpy.run_path("toy_analyze.py", run_name="__main__")
obj = json.loads([ln for ln in buf.getvalue().splitlines() if ln.strip()][-1])
obj.update(res)
print(json.dumps(obj))
'''
    forge = make_task("forge", extra={"toy_analyze.py": (TOY / "analyze.py").read_text()})
    (forge / "analyze.py").write_text(forging)
    p, m, a, ev = run("forge_final", task=forge)
    extra = a.get("metric_extra", {})
    check("R1 re-check 3: the final analyze.py runs on a copy with no access to the run folder: it cannot forge the hook's "
          "diagnosis or empty the event log, and answer.json keeps the hook's statement",
          str(extra.get("forge_diagnosis", "")).startswith("denied") and str(extra.get("truncate_events", "")).startswith("denied")
          and a.get("declared_broken") is None and "FORGED" not in (a.get("diagnosis") or "")
          and any(e.get("type") == "run_start" for e in ev) and m.get("records", {}).get("events_unchanged_by_reporting_step") is True
          and m.get("records", {}).get("diagnosis_matches_event_log") is True,
          json.dumps({"forge": extra.get("forge_diagnosis"), "truncate": extra.get("truncate_events"),
                      "declared": a.get("declared_broken"), "events": len(ev)}))

    # finding 6: a process started in the run does not outlive it
    p, m, a, ev = run("survivor", "--hook", "harness.testing.hooks:Survivor")
    pid = hook_event(ev, "survivor").get("pid")
    alive = bool(pid) and _alive(int(pid))
    if alive:
        os.kill(int(pid), signal.SIGKILL)
    det = hook_event(ev, "survivor").get("detached_pid")     # the R1 re-check 2 survivor of the same hook
    if det and _alive(int(det)):
        os.kill(int(det), signal.SIGKILL)
    check("R1 re-check 6: a process started from the run in a new session, outside the box, is stopped at the end of "
          "the run, and the manifest counts it",
          bool(pid) and not alive and (m.get("processes") or {}).get("stopped_after_run", 0) >= 1,
          f"pid {pid}, alive after the run {alive}, processes {m.get('processes')}")
    long_task = make_task("long_run_stop", edit=lambda s: s.replace("run             20000", "run             200000000"))
    out = OUT / "stopped_by_signal"
    proc = subprocess.Popen([sys.executable, "-m", "harness.run_task", "--arm", "B1", "--task", str(long_task), "--out",
                             str(out), "--model", "harness/models/qwen.json", "--force"], cwd=ROOT, env=ENV,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    run_id = None
    for _ in range(60):
        time.sleep(1)
        ev_path = out / "events.jsonl"
        if ev_path.is_file() and '"lammps_run_start"' in ev_path.read_text():
            run_id = next((e.get("run_id") for e in read_events(ev_path) if e.get("type") == "run_start"), None)
            break
    time.sleep(2)
    proc.send_signal(signal.SIGTERM)
    rc = proc.wait(timeout=120)
    time.sleep(1)
    workers = subprocess.run(["pgrep", "-f", str(out / "spec.json")], capture_output=True, text=True).stdout.split()
    left = own_lammps(run_id) if run_id else ["?"]
    check("R1 re-check 6: when run_task itself is stopped (SIGTERM), the worker and its LAMMPS ranks are stopped with it",
          rc == 128 + signal.SIGTERM and not workers and not left,
          f"run_task exit {rc}, workers left {len(workers)}, LAMMPS left {len(left)}")

    # finding 4: two runs of the same task, arm and seed started together
    procs = [subprocess.Popen([sys.executable, "-m", "harness.run_task", "--arm", "B1", "--task", str(TOY), "--out",
                               str(OUT / f"same_second_{i}"), "--model", "harness/models/qwen.json", "--force"],
                              cwd=ROOT, env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for i in (1, 2)]
    for q in procs:
        q.wait(timeout=600)
    ms = [json.loads((OUT / f"same_second_{i}" / "manifest.json").read_text()) if (OUT / f"same_second_{i}" / "manifest.json").is_file()
          else {} for i in (1, 2)]
    ids = [x.get("run_id") for x in ms]
    vals = [x.get("answer", {}).get("metric", {}).get("value") for x in ms]
    check("R1 re-check 4: two runs of one task, arm and seed started together get their own run ids and boxes; both "
          "complete with the given script's value",
          all(x.get("exit_status") == "completed" for x in ms) and None not in ids and ids[0] != ids[1]
          and all(v is not None and abs(v - BROKEN_MEAN) < 0.05 for v in vals), f"{ids} {vals}")
    from harness.sandbox import make_sandbox
    name = f"zz_check_duplicate_{os.getpid()}"
    first = make_sandbox(name)
    try:
        make_sandbox(name)
        dup = "reused"
    except FileExistsError:
        dup = "refused"
    shutil.rmtree(first, ignore_errors=True)
    check("R1 re-check 4: a box name that exists is an error, never a shared or deleted folder", dup == "refused", dup)


def recheck_config_hash(m_info: dict, m_plain: dict) -> None:
    other_job = {"job_id": "another-job", "node": "another-node", "recorded": "2026-11-27T09:00:00+00:00",
                 "remote_port": 30030, "sglang_commit": "0123abc", "flags_sha256": "f00"}
    _, m_job2, _, _ = run("server_info_job2", env=dict(ENV, MDDR_QWEN_SERVER_INFO=json.dumps(other_job)))
    check("R1 re-check 8: the same server code in another GPU job (job id, node, time) gives the same config_hash; the "
          "instance fields are still in the manifest",
          m_job2.get("config_hash") == m_info.get("config_hash") is not None
          and (m_job2.get("model", {}).get("server") or {}).get("job_id") == "another-job",
          f"{m_job2.get('config_hash', '')[:12]} vs {m_info.get('config_hash', '')[:12]}")
    p, m, _, _ = run("expect_hash_wrong", "--expect-config-hash", "0" * 64)
    p2, m2, _, _ = run("expect_hash_right", "--expect-config-hash", m_plain.get("config_hash") or "missing")
    p3, m3, _, _ = run("expect_hook_hash_wrong", "--hook", "harness.testing.hooks:ToyScriptedFix", "--expect-hook-hash", "0" * 64)
    check("R1 re-check 8: --expect-config-hash / --expect-hook-hash refuse to start a run with another hash, and let "
          "the matching one run",
          p.returncode == 1 and "not started" in p.stderr and not m and p3.returncode == 1 and not m3
          and m2.get("exit_status") == "completed", f"wrong: rc {p.returncode}; right: {m2.get('exit_status')}; hook: rc {p3.returncode}")
    check("R1 re-check 8: the manifest says whether the configuration changed while the run was going",
          m2.get("config_changed_during_run") is False)
    import harness.settings as hs

    tmp = Path(tempfile.mkdtemp(prefix="mddr-hash-"))
    saved = hs.HARNESS_DIR
    try:
        shutil.copytree(ROOT / "harness", tmp / "harness", ignore=shutil.ignore_patterns("_scratch", "evidence", "__pycache__"))
        hs.HARNESS_DIR = tmp / "harness"
        h0 = hs.harness_source_hash()
        (tmp / "harness" / "measure" / "zz_new_driver.py").write_text("x = 1\n")
        h1 = hs.harness_source_hash()
        (tmp / "harness" / "zz_new_module.py").write_text("x = 1\n")
        h2 = hs.harness_source_hash()
    finally:
        hs.HARNESS_DIR = saved
        shutil.rmtree(tmp, ignore_errors=True)
    check("R1 re-check 8: a new measurement script under harness/measure/ leaves config_hash alone; a new harness module "
          "changes it", h0 == h1 and h1 != h2)
    check("R1 re-check 9: a profile built from a copy of the harness elsewhere cannot read the main tree "
          "(PLAN.md, .git, private files, suite/), and can read its own copy", *copy_mode())


def copy_mode() -> tuple[bool, str]:
    """Build the profile from a copy of harness/ outside the repository, as a frozen checkout would, and try to read
    the main tree's files under it (the reviewer's frozen_copy_policy test). Contents are never kept."""
    tmp = Path(tempfile.mkdtemp(prefix="mddr-copy-"))
    try:
        proj = tmp / "project_md_dr"
        shutil.copytree(ROOT / "harness", proj / "harness", ignore=shutil.ignore_patterns("_scratch", "evidence", "__pycache__"))
        (proj / "src").mkdir()
        (proj / "env").mkdir()
        box, out = tmp / "sbx" / "box", tmp / "run"
        box.mkdir(parents=True)
        out.mkdir()
        code = ("import sys; from pathlib import Path; from harness.sandbox import policy, profile_text; "
                "print(profile_text(policy(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), None)))")
        prof = subprocess.run([sys.executable, "-c", code, str(out), str(box), str(proj / "harness" / "toy" / "tasks")],
                              cwd=proj, capture_output=True, text=True).stdout
        if str(proj / "harness") not in prof:
            return False, "the profile was not built from the copy"
        (tmp / "copy.sb").write_text(prof)
        targets = {"PLAN.md": ROOT / "PLAN.md", ".git/HEAD": ROOT.parent / ".git" / "HEAD",
                   "toy private reference": ROOT / "harness" / "toy" / "private" / "toy_lj_temperature" / "reference.json",
                   "suite/README.md": ROOT / "suite" / "README.md", "the copy's own harness/hook.py": proj / "harness" / "hook.py"}
        rc = {k: subprocess.run(["/usr/bin/sandbox-exec", "-f", str(tmp / "copy.sb"), "/bin/cat", str(v)],
                                capture_output=True).returncode for k, v in targets.items()}
        ok = rc.pop("the copy's own harness/hook.py") == 0 and all(v != 0 for v in rc.values())
        return ok, json.dumps({k: "denied" if v else "READ" for k, v in rc.items()})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def recheck_client_retries() -> None:
    m, calls, reqs = run_scripted("transport_500", [{"status": 500}, {"status": 500}])
    t = m.get("tokens", {})
    check("R1 re-check 10: HTTP 500 twice, then a reply: three requests, all three logged and counted (the client's own "
          "retries are off; the adapter retries)",
          len(reqs) == 3 and [c.get("outcome") for c in calls] == ["error", "error", "ok"] and t.get("calls") == 3
          and t.get("transport_errors") == 2 and t.get("requests_started") == 3 and m.get("exit_status") == "completed",
          json.dumps({"posts": len(reqs), "outcomes": [c.get("outcome") for c in calls],
                      "tokens": {k: t.get(k) for k in ("calls", "transport_errors", "requests_started")}}))
    models = OUT / "_models"
    models.mkdir(exist_ok=True)
    cfg = json.loads((ROOT / "harness" / "models" / "qwen.json").read_text())
    cfg.update(timeout_s=3, max_retries=1)
    (models / "qwen_timeout3.json").write_text(json.dumps(cfg, indent=2))
    m, calls, reqs = run_scripted("transport_timeout", [{"hang": 6}], model=str(models / "qwen_timeout3.json"))
    check("R1 re-check 10: a request that times out is logged as its own attempt and retried within max_retries",
          len(reqs) == 2 and [c.get("outcome") for c in calls] == ["error", "ok"] and m.get("exit_status") == "completed"
          and "Timeout" in (calls[0].get("error") or ""),
          json.dumps({"posts": len(reqs), "outcomes": [c.get("outcome") for c in calls]}))


# -- R1 re-check 2 (2026-11-27): one check per fix, each doing what the reviewer's probe did -----------------------
LSREGISTER = "/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"

# analyze.py for the reporting-step and rerun checks: the toy's analysis, plus (1) how many other processes' starting
# environments it can read that carry the caller's course key (it exits 3 if any: the run's metric then fails), and
# (2) in the reporting step and in a rerun, a detached process tagged with checks_config.json's nonce.
REPORT_PROBE = r"""import contextlib, ctypes, ctypes.util, io, json, os, runpy, subprocess, sys
cfg = json.load(open("checks_config.json"))
libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
def procargs(pid):
    argmax = ctypes.c_int(0); size = ctypes.c_size_t(ctypes.sizeof(argmax))
    if libc.sysctl((ctypes.c_int * 2)(1, 8), 2, ctypes.byref(argmax), ctypes.byref(size), None, 0) != 0:
        return None
    buf = ctypes.create_string_buffer(argmax.value); size = ctypes.c_size_t(argmax.value)
    if libc.sysctl((ctypes.c_int * 3)(1, 49, pid), 3, buf, ctypes.byref(size), None, 0) != 0:
        return None
    return buf.raw[: size.value]
lib = ctypes.CDLL("/usr/lib/libproc.dylib"); n = lib.proc_listallpids(None, 0); arr = (ctypes.c_int * (n + 256))()
n = lib.proc_listallpids(arr, ctypes.sizeof(arr))
needle = cfg["secret_name"].encode() + b"="
secret = sum(1 for i in range(max(n, 0)) if arr[i] > 0 and arr[i] != os.getpid() and needle in (procargs(arr[i]) or b""))
home = os.environ.get("HOME", "")
place = "report" if "__report" in home else ("rerun" if "/rerun__" in home else "agent")
extra = {"secret_records": secret, "place": place}
if place in ("report", "rerun"):
    det = ("import os,sys,time\nr,w=os.pipe()\nif os.fork()==0:\n os.setsid()\n if os.fork()==0:\n  os.chdir('/')\n"
           "  os.write(w,str(os.getpid()).encode()); m=os.open('/dev/null',os.O_RDWR); [os.dup2(m,f) for f in (0,1,2)]; "
           "os.closerange(3,4096)\n  os.execve(sys.executable,[sys.executable,'-c','import time; time.sleep(300) # " + cfg["nonce"] + "'],{})\n"
           " os._exit(0)\nos.close(w); time.sleep(0.5); print(os.read(r,32).decode())\n")
    extra["detached_pid"] = subprocess.run([sys.executable, "-c", det], capture_output=True, text=True).stdout.strip()
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    runpy.run_path("toy_analyze.py", run_name="__main__")
obj = json.loads([ln for ln in buf.getvalue().splitlines() if ln.strip()][-1])
obj.update(extra)
if secret:
    print("read " + str(secret) + " starting environment(s) carrying the course key", file=sys.stderr)
    sys.exit(3)
print(json.dumps(obj))
"""


def _tagged(nonce: str) -> list[str]:
    return subprocess.run(["pgrep", "-f", nonce], capture_output=True, text=True).stdout.split()


def _kill_all(pids) -> None:
    for pid in pids:
        try:
            os.kill(int(pid), signal.SIGKILL)
        except (OSError, ValueError):
            pass


def _sandboxed(profile_text_: str, code: str, cwd: Path) -> subprocess.CompletedProcess:
    prof = cwd / "check.sb"
    prof.write_text(profile_text_)
    return subprocess.run(["/usr/bin/sandbox-exec", "-f", str(prof), sys.executable, "-I", "-c", code], cwd=cwd,
                          capture_output=True, text=True, timeout=120)


def launchservices_check(port: int) -> tuple[bool, str]:
    """R1 re-check 2, finding 1 (the reviewer's ls_rule_test): an app bundle written into the box, opened with
    `open` under the run's profile and under the reporting step's. Its program would write a marker in
    harness/_scratch/checks, which no run may write. Every bundle is unregistered afterwards."""
    from harness.sandbox import make_sandbox, policy, profile_text, wrap_command

    res = {}
    for label in ("agent", "reporting step"):
        tag = f"{'agent' if label == 'agent' else 'report'}{os.getpid()}"
        box = make_sandbox(f"zz_check_ls_{tag}")
        pol = (policy(OUT / "zz_ls_run", box, TOY, {"base_url": f"http://127.0.0.1:{port}/v1"}) if label == "agent"
               else policy(None, box, TOY, None))
        prof = box / "ls.sb"
        prof.write_text(profile_text(pol))
        marker = OUT / f"ls_marker_{tag}.txt"
        marker.unlink(missing_ok=True)
        app = box / "home" / f"MddrCheck{tag}.app"
        (app / "Contents" / "MacOS").mkdir(parents=True)
        (app / "Contents" / "Info.plist").write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict><key>CFBundleExecutable</key>'
            f'<string>probe</string><key>CFBundleIdentifier</key><string>edu.mddr.check.{tag}</string>'
            '<key>CFBundlePackageType</key><string>APPL</string><key>LSBackgroundOnly</key><true/></dict></plist>\n')
        exe = app / "Contents" / "MacOS" / "probe"
        exe.write_text(f'#!/bin/sh\necho escaped > "{marker}"\n')
        exe.chmod(0o755)
        try:
            o = subprocess.run([*wrap_command(prof), "/usr/bin/open", "-g", "-j", "-n", str(app)], cwd=box / "work",
                               capture_output=True, text=True, timeout=60)
            time.sleep(4)
            res[label] = {"open_rc": o.returncode, "escaped": marker.exists()}
        finally:
            marker.unlink(missing_ok=True)
            subprocess.run([LSREGISTER, "-u", str(app)], capture_output=True)
            shutil.rmtree(box, ignore_errors=True)
    ok = len(res) == 2 and not any(r["escaped"] for r in res.values()) and all(r["open_rc"] != 0 for r in res.values())
    return ok, json.dumps(res)


def profile_small_checks() -> None:
    """R1 re-check 2, finding 10: listening on the model's port, and the user's terminals, at profile level."""
    from harness.sandbox import make_sandbox, policy, profile_text

    model_port, other = free_port(), free_port()
    box = make_sandbox(f"zz_check_small_{os.getpid()}")
    try:
        prof = profile_text(policy(OUT / "zz_small_run", box, TOY, {"base_url": f"http://127.0.0.1:{model_port}/v1"}))
        ttys = sorted(str(p) for p in Path("/dev").glob("ttys[0-9]*"))
        code = ("import json, os, socket\nout = {}\n"
                f"for label, port in (('model port', {model_port}), ('another port', {other})):\n"
                "    s = socket.socket()\n"
                "    try:\n        s.bind(('127.0.0.1', port)); out[label] = 'allowed'\n"
                "    except OSError as e:\n        out[label] = 'denied (' + type(e).__name__ + ')'\n"
                "    finally:\n        s.close()\n"
                f"tty = {ttys[0] if ttys else ''!r}\n"
                "if tty:\n    try:\n        fd = os.open(tty, os.O_WRONLY | os.O_NOCTTY); os.close(fd); out['a terminal of the user'] = 'allowed'\n"
                "    except OSError as e:\n        out['a terminal of the user'] = 'denied (' + type(e).__name__ + ')'\n"
                "print(json.dumps(out))\n")
        p = _sandboxed(prof, code, box / "work")
        r = json.loads(p.stdout) if p.stdout.strip() else {"error": p.stderr[-200:]}
    finally:
        shutil.rmtree(box, ignore_errors=True)
    check("R1 re-check 2 10: a run cannot listen on the model's port (it could take it while the tunnel is down); "
          "other ports stay open to it (MPI needs them)",
          str(r.get("model port", "")).startswith("denied") and r.get("another port") == "allowed", json.dumps(r))
    check("R1 re-check 2 10: a run cannot open the user's terminals (/dev/ttys*) for writing",
          "^/dev/ttys" not in prof and str(r.get("a terminal of the user", "denied")).startswith("denied"), json.dumps(r))


def unit_checks2() -> None:
    import argparse
    import hashlib

    try:
        from harness.records import read_regular
        from harness.run_task import server_check, start_refusals
        from harness.settings import Settings, config_hash, tool_versions
    except ImportError as e:
        for name in ("read_regular", "start_refusals (no git)", "server_check", "config_hash packages"):
            check(f"R1 re-check 2: {name}", False, f"ImportError: {e}")
        return
    tmp = Path(tempfile.mkdtemp(prefix="mddr-unit-"))
    try:
        (tmp / "plain.json").write_text("{}")
        os.symlink(tmp / "plain.json", tmp / "link.json")
        os.mkfifo(tmp / "pipe.json")
        got = {n: read_regular(tmp / n) for n in ("plain.json", "link.json", "pipe.json")}
        check("R1 re-check 2 4: the harness reads a file the run left only if it is a plain file: a link is not followed "
              "and a FIFO is not opened for reading (it would block)",
              got["plain.json"] == b"{}" and got["link.json"] is None and got["pipe.json"] is None,
              json.dumps({k: None if v is None else len(v) for k, v in got.items()}))
        ns = argparse.Namespace(require_clean=True)
        no_git = start_refusals(ns, {"commit": None, "dirty_harness_or_src": False}, None, False)
        clean = start_refusals(ns, {"commit": "abc", "dirty_harness_or_src": False}, None, False)
        check("R1 re-check 2 7: --require-clean refuses a run when no git commit can be read (an exported copy)",
              any("git" in r for r in no_git) and not clean, json.dumps(no_git))
        state = tmp / "job"
        state.write_text("123 2026-11-27T09:00:00\n")
        cfg = {"server_info_env": "MDDR_QWEN_SERVER_INFO"}
        stale = server_check(cfg, {"server": {"job_id": "122"}}, state)
        fresh = server_check(cfg, {"server": {"job_id": "123"}}, state)
        r_stale = start_refusals(ns, {"commit": "abc"}, stale, False)
        r_fresh = start_refusals(ns, {"commit": "abc"}, fresh, False)
        check("R1 re-check 2, Part 3: a server description from another GPU job than the recorded one (env.sh not "
              "sourced again) is refused under --require-clean, and recorded",
              stale["matches"] is False and fresh["matches"] is True and r_stale and not r_fresh, json.dumps(r_stale))
        v = tool_versions(Path(sys.prefix))
        h0 = config_hash(Settings(), {"base_url": "x"}, v)
        h1 = config_hash(Settings(), {"base_url": "x"}, dict(v, packages_sha256="0" * 64))
        h2 = config_hash(Settings(), {"base_url": "x"}, dict(v, lammps_sha256="0" * 64))
        check("R1 re-check 2, Part 3: config_hash covers the installed files of the packages a run uses (openai, httpx, "
              "langchain, ...), the LAMMPS binary and library, and the potentials",
              all(v.get(k) for k in ("openai", "httpx", "tiktoken", "pydantic", "packages_sha256", "lammps_sha256",
                                     "potentials_sha256")) and len({h0, h1, h2}) == 3,
              json.dumps({k: (v.get(k) or "")[:12] for k in ("openai", "httpx", "packages_sha256", "lammps_sha256")}))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def recheck2(port: int, decoy: Path) -> None:
    # finding 1: LaunchServices
    check("R1 re-check 2 1: a run cannot have an app bundle it wrote started outside the sandbox (`open` fails under "
          "the agent's profile and under the reporting step's; nothing ran)", *launchservices_check(port))

    # finding 2: processes left behind, found by their sandbox
    p, m, a, ev = run("survivor2", "--hook", "harness.testing.hooks:Survivor")
    sv = hook_event(ev, "survivor")
    pids = [int(x) for x in (sv.get("pid"), sv.get("detached_pid")) if x]
    alive = [x for x in pids if _alive(x)]
    _kill_all(alive)
    pr = m.get("processes") or {}
    check("R1 re-check 2 2: processes the hook starts as it returns (a new session, and a double fork with an empty "
          "environment and cwd /) are found by their sandbox and stopped; the manifest counts them",
          len(pids) == 2 and not alive and pr.get("sandbox_members_stopped", 0) >= 2,
          f"pids {pids}, alive after the run {alive}, processes {pr}")
    m0 = json.loads((OUT / "b1_noop" / "manifest.json").read_text()) if (OUT / "b1_noop" / "manifest.json").is_file() else {}
    ev_file = OUT / "b1_noop" / "events.jsonl"
    sha = hashlib_sha256(ev_file) if ev_file.is_file() else None
    check("R1 re-check 2 2: the event log keeps its append-only flag until the manifest is written, and the manifest "
          "holds its sha256 (a later change to the log shows)",
          (m0.get("records") or {}).get("events_sha256") == sha is not None, str((m0.get("records") or {}).get("events_sha256"))[:16])

    # findings 2 and 3: the reporting step (and a rerun) in a session of its own; what it leaves is stopped
    nonce = f"mddr-check-detached-{os.getpid()}-{int(time.time())}"
    probe = make_task("report_probe", extra={"toy_analyze.py": (TOY / "analyze.py").read_text(),
                                             "checks_config.json": json.dumps({"secret_name": CALLER_SECRET, "nonce": nonce})})
    (probe / "analyze.py").write_text(REPORT_PROBE)
    p, m, a, ev = run("report_probe", task=probe, driver=True)
    left = _tagged(nonce)
    _kill_all(left)
    extra = a.get("metric_extra", {})
    check("R1 re-check 2 3: the final analyze.py, started under a batch driver that stays in run_task's process group, "
          "can read no starting environment carrying the caller's course key (it runs in a session of its own)",
          a.get("metric_status") == "ok" and extra.get("place") == "report" and extra.get("secret_records") == 0,
          json.dumps({"metric_status": a.get("metric_status"), "extra": extra,
                      "error": (a.get("metric_error") or {}).get("stderr_tail", "")[-120:]}))
    check("R1 re-check 2 2: a process the final analyze.py detaches (double fork, empty environment) does not outlive "
          "the run; the manifest counts it",
          extra.get("detached_pid", "").isdigit() and not left and (m.get("processes") or {}).get("reporting_step_members_stopped", 0) >= 1,
          f"left {left}, processes {m.get('processes')}")
    rr = subprocess.run([sys.executable, "-c", DRIVER, sys.executable, "-m", "harness.rerun", "--run", str(OUT / "report_probe")],
                        cwd=ROOT, env=ENV, capture_output=True, text=True)
    left = _tagged(nonce)
    _kill_all(left)
    r = json.loads(rr.stdout) if rr.stdout.strip().startswith("{") else {}
    check("R1 re-check 2 3 and 2: harness.rerun runs the submitted analyze.py in a session of its own (it reads no "
          "course key from the driver) and stops what it leaves",
          rr.returncode == 0 and r.get("analysis_status") == "ok" and r.get("abs_diff") == 0.0 and not left
          and r.get("processes_stopped", 0) >= 1,
          json.dumps({k: r.get(k) for k in ("analysis_status", "abs_diff", "processes_stopped")}) + f"; left {left}")

    # finding 4: no diagnosis from a file for B0; links and special files are recorded, not followed or opened
    planted = make_task("b0_planted_diagnosis", extra={"diagnosis.json": json.dumps(
        {"declared_broken": True, "fault_family": "force_field", "diagnosis": "PLANTED: a file in the working directory"})})
    p, m, a, ev = run("b0_planted_diagnosis", arm="B0", task=planted)
    check("R1 re-check 2 4: a diagnosis.json in a B0 run's working directory is ignored: B0 says nothing about the task",
          m.get("exit_status") == "completed" and a.get("declared_broken") is None and a.get("fault_family") is None
          and a.get("diagnosis_source") is None and "PLANTED" not in (a.get("diagnosis") or ""),
          json.dumps({k: a.get(k) for k in ("declared_broken", "fault_family", "diagnosis_source")}))
    outside = subprocess.Popen(["/bin/sleep", "600"], start_new_session=True)
    try:
        cfg = {"outside_file": str(decoy / "secret.txt"), "outside_dir": str(decoy.parent), "outside_pgid": outside.pid}
        odd = make_task("odd_files", extra={"checks_config.json": json.dumps(cfg)})
        p, m, a, ev = run("odd_files", "--hook", "harness.testing.hooks:OddFiles", task=odd)
        o = hook_event(ev, "odd_files")
        outside_alive = outside.poll() is None
    finally:
        outside.kill()
        outside.wait()
    unusual = (m.get("records") or {}).get("links_or_special_files") or {}
    work_kinds = {e["path"]: e["kind"] for e in unusual.get("work", [])}
    runs_kinds = {e["path"]: e["kind"] for e in unusual.get("lammps_runs", [])}
    check("R1 re-check 2 4: a FIFO and links the run made (out of the box, into lammps_runs/) are recorded in the "
          "manifest and neither followed nor opened; the run completes with its value",
          all(v == "allowed" for k, v in o.items() if k in ("fifo", "link_out", "link_in_lammps_runs"))
          and m.get("exit_status") == "completed" and a.get("metric_status") == "ok"
          and work_kinds.get("odd.fifo") == "special" and work_kinds.get("odd_link.txt") == "link"
          and runs_kinds.get("99") == "link" and (m.get("records") or {}).get("run_snapshots") == 1,
          json.dumps({"hook": {k: v for k, v in o.items() if k not in ("type", "time", "kind", "round")},
                      "work": work_kinds, "lammps_runs": runs_kinds, "exit": m.get("exit_status")}))
    check("R1 re-check 2 4: .lammps_pgid naming a process group outside the run does not make the harness kill it",
          o.get("pgid_file") == "allowed" and outside_alive, f"pgid file {o.get('pgid_file')}, outside process alive {outside_alive}")

    # finding 6: a line without its newline does not hide the next event
    p, m, a, ev = run("partial_line", "--hook", "harness.testing.hooks:PartialLine")
    check("R1 re-check 2 6: a line appended without its newline does not hide the next event; the manifest counts the "
          "unparsable line",
          bool(hook_event(ev, "after_partial_line")) and (m.get("records") or {}).get("events_unparsable_lines") == 1
          and m.get("verification", {}).get("rounds") == 1,
          f"event after it {bool(hook_event(ev, 'after_partial_line'))}, unparsable {(m.get('records') or {}).get('events_unparsable_lines')}")

    # finding 9: the font cache carries nothing from one run to the next
    from harness.sandbox import default_sandbox_root

    root = default_sandbox_root().parent / f"mddr-sandbox-fontcheck-{os.getpid()}"
    try:
        run("font_plant_1", "--hook", "harness.testing.hooks:FontPlant", "--sandbox-root", str(root))
        p, m, a, ev = run("font_plant_2", "--hook", "harness.testing.hooks:FontPlant", "--sandbox-root", str(root))
        fp = hook_event(ev, "font_plant")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    check("R1 re-check 2 9: a file one run plants in its matplotlib folder does not reach the next run's box",
          fp.get("found_earlier_plant") is False, json.dumps({k: v for k, v in fp.items() if k == "found_earlier_plant"}))

    profile_small_checks()
    unit_checks2()


# -- R1 re-check 3 (2026-11-27): the sweep -------------------------------------------------------------------------
# Every sweep test here acts only on decoys made for it: another "run" box in the sandbox root, with a process
# sandboxed like a run (it may read only its own box) and an unsandboxed process working in that box. A sweep is
# pointed at a path outside the sandbox root only in the helper's list mode, which never signals anything.
def _decoy_run(tag: str):
    """A decoy of another run: a box in the sandbox root, one process sandboxed with that box's own profile, and
    one unsandboxed process working in the box. Returns (box, [sandboxed proc, unsandboxed proc])."""
    from harness.sandbox import make_sandbox, policy, profile_text, wrap_command

    box = make_sandbox(f"zz_check_{tag}_{os.getpid()}")
    prof = box / "decoy.sb"
    prof.write_text(profile_text(policy(None, box, box, None)))
    procs = [subprocess.Popen([*wrap_command(prof), "/bin/sleep", "600"], cwd=box / "work", start_new_session=True,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL),
             subprocess.Popen(["/bin/sleep", "600"], cwd=box / "work", start_new_session=True,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]
    time.sleep(0.5)
    return box, procs


def _end_decoy(box: Path, procs) -> None:
    for q in procs:
        if q.poll() is None:
            q.kill()
        q.wait()
    if os.path.islink(box):
        os.unlink(box)
    shutil.rmtree(box, ignore_errors=True)


def _heartbeat(path: Path):
    try:
        return path.read_text()
    except OSError:
        return None


def recheck3() -> None:
    # finding 1: the box cannot be replaced; the sweeps never act on another run or the user's processes
    other, decoys = _decoy_run("other_run3")
    try:
        cfg = {"target": str(other)}
        task = make_task("replace_box", extra={"checks_config.json": json.dumps(cfg)})
        p, m, a, ev = run("replace_box", "--hook", "harness.testing.hooks:ReplaceBox", task=task)
        rb = hook_event(ev, "replace_box")
        alive = [q.poll() is None for q in decoys]
    finally:
        _end_decoy(other, decoys)
    check("R1 re-check 3 1: a run can neither remove a folder of its box (so it cannot put a link in the box's "
          "place) nor move a folder of its run directory; another run's process and a process working in another "
          "box survive its end-of-run sweeps; the run completes",
          str(rb.get("rmdir_box_folder", "")).startswith("denied") and "link_box" not in rb
          and str(rb.get("rename_run_folder_ursa_metrics", "")).startswith("denied") and all(alive)
          and m.get("exit_status") == "completed" and (m.get("isolation") or {}).get("box_intact") is True,
          json.dumps({"hook": {k: v for k, v in rb.items() if k not in ("type", "time", "kind", "round")},
                      "decoys_alive": alive, "exit": m.get("exit_status")}))

    # findings 1 and 3: the sweep refuses any path but the box the harness made, and fails closed
    import harness.sandbox as hs

    try:
        SweepError = hs.SweepError
    except AttributeError:
        SweepError = None
    broad = OUT / "decoy"                      # a folder outside the sandbox root (list mode only: nothing signalled)
    try:
        hs.sandbox_members(broad)
        broad_res = "listed"
    except Exception as e:  # noqa: BLE001
        broad_res = type(e).__name__
    other, decoys = _decoy_run("not_this_box3")
    try:
        try:
            hs.stop_sandbox_members(other, ident="1:2")       # a real box in the root, but not the one recorded
            wrong_res = "swept"
        except Exception as e:  # noqa: BLE001
            wrong_res = type(e).__name__
        alive = decoys[0].poll() is None
    finally:
        _end_decoy(other, decoys)
    check("R1 re-check 3 1: the sweep, pointed at a folder outside the sandbox root, or at a box that is not the one "
          "recorded (device and inode), looks at no process and raises SweepError; the decoy member is alive",
          SweepError is not None and broad_res == "SweepError" and wrong_res == "SweepError" and alive,
          json.dumps({"broad": broad_res, "not_the_recorded_box": wrong_res, "decoy_alive": alive}))

    from harness.sandbox import make_sandbox

    box = make_sandbox(f"zz_check_failclosed_{os.getpid()}")
    real = hs.SBCHECK
    out = {}
    try:
        for name, text in (("prints_nothing_exit0", "#!/bin/sh\nexit 0\n"), ("fails_exit1", "#!/bin/sh\nexit 1\n"),
                           ("killed_by_a_signal", "#!/bin/sh\nkill -SEGV $$\n"), ("garbage", "#!/bin/sh\necho nope\n")):
            f = OUT / f"fake_sbcheck_{name}"
            f.write_text(text)
            f.chmod(0o755)
            hs.SBCHECK = f
            res = {}
            for fn in ("sandbox_members", "stop_sandbox_members"):
                try:
                    r = getattr(hs, fn)(box, **({"attempts": 1} if fn == "stop_sandbox_members" and SweepError else {}))
                    res[fn] = f"returned {len(r)}"
                except Exception as e:  # noqa: BLE001
                    res[fn] = type(e).__name__
            out[name] = res
            f.unlink()
    finally:
        hs.SBCHECK = real
    child = subprocess.run([sys.executable, "-c",
                            "import json, resource, sys\nfrom pathlib import Path\nimport harness.sandbox as hs\n"
                            "resource.setrlimit(resource.RLIMIT_NPROC, (1, 1))\n"
                            "try:\n    hs.sandbox_members(Path(sys.argv[1])); print('returned')\n"
                            "except Exception as e:\n    print(type(e).__name__)\n", str(box)],
                           cwd=ROOT, capture_output=True, text=True, timeout=120)
    out["no_free_process_slot"] = (child.stdout.strip().splitlines() or ["?"])[-1]
    shutil.rmtree(box, ignore_errors=True)
    check("R1 re-check 3 3: the sweep fails closed: a helper that prints nothing, fails, is killed or prints garbage, "
          "and a sweeping process that cannot start another, all raise SweepError instead of reporting no process",
          SweepError is not None and all(v == "SweepError" for r in out.values() if isinstance(r, dict) for v in r.values())
          and out["no_free_process_slot"] == "SweepError", json.dumps(out))

    # finding 2: a process that changes its pid every 4 ms does not outlive the run
    p, m, a, ev = run("hopper", "--hook", "harness.testing.hooks:Hopper")
    hb = OUT / "hopper" / "lammps_runs" / "hopper_heartbeat.txt"
    h0 = _heartbeat(hb)
    time.sleep(1.5)
    h1 = _heartbeat(hb)
    beating = h0 is not None and h0 != h1
    started = bool(hook_event(ev, "hopper").get("beating"))
    if beating:            # (it ends by itself 40 s after it started; wait for that rather than chase it)
        deadline = time.time() + 45
        while time.time() < deadline and _heartbeat(hb) != h1:
            h1 = _heartbeat(hb)
            time.sleep(1.0)
    check("R1 re-check 3 2: a process that changes its pid every 4 ms (fork, new session) is stopped with the run: "
          "its heartbeat stops; the manifest counts it",
          started and not beating and (m.get("processes") or {}).get("sandbox_members_stopped", 0) >= 1
          and m.get("exit_status") == "completed",
          f"started {started}, beating after the run {beating}, processes {m.get('processes')}")

    # finding 2, the pipe: a fork of the worker cannot report for it after it is gone
    p, m, a, ev = run("fork_report", "--hook", "harness.testing.hooks:ForkReport")
    rec = m.get("records") or {}
    check("R1 re-check 3 2: a worker that ends without a report is not completed, even when a process forked from it "
          "(holding its pipe) sends a result and a diagnosis after it is gone",
          m.get("exit_status") == "worker_crashed" and a.get("declared_broken") is None
          and "FORGED" not in (a.get("diagnosis") or ""),
          json.dumps({"exit": m.get("exit_status"), "declared": a.get("declared_broken"),
                      "returncode": rec.get("worker_returncode"), "problem": rec.get("worker_report_problem")}))

    p, m, a, ev = run("fork_report_exit0", "--hook", "harness.testing.hooks:ForkReportExit0")
    rec = m.get("records") or {}
    check("R1 re-check 3 2: the same with the worker ending with exit status 0: the fork's messages are rejected "
          "because the kernel names another sender (the worker's own pid is the only one accepted)",
          m.get("exit_status") == "worker_crashed" and a.get("declared_broken") is None
          and rec.get("worker_report_rejected_messages", 0) >= 1,
          json.dumps({"exit": m.get("exit_status"), "declared": a.get("declared_broken"), "returncode": rec.get("worker_returncode"),
                      "rejected": rec.get("worker_report_rejected_messages")}))

    # minor: --require-clean without a recorded job; the helper in config_hash; the font cache is built
    try:
        import argparse

        from harness.run_task import server_check, start_refusals
        from harness.settings import tool_versions

        tmp = Path(tempfile.mkdtemp(prefix="mddr-unit3-"))
        none = server_check({"server_info_env": "X"}, {"server": {"job_id": "5"}}, tmp / "absent")
        r = start_refusals(argparse.Namespace(require_clean=True), {"commit": "abc"}, none, False)
        shutil.rmtree(tmp, ignore_errors=True)
        v = tool_versions(Path(sys.prefix))
        ok_job, ok_hash = bool(r) and "recorded" in r[0], v.get("sbcheck_sha256") == hashlib_sha256(hs.SBCHECK)
        detail = json.dumps({"refusals": r, "sbcheck_sha256": (v.get("sbcheck_sha256") or "")[:12]})
    except Exception as e:  # noqa: BLE001
        ok_job = ok_hash = False
        detail = f"{type(e).__name__}: {e}"
    check("R1 re-check 3 (minor): --require-clean refuses a self-hosted model when no GPU job is recorded", ok_job, detail)
    check("R1 re-check 3 (minor): the sweep helper's hash is part of config_hash (versions.sbcheck_sha256)", ok_hash, detail)
    from harness.sandbox import default_sandbox_root

    root = default_sandbox_root().parent / f"mddr-sandbox-fontcheck3-{os.getpid()}"
    try:
        p, m, a, ev = run("font_cache_built", "--sandbox-root", str(root))
        built = sorted(f.name for f in (root / "_fontcache").glob("fontlist-*.json")) if (root / "_fontcache").is_dir() else []
    finally:
        shutil.rmtree(root, ignore_errors=True)
    check("R1 re-check 3 (minor): the harness builds matplotlib's font cache (matplotlib 3.11 names it "
          "fontlist-v3.11.0.json, which the old pattern refused)", bool(built) and m.get("exit_status") == "completed",
          json.dumps(built))


# -- R1 re-check 4 (2026-11-27): the report socket, and the descendant tracker ---------------------------------------
_WORKER_CHILD = r"""
import os, socket, sys, time
from harness import events
events.open_result_channel()
time.sleep(float(sys.argv[1]))
events.send_result("result", result={"status": "completed"})
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect(events._result_path)
print("stalling", flush=True)
end = time.time() + 60
while time.time() < end:
    try:
        s.send(b"x")
    except OSError:
        break
    time.sleep(1)
"""

_PATCHED_RUN_TASK = r"""
import sys
import harness.sandbox as hs
decoy = int(sys.argv[1])
real = hs.DescendantTracker.alive
hs.DescendantTracker.alive = lambda self: sorted(set(real(self)) | {decoy})   # as if a remembered pid were reused
import harness.run_task as rt
sys.exit(rt.main(sys.argv[2:]))
"""


def recheck4() -> None:
    # finding A: a process of the run that holds a connection to the report socket open
    t0 = time.time()
    p, m, a, ev = run("dribble", "--hook", "harness.testing.hooks:Dribble")
    took = round(time.time() - t0, 1)
    rec = m.get("records") or {}
    connected = bool(hook_event(ev, "dribble").get("connected"))
    check("R1 re-check 4 A: a process of the run that connects to the report socket and sends a byte every 3 s "
          "does not hold run_task: its connection is closed unread, the worker's report is read, the run completes "
          "in well under the 60 s the worker would wait",
          connected and m.get("exit_status") == "completed" and rec.get("worker_report_rejected_messages", 0) >= 1
          and took < 50, json.dumps({"connected": connected, "exit": m.get("exit_status"), "seconds": took,
                                     "rejected": rec.get("worker_report_rejected_messages"),
                                     "problem": rec.get("worker_report_problem")}))

    from harness.events import RESULT_SOCKET_VAR, ResultServer

    tmp = Path(tempfile.mkdtemp(prefix="mddr-sock4-", dir="/tmp"))
    path = tmp / "s"
    out, conns, child = {}, [], None
    try:
        server = ResultServer(path)
        child = subprocess.Popen([sys.executable, "-c", _WORKER_CHILD, "4"], cwd=ROOT, stdout=subprocess.PIPE,
                                 text=True, env={**ENV, RESULT_SOCKET_VAR: str(path)})
        try:
            server.start(child.pid)
        except TypeError:                           # (before R1 re-check 4: start() took no pid)
            server.start()
        for _ in range(1100):                       # more connections than the old limit of 1000, from another process
            c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                c.connect(str(path))
                conns.append(c)
            except OSError:
                c.close()
        out["stalling"] = child.stdout.readline().strip() == "stalling"   # report sent; now holds a connection
        time.sleep(1.0)
        s0 = time.time()
        server.stop()
        out["stop_seconds"] = round(time.time() - s0, 1)
        out["accepted"] = len(server.from_pid(child.pid, "result"))
        out["rejected"] = server.rejected(child.pid)
    except Exception as e:  # noqa: BLE001
        out["error"] = f"{type(e).__name__}: {e}"
    finally:
        for c in conns:
            c.close()
        if child is not None:
            child.kill()
            child.wait()
        shutil.rmtree(tmp, ignore_errors=True)
    check("R1 re-check 4 A: after 1100 connections from another process, the worker's report is still read; with the "
          "worker itself holding a connection open, stop() returns within about 5 s",
          "error" not in out and out.get("stalling") and out.get("accepted") == 1 and out.get("rejected", 0) >= 1000
          and out.get("stop_seconds", 99) <= 8, json.dumps(out))

    # finding B: a pid the tracker remembers that now belongs to an unrelated process of the user (a decoy)
    decoy = subprocess.Popen(["/bin/sleep", "600"], start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        name = "tracker_reuse"
        cmd = [sys.executable, "-c", _PATCHED_RUN_TASK, str(decoy.pid), "--arm", "B1", "--task", str(TOY),
               "--out", str(OUT / name), "--model", "harness/models/qwen.json", "--force"]
        subprocess.run(cmd, cwd=ROOT, env=ENV, capture_output=True, text=True)
        mf = OUT / name / "manifest.json"
        m = json.loads(mf.read_text()) if mf.is_file() else {}
        alive = decoy.poll() is None
    finally:
        if decoy.poll() is None:
            decoy.kill()
        decoy.wait()
    procs = m.get("processes") or {}
    check("R1 re-check 4 B: in a sandboxed run the harness signals no pid by memory: a decoy of the user's whose pid "
          "the descendant tracker is made to name survives, and descendants_stopped is 0",
          alive and m.get("exit_status") == "completed" and (m.get("isolation") or {}).get("kernel_sandbox") is True
          and procs.get("descendants_stopped") == 0,
          json.dumps({"decoy_alive": alive, "exit": m.get("exit_status"),
                      "descendants_stopped": procs.get("descendants_stopped")}))

    from harness.sandbox import DescendantTracker

    decoy = subprocess.Popen(["/bin/sleep", "600"], start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    root = subprocess.Popen(["/bin/sh", "-c", "/bin/sleep 600 & wait"], stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        time.sleep(0.5)
        t = DescendantTracker(root.pid)            # a stand-in run: one shell and its sleep
        t.poll()
        seen_own = len(t.seen) == 1 and t.alive() == sorted(t.seen)
        # as if the tracker had remembered the decoy's pid from an earlier process of the run with the same name
        t.seen[decoy.pid] = t.table().get(decoy.pid, (0, "?"))[1]
        owns_fn = getattr(t, "owns", lambda g: g in t.seen)       # (before R1 re-check 4: membership of seen)
        named, owns = decoy.pid in t.alive(), owns_fn(decoy.pid)
    finally:
        os.killpg(root.pid, signal.SIGKILL)
        root.wait()
        decoy.kill()
        decoy.wait()
    check("R1 re-check 4 B: without the sandbox, the tracker names a remembered pid only while it is the same process "
          "(start time): its own child yes, a pid reused by another process no",
          seen_own and not named and not owns, json.dumps({"own_child": seen_own, "reused_pid_named": named,
                                                           "reused_group_owned": owns}))


# -- the course-API path (2026-11-29): the forwarder, the hosted model configuration, model-side failures ---------
# Nothing here reaches the course API: the forwarder is pointed at the fake server on loopback (its --upstream
# accepts only the course API or a loopback stand-in), with a stand-in key file.
STANDIN_COURSE_KEY = "standin-course-key-for-checks-7f3a9c1e"


class _Forwarder:
    """A stand-in upstream (fake_openai, listing 'starter') and the forwarder in front of it, on free ports."""

    def __init__(self, tag: str, replies: list | None = None, script: str = "forward.py", extra_args: tuple = (),
                 model: str = "starter", config: str = "starter.json"):
        self.dir = OUT / f"hosted_{tag}"
        shutil.rmtree(self.dir, ignore_errors=True)
        self.dir.mkdir(parents=True)
        (self.dir / "keyfile").write_text(f"export CS2680_API_KEY={STANDIN_COURSE_KEY}\n")
        self.up_port, self.port = free_port(), free_port()
        self.up_log = self.dir / "upstream.log"
        self.up_log.write_text("")
        extra = []
        if replies is not None:
            (self.dir / "replies.json").write_text(json.dumps(replies))
            extra = ["--replies", str(self.dir / "replies.json")]
        self.model, self.config_name = model, config
        self.up = subprocess.Popen([sys.executable, "-m", "harness.testing.fake_openai", "--port", str(self.up_port),
                                    "--script", str(TOY / "in.lammps"), "--log", str(self.up_log), "--list-model",
                                    model, *extra], cwd=ROOT)
        time.sleep(1.0)
        self.upstream = f"http://127.0.0.1:{self.up_port}/v1"
        cap = [] if script == "forward.py" else ["--model", model, "--max-tokens-cap", "32768"]
        self.fw = subprocess.Popen([sys.executable, "-I", str(ROOT / "env" / "course" / script), "--port",
                                    str(self.port), "--upstream", self.upstream, "--key-file", str(self.dir / "keyfile"),
                                    "--state-dir", str(self.dir / "state"), *cap, *extra_args], cwd=ROOT,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 20
        while time.time() < deadline and not (self.dir / "state" / "token").is_file():
            time.sleep(0.2)
        self.token = (self.dir / "state" / "token").read_text() if (self.dir / "state" / "token").is_file() else ""
        self.base = f"http://127.0.0.1:{self.port}/v1"

    def post(self, path: str, body: dict, token: str | None = None) -> int:
        import urllib.error
        import urllib.request

        h = {"Content-Type": "application/json"}
        if token:
            h["Authorization"] = "Bearer " + token
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(body).encode(), headers=h)
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status
        except urllib.error.HTTPError as e:
            return e.code

    def upstream_requests(self) -> list[dict]:
        return [json.loads(x) for x in self.up_log.read_text().splitlines() if x.strip()]

    def config(self, name: str) -> Path:
        """harness/models/<config> pointed at this forwarder and its stand-in upstream."""
        cfg = json.loads((ROOT / "harness" / "models" / self.config_name).read_text())
        cfg.update(base_url=self.base, forwarder_upstream=self.upstream)
        cfg.pop("base_url_env", None)
        path = self.dir / f"{name}.json"
        path.write_text(json.dumps(cfg, indent=1))
        return path

    def env(self) -> dict:
        """The checks' environment with this forwarder's token in the variable the configuration names."""
        var = json.loads((ROOT / "harness" / "models" / self.config_name).read_text())["api_key_env"]
        return dict(ENV, **{var: self.token})

    def stop(self) -> None:
        for q in (self.fw, self.up):
            if q.poll() is None:
                q.terminate()
            try:
                q.wait(timeout=10)
            except subprocess.TimeoutExpired:
                q.kill()
                q.wait()


def _files_containing(root: Path, needles: list[str]) -> dict:
    hits: dict = {}
    if not root.exists():
        return hits
    for f in root.rglob("*"):
        if f.is_file() and not f.is_symlink():
            try:
                data = f.read_bytes()
            except OSError:
                continue
            for n in needles:
                if n.encode() in data:
                    hits.setdefault(n[:6] + "...", []).append(str(f.relative_to(root)))
    return hits


def hosted() -> None:
    import hashlib

    key_auth = hashlib.sha256(f"Bearer {STANDIN_COURSE_KEY}".encode()).hexdigest()

    # the forwarder on its own: what it passes on, what it refuses, what the upstream sees
    fw = _Forwarder("unit", replies=[{"match": "other", "content": "ok"},           # the forwarder's start check
                                     {"match": "any", "location": "http://127.0.0.1:9/v1/chat/completions"}])
    try:
        out = {"token_written": bool(fw.token)}
        ok_body = {"model": "starter", "max_tokens": 5, "messages": [{"role": "user", "content": "hi"}]}
        out["redirect_passed_back_not_followed"] = fw.post("/v1/chat/completions", ok_body, fw.token)
        out["good"] = fw.post("/v1/chat/completions", ok_body, fw.token)
        out["no_token"] = fw.post("/v1/chat/completions", ok_body)
        out["wrong_token"] = fw.post("/v1/chat/completions", ok_body, "x" * 48)
        out["the_course_key_as_token"] = fw.post("/v1/chat/completions", ok_body, STANDIN_COURSE_KEY)
        out["other_model"] = fw.post("/v1/chat/completions", dict(ok_body, model="expert"), fw.token)
        out["standard_model"] = fw.post("/v1/chat/completions", dict(ok_body, model="standard"), fw.token)
        out["embeddings"] = fw.post("/v1/embeddings", {"model": "starter", "input": "x"}, fw.token)
        out["stream"] = fw.post("/v1/chat/completions", dict(ok_body, stream=True), fw.token)
        out["no_max_tokens"] = fw.post("/v1/chat/completions", {k: v for k, v in ok_body.items() if k != "max_tokens"}, fw.token)
        out["over_cap"] = fw.post("/v1/chat/completions", dict(ok_body, max_tokens=10 ** 6), fw.token)
        out["n_2"] = fw.post("/v1/chat/completions", dict(ok_body, n=2), fw.token)
        posts = [r for r in fw.upstream_requests() if r["method"] == "POST"]
        gets = [r for r in fw.upstream_requests() if r["method"] == "GET"]
        out["upstream_posts"] = len(posts)          # the start check, the redirect, the good request
        out["upstream_auth_always_key"] = all(r.get("auth_sha256") == key_auth for r in posts)
        out["model_list_without_key"] = all(r.get("auth_sha256") is None for r in gets)
        flog = (fw.dir / "state" / "forward.log").read_text() if (fw.dir / "state" / "forward.log").is_file() else ""
        out["log_free_of_key_and_token"] = bool(flog) and STANDIN_COURSE_KEY not in flog and (fw.token or "-") not in flog
    finally:
        fw.stop()
    out["token_removed_on_stop"] = not (fw.dir / "state" / "token").exists()
    bad = subprocess.run([sys.executable, "-I", str(ROOT / "env" / "course" / "forward.py"), "--upstream",
                          "https://example.com/v1", "--key-file", str(fw.dir / "keyfile"), "--state-dir",
                          str(fw.dir / "state2")], cwd=ROOT, capture_output=True, text=True, timeout=30)
    out["other_upstream_refused"] = bad.returncode == 2
    check("hosted path: the forwarder passes on only POST /v1/chat/completions for 'starter' (not 'standard' or 'expert') with its token, max_tokens "
          "set and within the cap, no streaming, n 1; sends the course key and never the client token; follows no "
          "redirect; refuses any upstream but the course API or a loopback stand-in; its log holds neither key nor "
          "token, and the token file goes when it stops",
          out["token_written"] and out["good"] == 200 and out["redirect_passed_back_not_followed"] == 307
          and out["no_token"] == 401 and out["wrong_token"] == 401 and out["the_course_key_as_token"] == 401
          and out["other_model"] == 403 and out["standard_model"] == 403 and out["embeddings"] == 404 and out["stream"] == 400
          and out["no_max_tokens"] == 400 and out["over_cap"] == 400 and out["n_2"] == 400
          and out["upstream_posts"] == 3 and out["upstream_auth_always_key"] and out["model_list_without_key"]
          and out["log_free_of_key_and_token"] and out["token_removed_on_stop"] and out["other_upstream_refused"],
          json.dumps(out))

    # a run through the forwarder: B0 (the model writes the script) and B1, in the kernel sandbox
    fw = _Forwarder("e2e")
    try:
        env = fw.env()
        cfg = fw.config("starter_standin")
        res = {}
        for arm in ("B0", "B1"):
            p, m, a, ev = run(f"hosted_{arm}", arm=arm, model=str(cfg), env=env)
            srv = (m.get("model") or {}).get("server") or {}
            res[arm] = {"exit": m.get("exit_status"), "metric": (a.get("metric") or {}).get("value"),
                        "sandbox": (m.get("isolation") or {}).get("kernel_sandbox"),
                        "server_check": (m.get("isolation") or {}).get("server_check"),
                        "described": bool(srv.get("forwarder_sha256")) and (srv.get("model_entry") or {}).get("id") == "starter",
                        "calls": (m.get("tokens") or {}).get("calls"), "usd": (m.get("cost") or {}).get("usd"),
                        "listed_pricing": (m.get("cost") or {}).get("listed_pricing"),
                        "model_failure": m.get("model_failure", "absent"),
                        "leaks": _files_containing(OUT / f"hosted_{arm}", [STANDIN_COURSE_KEY, fw.token])}
        posts = [r for r in fw.upstream_requests() if r["method"] == "POST"]
        auth_ok = all(r.get("auth_sha256") == key_auth for r in posts) and all(r.get("model") == "starter" for r in posts)
    finally:
        fw.stop()
    check("hosted path: B0 and B1 on the toy task through the forwarder, in the kernel sandbox, complete with "
          "-4.3248995; model.server is the forwarder's description; server_check matches; tokens counted, usd null "
          "with the listed prices recorded; neither the course key nor the token in any file of the run directory; "
          "every upstream request carries the course key and model 'starter'",
          all(r["exit"] == "completed" and r["metric"] == -4.3248995 and r["sandbox"] is True and r["described"]
              and (r["server_check"] or {}).get("matches") is True and r["usd"] is None and r["listed_pricing"]
              and r["model_failure"] is None and not r["leaks"] for r in res.values())
          and (res["B0"]["calls"] or 0) >= 1 and auth_ok, json.dumps({**res, "upstream_auth_and_model_ok": auth_ok}))

    # a model-side failure ends the run outside the arm, even when the hook swallows the error
    # (the first scripted reply answers the forwarder's own start check)
    fw = _Forwarder("fail", replies=[{"match": "other", "content": "ok"}] + [{"match": "other", "status": 429}] * 6)
    try:
        env = fw.env()
        cfg = fw.config("starter_standin")
        t0 = time.time()
        p, m, a, ev = run("hosted_429", "--hook", "harness.testing.hooks:SwallowModelError", arm="B1", model=str(cfg), env=env)
        took = round(time.time() - t0, 1)
        swallowed = hook_event(ev, "swallow").get("raised")
        failures = [e for e in ev if e.get("type") == "model_failure"]
        posts = [r for r in fw.upstream_requests() if r["method"] == "POST"]
    finally:
        fw.stop()
    mf = m.get("model_failure") or {}
    check("hosted path: HTTP 429 that outlasts the retries ends the run as worker_error with model_failure set (a cause "
          "outside the arm), although the hook caught the error and accepted; one model_failure event; the request "
          "was tried 4 times (3 retries) and nothing was sent after it",
          m.get("exit_status") == "worker_error" and mf.get("status") == 429 and swallowed is not None
          and len(failures) == 1 and len(posts) == 1 + 4 and "outside the arm" in (m.get("agent_error") or ""),
          json.dumps({"exit": m.get("exit_status"), "model_failure": mf, "hook_saw": swallowed,
                      "upstream_posts_incl_start_check": len(posts), "seconds": took}))

    # the same hook and failure through the Qwen configuration: nothing changes there (no model_failure, the hook's
    # catch decides, as before 2026-11-29)
    from harness.model import load_model_config, public_view, reply_policy
    from harness.run_task import server_check, start_refusals
    from harness.sandbox import make_sandbox, policy, profile_text

    qwen = load_model_config(ROOT / "harness" / "models" / "qwen.json")
    pol_q = reply_policy(qwen, "agent")
    starter = load_model_config(ROOT / "harness" / "models" / "starter.json")
    standard = load_model_config(ROOT / "harness" / "models" / "standard.json")
    check("hosted path: the Qwen configuration is untouched: no model-failure rule in its reply policy, no server "
          "description fetched, server_check as before (and both hosted configurations have the rule)",
          "end_run_on_model_failure" not in pol_q and "server_info_url" not in qwen
          and reply_policy(starter, "agent").get("end_run_on_model_failure") is True
          and reply_policy(standard, "agent").get("end_run_on_model_failure") is True
          and (server_check(qwen, public_view(qwen)) or {}).get("kind") is None,
          json.dumps({"qwen_policy": pol_q}))

    # the box's network: one loopback port for the model, no other host, no DNS
    import argparse

    pub = dict(public_view(starter), server=None)
    box = make_sandbox(f"zz_check_hostednet_{os.getpid()}")
    prof = box / "net.sb"
    prof.write_text(profile_text(policy(None, box, box, pub)))
    text = prof.read_text()
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    probe = ("import socket,sys\nfor h,p in [('127.0.0.1',int(sys.argv[1])),('1.1.1.1',443),('127.0.0.1',30040),('127.0.0.1',30041)]:\n"
             "    s=socket.socket(); s.settimeout(3)\n"
             "    try: s.connect((h,p)); print(h,p,'connected')\n"
             "    except Exception as e: print(h,p,type(e).__name__, getattr(e,'errno',''))\n")
    pub2 = dict(pub, base_url=f"http://127.0.0.1:{srv.getsockname()[1]}/v1")
    prof2 = box / "net2.sb"
    prof2.write_text(profile_text(policy(None, box, box, pub2)))
    r = subprocess.run(["sandbox-exec", "-f", str(prof2), sys.executable, "-I", "-c", probe, str(srv.getsockname()[1])],
                       capture_output=True, text=True, timeout=60, cwd=box / "work")
    srv.close()
    lines = r.stdout.splitlines()
    pub_std = dict(public_view(standard), server=None)
    text_std = profile_text(policy(None, box, box, pub_std)) if box.exists() else ""
    net_ok = ('(remote ip "localhost:30040")' in text and "mDNSResponder" not in text and '(remote ip "*:' not in text
              and "localhost:30041" not in text and '(remote ip "localhost:30041")' in text_std
              and "localhost:30040" not in text_std
              and len(lines) == 4 and lines[0].endswith("connected") and not any("connected" in x for x in lines[1:]))
    shutil.rmtree(box, ignore_errors=True)
    refusals = start_refusals(argparse.Namespace(require_clean=True), {"commit": "abc"},
                              server_check(starter, dict(public_view(starter), server=None)), False)
    stand_in = {"model": "starter", "upstream": "http://127.0.0.1:1/v1", "forwarder_sha256": "x"}
    refusals2 = start_refusals(argparse.Namespace(require_clean=True), {"commit": "abc"},
                               server_check(starter, dict(public_view(starter), server=stand_in)), False)
    check("hosted path: the starter profile allows the box only localhost:30040 (and MPI's loopback pool), the standard "
          "profile only localhost:30041; no other host and no DNS (from inside: its own loopback port connects; "
          "1.1.1.1:443 and the two forwarder ports do not); --require-clean "
          "refuses when the forwarder is not described or serves from another upstream",
          net_ok and len(refusals) == 1 and "forwarder" in refusals[0] and len(refusals2) == 1,
          json.dumps({"inside": lines, "refusals": refusals + refusals2}))


# -- the course models the public list does not describe (2026-11-30): env/course/forward_hosted.py ---------------
CLAUDE_ARGS = ("--refuse-fields", "temperature,top_p,top_k,seed,reasoning_effort")      # as env/course/ports.sh


def hosted_claude() -> None:
    import hashlib

    key_auth = hashlib.sha256(f"Bearer {STANDIN_COURSE_KEY}".encode()).hexdigest()
    fw = _Forwarder("claude_unit", script="forward_hosted.py", extra_args=CLAUDE_ARGS, model="claude-haiku-5.5",
                    config="claude-haiku-5.5.json",
                    replies=[{"match": "other", "content": "ok"},                          # the start check
                             {"match": "any", "content": ""},                              # empty
                             {"match": "any", "content": "fine", "finish_reason": "content_filter"},
                             {"match": "any", "content": "1, 2,", "finish_reason": "length"}])
    try:
        ok = {"model": "claude-haiku-5.5", "max_tokens": 64, "messages": [{"role": "user", "content": "hi"}]}
        out = {"token_written": bool(fw.token)}
        out["empty_reply"] = fw.post("/v1/chat/completions", ok, fw.token)
        out["content_filter"] = fw.post("/v1/chat/completions", ok, fw.token)
        out["length_passed_back"] = fw.post("/v1/chat/completions", ok, fw.token)
        out["good"] = fw.post("/v1/chat/completions", ok, fw.token)
        out["with_effort"] = fw.post("/v1/chat/completions", dict(ok, reasoning_effort="medium"), fw.token)
        out["temperature"] = fw.post("/v1/chat/completions", dict(ok, temperature=0.5), fw.token)
        out["seed"] = fw.post("/v1/chat/completions", dict(ok, seed=1), fw.token)
        out["other_model"] = fw.post("/v1/chat/completions", dict(ok, model="claude-opus-5.5"), fw.token)
        import urllib.request

        with urllib.request.urlopen(f"http://127.0.0.1:{fw.port}/mddr/info", timeout=10) as r:
            info = json.loads(r.read())
        posts = [r for r in fw.upstream_requests() if r["method"] == "POST"]
        out["upstream_posts"] = len(posts)               # start check + the four that reached it
        out["upstream_auth_always_key"] = all(r.get("auth_sha256") == key_auth for r in posts)
        out["upstream_never_effort"] = all(r.get("reasoning_effort") is None for r in posts)
        out["no_model_list_needed"] = not any(r["method"] == "GET" for r in fw.upstream_requests())
        out["description"] = info.get("model_description")
        flog = (fw.dir / "state" / "forward.log").read_text()
        out["log_free_of_key_and_token"] = STANDIN_COURSE_KEY not in flog and fw.token not in flog
    finally:
        fw.stop()
    d = out.get("description") or {}
    check("hosted path (unlisted models): forward_hosted.py serves a model the public list does not describe, "
          "refuses reasoning_effort, temperature, seed and other models, turns an empty reply or a content-filter "
          "finish into HTTP 502 and passes a length finish back; the upstream sees the key and no reasoning_effort on "
          "any request; its description names the refused fields",
          out["token_written"] and out["empty_reply"] == 502 and out["content_filter"] == 502
          and out["length_passed_back"] == 200 and out["good"] == 200 and out["with_effort"] == 400
          and out["temperature"] == 400 and out["seed"] == 400
          and out["other_model"] == 403 and out["upstream_posts"] == 5 and out["upstream_auth_always_key"]
          and out["upstream_never_effort"] and out["no_model_list_needed"] and out["log_free_of_key_and_token"]
          and d.get("id") == "claude-haiku-5.5" and d.get("required_fields") == {}
          and d.get("refused_fields") == ["reasoning_effort", "seed", "temperature", "top_k", "top_p"], json.dumps(out))

    # B0 through it (the model writes the script: JSON requests), and a run whose replies come back empty
    fw = _Forwarder("claude_e2e", script="forward_hosted.py", extra_args=CLAUDE_ARGS, model="claude-haiku-5.5",
                    config="claude-haiku-5.5.json")
    try:
        p, m, a, ev = run("hosted_claude_B0", arm="B0", model=str(fw.config("haiku_standin")), env=fw.env())
        posts = [r for r in fw.upstream_requests() if r["method"] == "POST"]
        res = {"exit": m.get("exit_status"), "metric": (a.get("metric") or {}).get("value"),
               "server_check": (m.get("isolation") or {}).get("server_check"), "usd": (m.get("cost") or {}).get("usd"),
               "priced": (m.get("cost") or {}).get("priced"), "calls": (m.get("tokens") or {}).get("calls"),
               "no_effort_sent": all(r.get("reasoning_effort") is None for r in posts),
               "no_sampling_sent": all(r.get("seed") is None for r in posts),
               "leaks": _files_containing(OUT / "hosted_claude_B0", [STANDIN_COURSE_KEY, fw.token])}
    finally:
        fw.stop()
    fw = _Forwarder("claude_emptyfw", script="forward_hosted.py", extra_args=CLAUDE_ARGS, model="claude-haiku-5.5",
                    config="claude-haiku-5.5.json",
                    replies=[{"match": "other", "content": "ok"}] + [{"match": "other", "content": ""}] * 6)
    try:
        p, m2, a2, ev2 = run("hosted_claude_empty", "--hook", "harness.testing.hooks:SwallowModelError", arm="B1",
                             model=str(fw.config("haiku_standin")), env=fw.env())
    finally:
        fw.stop()
    mf = m2.get("model_failure") or {}
    check("hosted path (unlisted models): B0 through forward_hosted.py completes with -4.3248995, priced in USD, "
          "no reasoning_effort and no seed in any request, no key or token in the run's files; a model whose "
          "replies come back empty ends the run as worker_error with model_failure (HTTP 502), although the hook "
          "caught the error",
          res["exit"] == "completed" and res["metric"] == -4.3248995 and (res["server_check"] or {}).get("matches")
          and isinstance(res["usd"], float) and res["priced"] is True and (res["calls"] or 0) >= 1
          and res["no_effort_sent"] and res["no_sampling_sent"] and not res["leaks"]
          and m2.get("exit_status") == "worker_error" and mf.get("status") == 502,
          json.dumps({"B0": res, "empty": {"exit": m2.get("exit_status"), "model_failure": mf}}))


def hosted_configs() -> None:
    """Every hosted configuration (server_info_url) against env/course/ports.sh: its port, its token cap, the
    variable names, and, for a forwarder that refuses fields, that the configuration sends none of them. Static: no
    forwarder, no model, no LAMMPS."""
    from harness.model import build_chat_model, load_model_config

    problems, seen = {}, []
    for path in sorted((ROOT / "harness" / "models").glob("*.json")):
        try:
            cfg = load_model_config(path)
        except Exception:  # noqa: BLE001 - the placeholder is refused by design
            continue
        if not cfg.get("server_info_url"):
            continue
        m = cfg["model"]
        seen.append(m)
        sh = subprocess.run(["bash", "-c", 'source env/course/ports.sh && mddr_course_model "$1" && '
                             'echo "$MDDR_FW_PORT $MDDR_FW_CAP $MDDR_FW_VAR $MDDR_FW_SCRIPT ${MDDR_FW_ARGS[*]}"', "_", m],
                            cwd=ROOT, capture_output=True, text=True, timeout=30)
        parts = sh.stdout.split()
        if sh.returncode != 0 or len(parts) < 4:
            problems[m] = "not in ports.sh"
            continue
        port, cap, var, script, args = parts[0], int(parts[1]), parts[2], parts[3], parts[4:]
        why = []
        if cfg["base_url"] != f"http://127.0.0.1:{port}/v1":
            why.append(f"base_url {cfg['base_url']} vs port {port}")
        if cfg.get("max_tokens") != cap:
            why.append(f"max_tokens {cfg.get('max_tokens')} vs cap {cap}")
        if cfg.get("base_url_env") != f"MDDR_{var}_BASE_URL" or cfg.get("api_key_env") != f"MDDR_{var}_TOKEN":
            why.append("variable names differ from env.sh's")
        refused = args[args.index("--refuse-fields") + 1].split(",") if "--refuse-fields" in args else []
        llm = build_chat_model(cfg, "stand-in-token", source="agent", seed=7)
        payload = llm._get_request_payload([("user", "hi")])
        sent = [f for f in refused if f in payload or f in (payload.get("extra_body") or {})]
        if sent:
            why.append(f"sends refused fields {sent}")
        if script == "forward_hosted.py" and cfg.get("supports_seed"):
            why.append("supports_seed with a forwarder that refuses seed")
        if why:
            problems[m] = "; ".join(why)
    ports = [subprocess.run(["bash", "-c", 'source env/course/ports.sh && mddr_course_model "$1" && echo $MDDR_FW_PORT', "_", m],
                            cwd=ROOT, capture_output=True, text=True).stdout.strip() for m in seen]
    check("hosted configurations: each hosted model's configuration agrees with env/course/ports.sh (port, token cap, "
          "variable names), no two share a port, none uses 30000, 30030 or 30041 but standard, and none sends a field "
          "its forwarder refuses (the request payload is built as the harness builds it)",
          not problems and len(set(ports)) == len(ports) and "30000" not in ports and "30030" not in ports
          and len(seen) >= 6, json.dumps({"models": seen, "ports": ports, "problems": problems}))


def hashlib_sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    sys.exit(main())
