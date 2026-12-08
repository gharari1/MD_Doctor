"""The reproduction kit's batch driver (inside the runner container). A Python port of the parts of our batch driver
(runs/_prepared_*/_driver/driver.zsh) that do not depend on macOS, git or the course forwarders.

    printf '%s\\n' "$TOKEN" | python driver.py --batch-dir /out/<batch> --kind devpilot --arms B0,B1,D1,D2 \\
        --model-json /out/<batch>/_driver/model.json --fw http://mddr-fw:30050

The arms (reference/expected.json "arms"): Baseline (B0) is harness arm B0; Full LLM check (B1), MD Doctor (D1) and
MD Doctor 2 (D2) are the rewrite-first arms RVLC, RVG1 and RVD2 (tools/rvlc, tools/rvG1, tools/rvD2), run through
rv_wrap.py (the arms' files unchanged, the kernel sandbox off). B0, B1 and D1 run from /opt/mddr/project (src at
71c4cee06), D2 from /opt/mddr/project-d2 (src at 1f39d7254); both roots hold the same harness, suite and arms.

The per-batch token arrives on stdin and reaches each harness.run_task on a pipe (MDDR_KEY_FD), as our driver passed
it on descriptor 3: never an argument, never in an environment, never in a file.

What it does, in order:
1. builds or checks the run list (runlist.py) in _driver/runlist.txt;
2. pins: pin_container.py (harness.pin with kernel_sandbox off, as the runs use it) gives config_hash and the hook hashes; the B2/D1/D2 hook hash must equal ours for the
   chosen code (v1.4 f510bdc4f8b4..., v2.0 3ac657a21325...) and B1's must equal 98e44452b19c...; a resumed batch
   must have the config_hash of its first start (_driver/pins.txt), or nothing runs;
3. runs the list one run at a time with harness.run_task --no-kernel-sandbox and the pins as --expect-config-hash /
   --expect-hook-hash, under a watchdog (task timeout + 15 min after the start, or 10 min after agent_end);
4. before each launch: the STOP file (_driver/STOP), the forwarder's /health, and its dollar tally against the cap
   (/mddr/stats); after each run: the manifest's model_failure decides whether the run is lost (an outside cause:
   rerun at most twice, as <run>__r1, __r2) or the batch stops (401, 402 (the cap), 403).
Scoring is not done here: the runner container has no suite/private. score_batch.py does it in the scorer container.
Exit codes: 0 every run of the list attempted, 5 forwarder unreachable, 13 pin mismatch, 16 bad input, 17 the
provider refused the key or the cap was reached, 18 the provider kept failing, 19 the dollar cap, 20 interrupted,
0 with a STOP file (stopped on request).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

PROJECT = Path(os.environ.get("MDDR_PROJECT", "/opt/mddr/project"))
ROOTS = {"vG1": PROJECT, "rvD2": Path("/opt/mddr/project-d2")}
EXPECT_OPT = {"rvlc": "--expect-rvlc-hash", "rvG1": "--expect-rvG1-hash", "rvD2": "--expect-rvd2-hash"}
REPRO = Path(__file__).resolve().parent.parent
PY = sys.executable
TASK_TIMEOUT_S = 3600
WATCHDOG_S = TASK_TIMEOUT_S + 900
AFTER_AGENT_END_S = 600
MAX_RERUNS = 2
MAX_LOST_IN_A_ROW = 4


class Stop(Exception):
    def __init__(self, code: int, why: str):
        super().__init__(why)
        self.code, self.why = code, why


def arm_table() -> dict:
    """kit arm -> {"ours": RVLC.., "label", "tools": rvlc.. or None, "src": vG1|rvD2, "hook": hash or None}"""
    return json.loads((REPRO / "reference" / "expected.json").read_text())["arms"]


def child_env(root: Path = PROJECT) -> dict:
    return {"PATH": f"{Path(PY).parent}:/usr/bin:/bin", "HOME": os.environ.get("HOME", "/home/mddr"),
            "LANG": "C.UTF-8", "MDDR_PROJECT": str(root)}


def get_json(url: str, timeout: float = 10):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read(1 << 20))


class Driver:
    def __init__(self, a, token: str):
        self.a, self.token = a, token
        self.bd = Path(a.batch_dir)
        self.d = self.bd / "_driver"
        self.m = self.bd / "_meta"
        self.d.mkdir(parents=True, exist_ok=True)
        self.m.mkdir(parents=True, exist_ok=True)
        self.fw = a.fw.rstrip("/")
        self.lost_in_a_row = 0

    def log(self, msg: str):
        line = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} [{self.a.kind}] {msg}"
        with open(self.d / "driver.log", "a") as f:
            f.write(line + "\n")
        print(f"driver {time.strftime('%H:%M:%S')} {msg}", flush=True)

    def finish(self, code: int, why: str) -> int:
        (self.d / f"STATUS.{self.a.kind}").write_text(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {self.a.kind} exit={code} {why}\n")
        self.log(f"EXIT {code}: {why}")
        return code

    # ---- setup -------------------------------------------------------------------------------------------------------
    def runlist(self) -> list[tuple[str, str, str, int]]:
        cmd = [PY, str(REPRO / "container" / "runlist.py"), "--kind", self.a.kind, "--arms", self.a.arms,
               "--out", str(self.d / "runlist.txt")]
        if self.a.task:
            cmd += ["--task", self.a.task, "--seed", str(self.a.seed)]
        r = subprocess.run(cmd, capture_output=True, text=True, env=child_env(), cwd=PROJECT)
        self.log((r.stdout + r.stderr).strip())
        if r.returncode:
            raise Stop(16, "the run list could not be built (see driver.log)")
        rows = []
        for line in (self.d / "runlist.txt").read_text().splitlines():
            if line and not line.startswith("#"):
                b, t, arm, s = line.split()
                rows.append((b, t, arm, int(s)))
        return rows

    def pins(self) -> dict:
        """H_CONFIG (one value for every arm: same harness, settings, model and tools in both roots), each arm's hook
        hash (must equal ours of record) and each rewrite-first arm's own pin (H_RVLC/H_RVG1/H_RVD2 as the container
        computes it: its H_CONFIG is the container's, so it is not the Mac's value)."""
        table, arms = arm_table(), self.a.arms.split(",")
        got = {"H_CONFIG": None, "hook": {}, "arm_pin": {}}
        for arm in arms:
            t = table[arm]
            root = ROOTS[t["src"]]
            if t["tools"] is None:
                # harness.pin pins the default settings (kernel sandbox on); our runs pass --no-kernel-sandbox
                cmd = [PY, str(Path(__file__).resolve().parent / "pin_container.py"), "--model", self.a.model_json]
                pat = r"^(H_CONFIG)=([0-9a-f]{64})$"
            else:
                cmd = [PY, str(Path(__file__).resolve().parent / "rv_wrap.py"), "pin", t["tools"], "--model",
                       self.a.model_json]
                pat = r"^(H_CONFIG|H_HOOK|H_ARM)=([0-9a-f]{64})$"
            r = subprocess.run(cmd, capture_output=True, text=True, env=child_env(root), cwd=root, timeout=600)
            h = dict(re.findall(pat, r.stdout, flags=re.M))
            if "H_CONFIG" not in h or (t["tools"] and len(h) != 3):
                raise Stop(13, f"the pin of {arm} failed: {(r.stderr or r.stdout).strip()[-300:]}")
            if got["H_CONFIG"] and h["H_CONFIG"] != got["H_CONFIG"]:
                raise Stop(13, f"{arm}'s config_hash {h['H_CONFIG'][:12]} differs from the other arms' "
                               f"({got['H_CONFIG'][:12]}): the two project roots are not the same")
            got["H_CONFIG"] = h["H_CONFIG"]
            if t["tools"]:
                if h["H_HOOK"] != t["hook"]:
                    raise Stop(13, f"the hook hash of {arm} ({t['ours']}) is {h['H_HOOK'][:12]}, not ours of record "
                                   f"({t['hook'][:12]}): the src/ tree of {root} is not {t['src']}")
                got["hook"][arm], got["arm_pin"][arm] = h["H_HOOK"], h["H_ARM"]
            else:
                got["hook"][arm], got["arm_pin"][arm] = "none", "none"
        info = get_json(self.fw + "/mddr/info")
        stamp = time.strftime("%Y%m%dT%H%M%S")
        (self.d / f"forwarder_info_{stamp}.json").write_text(json.dumps(info, indent=2, sort_keys=True) + "\n")
        pins_file = self.d / "pins.txt"
        arm_part = " ".join(f"{a}={table[a]['ours']}:{got['arm_pin'][a]}" for a in arms)
        if pins_file.exists():
            first = pins_file.read_text().splitlines()[0]
            h0 = re.search(r"H_CONFIG=([0-9a-f]{64})", first).group(1)
            if h0 != got["H_CONFIG"] or arm_part not in first:
                raise Stop(13, f"config_hash {got['H_CONFIG'][:12]} or an arm's pin differs from this batch's start "
                               f"({h0[:12]}): image, model configuration, forwarder or settings changed; start a new "
                               "batch folder")
        with open(pins_file, "a") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} model={info.get('model')} upstream={info.get('upstream')} "
                    f"H_CONFIG={got['H_CONFIG']} {arm_part} forwarder_sha256={info.get('forwarder_sha256', '')[:12]}\n")
        self.log(f"pins: H_CONFIG={got['H_CONFIG'][:12]} "
                 + " ".join(f"{a}({table[a]['ours']})={got['arm_pin'][a][:12]}" for a in arms)
                 + f"; model {info.get('model')} via {info.get('upstream')}")
        return got

    # ---- checks before a launch ------------------------------------------------------------------------------------------
    def stats(self) -> dict:
        return get_json(self.fw + "/mddr/stats")

    def prelaunch(self):
        if (self.d / "STOP").exists():
            raise Stop(0, "STOP file present (stopped on request)")
        for i in range(10):
            try:
                urllib.request.urlopen(self.fw + "/health", timeout=10).read()
                break
            except OSError:
                self.log(f"forwarder /health did not answer; retry in 15 s ({i + 1}/10)")
                time.sleep(15)
        else:
            raise Stop(5, "the forwarder does not answer")
        st = self.stats()
        if st.get("usd", 0) >= st.get("cap_usd", 0):
            raise Stop(19, f"dollar cap: ${st.get('usd'):.4f} spent of ${st.get('cap_usd')}; no run started")
        free = shutil.disk_usage(self.bd).free
        if free < 2 << 30:
            raise Stop(3, f"less than 2 GB free where the runs are written ({free >> 20} MB)")

    # ---- one run -------------------------------------------------------------------------------------------------------
    def run_one(self, run: str, task: str, arm: str, seed: int, block: str, hook_hash: str, h_config: str,
                arm_pin: str, rerun_of: str | None) -> str:
        t = arm_table()[arm]
        root = ROOTS[t["src"]]
        out = self.bd / run
        meta_path = self.m / f"{run}.json"
        taskdir = root / ("harness/toy/tasks" if self.a.kind == "toy" else "suite/tasks") / task
        st = self.stats()
        meta = {"run": run, "out": str(out), "task": task, "arm": arm, "variant": t["ours"], "label": t["label"],
                "seed": seed, "block": block, "hook_hash": hook_hash, "h_config": h_config, "arm_pin": arm_pin,
                "src": t["src"], "root": str(root), "rerun_of": rerun_of, "code": "rv",
                "kind": self.a.kind, "start": time.time(), "usd_before": st.get("usd"), "configuration": "container"}
        meta_path.write_text(json.dumps(meta, indent=2) + "\n")
        self.log(f"start {run}{f' (rerun of {rerun_of})' if rerun_of else ''}; spend so far ${st.get('usd', 0):.4f}")
        common = ["--task", str(taskdir), "--seed", str(seed), "--model", self.a.model_json, "--out", str(out),
                  "--expect-config-hash", h_config, "--expect-hook-hash", hook_hash]
        if t["tools"] is None:
            cmd = [PY, "-m", "harness.run_task", "--arm", "B0", *common, "--no-kernel-sandbox"]
        else:
            cmd = [PY, str(Path(__file__).resolve().parent / "rv_wrap.py"), "run", t["tools"], *common,
                   EXPECT_OPT[t["tools"]], arm_pin] + (["--no-early-diagnostic"] if t["tools"] == "rvD2" else [])
        r, w = os.pipe()
        os.write(w, self.token.encode())
        os.close(w)
        env = child_env(root)
        env["MDDR_KEY_FD"] = str(r)
        t0 = time.time()
        with open(self.m / f"{run}.stdout", "w") as so:
            proc = subprocess.Popen(cmd, cwd=root, env=env, stdout=so, stderr=subprocess.STDOUT, pass_fds=(r,),
                                    stdin=subprocess.DEVNULL)
        os.close(r)
        hung, agent_end = False, 0.0
        while proc.poll() is None:
            time.sleep(10)
            now = time.time()
            ev = out / "events.jsonl"
            if not agent_end and ev.is_file() and re.search(r'"type": *"agent_end"', ev.read_text(errors="replace")):
                agent_end = now
            if now - t0 > WATCHDOG_S or (agent_end and now - agent_end > AFTER_AGENT_END_S):
                hung = True
                self.log(f"WATCHDOG: {run} still running {int(now - t0)} s after start; SIGTERM to run_task")
                proc.send_signal(signal.SIGTERM)
                try:
                    proc.wait(timeout=120)
                except subprocess.TimeoutExpired:
                    self.log("run_task still alive 2 min after SIGTERM; SIGKILL")
                    proc.kill()
                break
        rc = proc.wait()
        manifest = {}
        try:
            manifest = json.loads((out / "manifest.json").read_text())
        except (OSError, ValueError):
            pass
        mf = manifest.get("model_failure")
        status = mf.get("status") if isinstance(mf, dict) else None
        cls = "none" if not mf else "auth" if status in (401, 402, 403) else "lost"
        meta.update({"end": time.time(), "rc": rc, "hung": hung, "agent_end_seen": agent_end or None,
                     "exit_status": manifest.get("exit_status"), "model_failure": mf, "model_failure_class": cls,
                     "usd_after": self.stats().get("usd")})
        meta_path.write_text(json.dumps(meta, indent=2) + "\n")
        self.log(f"end {run} rc={rc} exit_status={manifest.get('exit_status')} hung={hung} wall={int(time.time() - t0)} s"
                 + (f" model failure: {cls} (status {status})" if mf else ""))
        return cls

    # ---- the list ------------------------------------------------------------------------------------------------------
    def go(self) -> int:
        try:
            rows = self.runlist()
            self.prelaunch()
            pins = self.pins()
            with open(self.d / "invocations.txt", "a") as f:
                f.write(f"{int(time.time())} {self.a.kind} start\n")
            for block, task, arm, seed in rows:
                hook = pins["hook"][arm]
                base = f"{task}__{arm}__s{seed}"
                for k in range(MAX_RERUNS + 1):
                    run = base if k == 0 else f"{base}__r{k}"
                    meta = self.m / f"{run}.json"
                    if meta.exists() or (self.bd / run).exists():
                        try:
                            done = json.loads(meta.read_text()).get("model_failure_class")
                        except (OSError, ValueError):
                            done = None
                        if done == "lost":
                            continue
                        break
                    self.prelaunch()
                    cls = self.run_one(run, task, arm, seed, block, hook, pins["H_CONFIG"], pins["arm_pin"][arm],
                                       base if k else None)
                    if cls == "auth":
                        st = self.stats()
                        raise Stop(19 if st.get("cap_reached") else 17,
                                   "the dollar cap was reached" if st.get("cap_reached")
                                   else "the provider refused the key or the budget (HTTP 401/402/403)")
                    if cls != "lost":
                        self.lost_in_a_row = 0
                        break
                    self.lost_in_a_row += 1
                    if self.lost_in_a_row >= MAX_LOST_IN_A_ROW:
                        raise Stop(18, f"{self.lost_in_a_row} runs in a row lost to model failures; the provider keeps "
                                       "failing. Run the same command again later to resume")
                    self.log("run lost to a model failure (outside the arm); waiting 120 s")
                    time.sleep(120)
            return self.finish(0, "all runs of runlist.txt attempted")
        except Stop as s:
            return self.finish(s.code, s.why)
        except KeyboardInterrupt:
            return self.finish(20, "interrupted")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--batch-dir", required=True)
    ap.add_argument("--kind", choices=["toy", "task", "devpilot", "test"], required=True)
    ap.add_argument("--arms", required=True)
    ap.add_argument("--task")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--model-json", required=True)
    ap.add_argument("--fw", required=True)
    a = ap.parse_args(argv)
    token = sys.stdin.readline().strip()
    sys.stdin.close()
    if not token:
        print("driver: no token on stdin", file=sys.stderr)
        return 16

    def _term(signum, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, _term)
    return Driver(a, token).go()


if __name__ == "__main__":
    sys.exit(main())
