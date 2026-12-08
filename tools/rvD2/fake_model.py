"""A stand-in for the model, for arm RVD2's checks only (tools/rvD2/checks.py). It is not a model and says nothing
about how the arm does with one.

    python tools/rvD2/fake_model.py --port P --script <given in.lammps> --log FILE [--author nve|crash] [--phase liquid]

Serves on 127.0.0.1 (GET /health, GET /v1/models, POST /v1/chat/completions), as tools/rv14/fake_model.py does:
  * LammpsAgent's authoring and crash-fix prompts (they ask for JSON with `input_script`): the given script,
    rewritten: a first line MARKER and `thermo 500` for `thermo 1000`. With `--author nve` the rewrite also puts
    `fix 1 all nve` in place of the nvt line, a fault the script alone shows (the statement asks for NVT). With
    `--author crash` the first such reply ends with a line LAMMPS rejects, after the production run, so the first
    LAMMPS run stops with an error at its end; every later reply (the crash fix) is the plain rewrite;
  * D1's prompt that reads the statement: the reply of tests/fake_model.py (the conditions, with T* from the statement);
    with `--phase liquid` the conditions also say the sample is a liquid, as the toy's statement does, so that D1's
    phase check asks for its diagnostic LAMMPS run;
  * D1's prompt that asks for a correction: when the script in the prompt has the nve line, an edit that puts the
    nvt line back at the stated temperature; otherwise the reply of tests/fake_model.py (the nvt thermostat set to
    the stated temperature);
  * anything else: "ready".
Every reply carries the usage of tests/fake_model.py. Each request is logged (its kind and the model) as a JSON line.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MARKER = "# Written by the agent's authoring step (stand-in model of tools/rvD2/checks.py)."
D1_MARKERS = ("## What to report", "## Findings of the checks", "## Earlier review rounds")
NVT_LINE_RE = re.compile(r"^fix\s+(\S+)\s+(\S+)\s+nvt\s+temp\s+\S+\s+\S+\s+(\S+)[ \t]*$", re.M)
NVE_LINE = "fix             1 all nve"
NVE_RE = re.compile(r"^fix\s+\S+\s+\S+\s+nve[ \t]*$", re.M)
BAD_LINE = "fix             mddr_bad all no_such_fix_style"        # LAMMPS: unrecognized fix style


def _tests_fake():
    spec = importlib.util.spec_from_file_location("rvD2_tests_fake_model", ROOT / "tests" / "fake_model.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def rewritten(given: str, author: str) -> str:
    text = MARKER + "\n" + given.replace("thermo          1000", "thermo          500")
    if author == "nve":
        text, n = NVT_LINE_RE.subn(NVE_LINE, text, count=1)
        if n != 1:
            raise SystemExit("fake_model: the given script has no nvt line to replace")
    return text


def hook_answer(fake, text: str, phase: str | None = None) -> str:
    if "## What to report" in text and phase:
        return json.dumps({**json.loads(fake.answer(text)), "phase": phase})
    script = fake.SCRIPT_RE.search(text)
    target = re.search(r"T\*\s*=\s*([0-9.]+)", text)
    if "## Findings of the checks" in text and script and target:
        line = NVE_RE.search(script.group(1))
        if line:
            t = target.group(1).rstrip(".")
            return (f"DIAGNOSIS: The statement asks for the canonical ensemble; a thermostat at {t} is put in.\n\n"
                    f"=== EDIT: in.lammps ===\n--- REPLACE ---\n{line.group(0)}\n--- WITH ---\n"
                    f"fix             1 all nvt temp {t} {t} 0.5\n--- END ---\n=== END EDIT ===\n")
    return fake.answer(text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--script", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--author", choices=("rewrite", "nve", "crash"), default="rewrite")
    ap.add_argument("--phase", choices=("liquid",))
    a = ap.parse_args()
    fake = _tests_fake()
    script = rewritten(Path(a.script).read_text(), a.author)
    lock = threading.Lock()
    authored = {"n": 0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                self._send(200, {"status": "ok"})
            elif self.path.endswith("/models"):
                self._send(200, {"object": "list", "data": [{"id": "cs2680-model", "object": "model"}]})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(n) or b"{}")
            msgs = req.get("messages", [])
            text = "\n".join(str(m.get("content", "")) for m in msgs if m.get("role") != "assistant")
            if any(k in text for k in D1_MARKERS):
                kind, content = "hook", hook_answer(fake, text, a.phase)
            elif "input_script" in json.dumps(msgs):
                with lock:
                    authored["n"] += 1
                    first = authored["n"] == 1
                bad = a.author == "crash" and first
                kind, content = "agent_input_script", json.dumps({"input_script": script + (BAD_LINE + "\n" if bad else "")})
            else:
                kind, content = "other", "ready"
            with lock, open(a.log, "a") as f:
                f.write(json.dumps({"time": time.time(), "kind": kind, "model": req.get("model")}) + "\n")
            self._send(200, {
                "id": "fake-1", "object": "chat.completion", "created": int(time.time()), "model": req.get("model"),
                "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
                "usage": dict(fake.USAGE),
            })

    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
