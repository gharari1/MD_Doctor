"""Host-only tests of repro/forwarder/forward.py and repro/container/check_access.py against a stand-in upstream on
loopback. No network beyond 127.0.0.1, no Docker, no model.

    python3 repro/tests/test_forwarder.py

Checks: the client token is required; only the one model and path pass; max_tokens must be set and within the cap;
refused fields get 400; streaming and n > 1 are refused; the key reaches the upstream in the provider's own header
(Bearer for OpenAI-compatible, x-api-key for Anthropic) and nowhere else (not in replies, /mddr/*, the log or the
forwarder's output); usage is priced and the dollar cap gives 402 once reached; a resumed forwarder counts the spend
already in its log; a 200 reply with no usable answer becomes 502; /mddr/info stays the same after requests; the
access check sends one request, prints no key and maps 401 to exit 3.
"""
from __future__ import annotations

import io
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPRO = Path(__file__).resolve().parent.parent
KEY = "dummy-repro-test-value-0123456789abcd"
TOKEN = "tok-0123456789abcdef0123456789abcdef"
FAILS: list[str] = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


class Upstream:
    """A stand-in provider: records each request's headers and body; replies by the configured mode."""

    def __init__(self):
        self.seen: list[dict] = []
        self.mode = "ok"
        up = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                up.seen.append({"path": self.path, "headers": dict(self.headers), "body": json.loads(body)})
                if self.path.endswith("/messages"):
                    reply = {"id": "m1", "type": "message", "model": "claude-test", "stop_reason": "end_turn",
                             "content": [{"type": "text", "text": "ok"}],
                             "usage": {"input_tokens": 1000, "output_tokens": 200}}
                    if up.mode == "empty":
                        reply["content"] = []
                else:
                    reply = {"id": "c1", "model": "m-test", "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": "" if up.mode == "empty" else "ok"}}],
                             "usage": {"prompt_tokens": 1000, "completion_tokens": 200}}
                status = 401 if up.mode == "401" else 200
                if status == 401:
                    reply = {"error": {"message": f"bad key {self.headers.get('Authorization', '')}"}}
                data = json.dumps(reply).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


def start_forwarder(provider: str, upstream: str, log: Path, cap: float, extra=()):
    cmd = [sys.executable, str(REPRO / "forwarder" / "forward.py"), "--provider", provider, "--upstream", upstream,
           "--allow-http", "--model", "m-test", "--max-tokens-cap", "1000", "--price-in", "1", "--price-out", "5",
           "--cap-usd", str(cap), "--log", str(log), "--host", "127.0.0.1", "--port", "0", *extra]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    p.stdin.write(f"{KEY}\n{TOKEN}\n")
    p.stdin.close()
    line = p.stdout.readline()
    m = re.search(r"listening on 127\.0\.0\.1:(\d+)", line)
    if not m:
        raise SystemExit(f"forwarder did not start: {line}{p.stdout.read()}")
    return p, f"http://127.0.0.1:{m.group(1)}"


def call(url, path, body=None, headers=None, method=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url + path, data=data, headers={"Content-Type": "application/json", **(headers or {})},
                                 method=method or ("POST" if data is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def main() -> int:
    up = Upstream()
    tmp = Path(tempfile.mkdtemp(prefix="fwtest_"))
    # ---- OpenAI-compatible ----
    log = tmp / "openai.log"
    p, fw = start_forwarder("openai", f"http://127.0.0.1:{up.port}/v1", log, cap=0.0035,
                            extra=("--refuse-fields", "temperature,seed"))
    auth = {"Authorization": f"Bearer {TOKEN}"}
    good = {"model": "m-test", "max_tokens": 100, "messages": [{"role": "user", "content": "hi"}]}
    info0 = call(fw, "/mddr/info")[1]
    check(call(fw, "/health")[0] == 200, "openai: /health answers")
    check(call(fw, "/v1/chat/completions", good)[0] == 401, "openai: no token -> 401")
    check(call(fw, "/v1/chat/completions", good, {"Authorization": "Bearer wrong"})[0] == 401, "openai: wrong token -> 401")
    check(call(fw, "/v1/chat/completions", {**good, "model": "other"}, auth)[0] == 403, "openai: other model -> 403")
    check(call(fw, "/v1/chat/completions", {k: v for k, v in good.items() if k != "max_tokens"}, auth)[0] == 400,
          "openai: no max_tokens -> 400")
    check(call(fw, "/v1/chat/completions", {**good, "max_tokens": 5000}, auth)[0] == 400, "openai: max_tokens over cap -> 400")
    check(call(fw, "/v1/chat/completions", {**good, "temperature": 0.2}, auth)[0] == 400, "openai: refused field -> 400")
    check(call(fw, "/v1/chat/completions", {**good, "stream": True}, auth)[0] == 400, "openai: streaming -> 400")
    check(call(fw, "/v1/chat/completions", {**good, "n": 2}, auth)[0] == 400, "openai: n 2 -> 400")
    check(call(fw, "/v1/messages", good, auth)[0] == 404, "openai: another path -> 404")
    check(len(up.seen) == 0, "openai: nothing refused reached the upstream")
    st, body = call(fw, "/v1/chat/completions", good, auth)
    check(st == 200 and json.loads(body)["choices"][0]["message"]["content"] == "ok", "openai: a good request passes")
    check(up.seen[-1]["headers"].get("Authorization") == f"Bearer {KEY}", "openai: the key reaches the upstream as Bearer")
    check(up.seen[-1]["path"] == "/v1/chat/completions", "openai: upstream path is <base>/chat/completions")
    check(KEY not in body, "openai: the key is not in the reply")
    stats = json.loads(call(fw, "/mddr/stats")[1])
    check(abs(stats["usd"] - 0.002) < 1e-9, f"openai: spend priced (1000 x $1 + 200 x $5 per Mtok = $0.002; got {stats['usd']})")
    up.mode = "empty"
    check(call(fw, "/v1/chat/completions", good, auth)[0] == 502, "openai: a reply with no answer -> 502")
    up.mode = "ok"
    check(call(fw, "/v1/chat/completions", good, auth)[0] == 402, "openai: the cap ($0.0035) is reached after $0.004 -> 402")
    check(call(fw, "/mddr/info")[1] == info0, "openai: /mddr/info unchanged after requests")
    for path in ("/mddr/info", "/mddr/stats"):
        check(KEY not in call(fw, path)[1] and TOKEN not in call(fw, path)[1], f"openai: no key or token in {path}")
    p.terminate()
    out = p.communicate(timeout=10)[0]
    text = log.read_text()
    check(KEY not in text and TOKEN not in text, "openai: no key or token in the log")
    check(KEY not in out and TOKEN not in out, "openai: no key or token in the forwarder's output")
    # resumed: the spend in the log counts toward the cap
    p, fw = start_forwarder("openai", f"http://127.0.0.1:{up.port}/v1", log, cap=0.0035)
    stats = json.loads(call(fw, "/mddr/stats")[1])
    check(stats["usd_before_start"] >= 0.0035 and stats["cap_reached"], "openai: a resumed forwarder counts the logged spend")
    check(call(fw, "/v1/chat/completions", good, auth)[0] == 402, "openai: ... and refuses at once")
    p.terminate(); p.communicate(timeout=10)

    # ---- Anthropic ----
    log = tmp / "anthropic.log"
    p, fw = start_forwarder("anthropic", f"http://127.0.0.1:{up.port}", log, cap=10)
    st, body = call(fw, "/v1/messages", good, {"x-api-key": TOKEN, "anthropic-version": "2023-06-01"})
    check(st == 200 and json.loads(body)["content"][0]["text"] == "ok", "anthropic: a good request passes (token as x-api-key)")
    h = {k.lower(): v for k, v in up.seen[-1]["headers"].items()}       # header names are case-insensitive
    check(h.get("x-api-key") == KEY and "authorization" not in h, "anthropic: the key reaches the upstream as x-api-key only")
    check(up.seen[-1]["path"] == "/v1/messages", "anthropic: upstream path is /v1/messages")
    check(call(fw, "/v1/chat/completions", good, {"x-api-key": TOKEN})[0] == 404, "anthropic: the OpenAI path -> 404")
    up.mode = "empty"
    check(call(fw, "/v1/messages", good, {"x-api-key": TOKEN})[0] == 502, "anthropic: a message with no content -> 502")
    up.mode = "ok"
    p.terminate(); out = p.communicate(timeout=10)[0]
    check(KEY not in log.read_text() + out, "anthropic: no key in the log or output")

    # ---- the access check ----
    n0 = len(up.seen)
    sys.path.insert(0, str(REPRO / "container"))
    import check_access  # noqa: E402
    buf = io.StringIO()
    stdout, sys.stdout = sys.stdout, buf
    try:
        rc = check_access.main(["--provider", "openai", "--base-url", f"http://127.0.0.1:{up.port}/v1", "--model", "m-test"],
                               stdin=io.StringIO(KEY + "\n"))
        up.mode = "401"
        rc401 = check_access.main(["--provider", "openai", "--base-url", f"http://127.0.0.1:{up.port}/v1", "--model", "m-test"],
                                  stdin=io.StringIO(KEY + "\n"))
        up.mode = "ok"
    finally:
        sys.stdout = stdout
    printed = buf.getvalue()
    check(rc == 0 and printed.startswith("ok: model m-test answered"), "access: ok on a good key")
    check(len(up.seen) - n0 == 2 and up.seen[n0]["body"]["max_tokens"] == 16, "access: one small request per check")
    check(rc401 == 3, "access: HTTP 401 -> exit 3")
    check(KEY not in printed and "REDACTED" in printed, "access: the key echoed by an error message is redacted")
    print(f"\n{'ALL PASS' if not FAILS else f'{len(FAILS)} FAILED'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
