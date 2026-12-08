"""A stand-in for the model, for arm RV14's checks only. It is not a model and says nothing about how the arm does
with one.

    python tools/rv14/fake_model.py --port P --script <given in.lammps> --log FILE

Serves on 127.0.0.1 (GET /health, GET /v1/models, POST /v1/chat/completions):
  * D1's prompts (reading the statement, asking for a correction): the replies of tests/fake_model.py (loaded from
    that file, unchanged): the conditions with T* from the statement, and an edit that sets the nvt thermostat in
    the prompt's script to that temperature;
  * LammpsAgent's authoring and crash-fix prompts (they ask for JSON with `input_script`):
    {"input_script": the given script, rewritten}: a first line MARKER and `thermo 500` for `thermo 1000`, so the
    agent's script differs from the given one and the hook's correction can be seen to apply to it;
  * anything else: "ready".
Every reply carries the usage of tests/fake_model.py. Each request is logged (its kind and the model) as a JSON line.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MARKER = "# Written by the agent's authoring step (stand-in model of tools/rv14/checks.py)."
D1_MARKERS = ("## What to report", "## Findings of the checks", "## Earlier review rounds")


def _tests_fake():
    spec = importlib.util.spec_from_file_location("rv14_tests_fake_model", ROOT / "tests" / "fake_model.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def rewritten(given: str) -> str:
    return MARKER + "\n" + given.replace("thermo          1000", "thermo          500")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--script", required=True)
    ap.add_argument("--log", required=True)
    a = ap.parse_args()
    fake = _tests_fake()
    script = rewritten(Path(a.script).read_text())
    lock = threading.Lock()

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
                kind, content = "hook", fake.answer(text)
            elif "input_script" in json.dumps(msgs):
                kind, content = "agent_input_script", json.dumps({"input_script": script})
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
