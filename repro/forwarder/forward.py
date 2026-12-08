"""The reproduction kit's forwarder: between the runner container and one model at one provider.

    printf '%s\\n%s\\n' "$KEY" "$TOKEN" | python forward.py --provider openai --upstream https://api.example/v1 \\
        --model some-model --max-tokens-cap 32768 --price-in 0.1 --price-out 0.5 --cap-usd 4 --log /fw/forward.log

It is an adapted copy of env/course/forward_hosted.py (the forwarder of our hosted runs), with these differences:
- any upstream, not only the course API: `--provider openai` forwards POST /v1/chat/completions to
  <upstream>/chat/completions (the upstream ends in /v1, as an OpenAI-compatible base URL does); `--provider
  anthropic` forwards POST /v1/messages to <upstream>/v1/messages (the native Anthropic API, upstream
  https://api.anthropic.com);
- the key and the client token are read from stdin (two lines), never from a file, an argument or the environment,
  and stdin is closed after; the key goes in the upstream's own header (Authorization: Bearer, or x-api-key) and to
  the upstream only (no redirect is followed);
- it listens on all interfaces of its container (it sits on the kit's internal Docker network, which has no route
  out; the runner reaches it by name), and a client must present the token (Bearer or x-api-key);
- a dollar cap: every reply's usage is priced at --price-in / --price-out (USD per million tokens, every prompt
  token as uncached input, as our batches did) and once the spend reaches --cap-usd every request is refused with
  HTTP 402, which the harness treats as a model failure that ends the run (outside the arm), and the driver stops;
  the spend already in --log (a resumed batch) counts;
- /mddr/info is constant for the forwarder's life (it is part of config_hash, read once per run): the reply's model
  id is reported in /mddr/stats instead.

Kept as in forward_hosted.py: only the one model; no streaming; n 1; max_tokens set and within the cap; the refused
request fields (--refuse-fields); a 200 reply with no usable answer passed back as 502; no upstream header passed
back; the log holds status, seconds, usage and request ids, never prompts, replies, headers, the key or the token.
Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import signal
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

UA = "mddr-repro-forwarder/1"
BODY_LIMIT = 8 << 20
ANTHROPIC_VERSION = "2023-06-01"
PATHS = {"openai": "/v1/chat/completions", "anthropic": "/v1/messages"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):      # the key goes to the upstream only
        return None


OPENER = urllib.request.build_opener(_NoRedirect)


def upstream_url(provider: str, base: str) -> str:
    base = base.rstrip("/")
    if provider == "openai":
        return base + "/chat/completions"
    return (base[: -len("/v1")] if base.endswith("/v1") else base) + "/v1/messages"


def call_upstream(provider: str, url: str, key: str, body: bytes, timeout: float,
                  version: str | None = None) -> tuple[int, bytes, dict]:
    headers = {"User-Agent": UA, "Accept": "application/json", "Content-Type": "application/json"}
    if provider == "openai":
        headers["Authorization"] = "Bearer " + key
    else:
        headers["x-api-key"] = key
        headers["anthropic-version"] = version or ANTHROPIC_VERSION
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with OPENER.open(req, timeout=timeout) as r:
            return r.status, r.read(BODY_LIMIT), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(BODY_LIMIT), dict(e.headers or {})
    except TimeoutError:
        return 504, json.dumps({"error": {"message": "the upstream did not answer in time", "type": "timeout"}}).encode(), {}
    except (urllib.error.URLError, OSError) as e:
        reason = type(getattr(e, "reason", e)).__name__
        return 502, json.dumps({"error": {"message": f"the upstream could not be reached ({reason})",
                                          "type": "connection_error"}}).encode(), {}


def usage_of(provider: str, obj) -> dict:
    """{prompt_tokens, completion_tokens, cache_read_tokens} from a reply (zeros when absent)."""
    u = obj.get("usage") if isinstance(obj, dict) and isinstance(obj.get("usage"), dict) else {}

    def n(*names):
        return sum(u[k] for k in names if isinstance(u.get(k), int) and not isinstance(u.get(k), bool))
    if provider == "openai":
        return {"prompt_tokens": n("prompt_tokens"), "completion_tokens": n("completion_tokens"),
                "cache_read_tokens": n("cache_read_tokens")}
    return {"prompt_tokens": n("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"),
            "completion_tokens": n("output_tokens"), "cache_read_tokens": n("cache_read_input_tokens")}


def no_usable_reply(provider: str, body: bytes) -> str | None:
    """Why an HTTP 200 reply has no usable answer, or None when it has one."""
    try:
        obj = json.loads(body)
    except ValueError:
        return "the reply is not JSON"
    if provider == "anthropic":
        if not isinstance(obj, dict) or not isinstance(obj.get("content"), list):
            return "the reply is not a message"
        stop = obj.get("stop_reason")
        if stop == "refusal":
            return "stop_reason refusal"
        text = "".join(b.get("text", "") for b in obj["content"] if isinstance(b, dict) and b.get("type") == "text")
        tools = [b for b in obj["content"] if isinstance(b, dict) and b.get("type") == "tool_use"]
        if not text.strip() and not tools:
            return f"no text and no tool call (stop_reason {stop})"
        return None
    try:
        choice = obj["choices"][0]
        msg = choice.get("message") or {}
    except (KeyError, IndexError, TypeError, AttributeError):
        return "the reply is not a chat completion"
    finish = choice.get("finish_reason")
    if finish in ("content_filter", "refusal"):
        return f"finish_reason {finish}"
    content = msg.get("content")
    text = content if isinstance(content, str) else json.dumps(content) if content else ""
    if not text.strip() and not msg.get("tool_calls"):
        return f"no text and no tool call (finish_reason {finish})"
    return None


def priced(usage: dict, price_in: float, price_out: float) -> float:
    return (usage.get("prompt_tokens", 0) * price_in + usage.get("completion_tokens", 0) * price_out) / 1e6


def spend_in_log(path: Path, price_in: float, price_out: float) -> tuple[float, int]:
    """Dollars and requests already recorded in the log (a resumed batch), at these prices."""
    usd, n = 0.0, 0
    try:
        for line in path.read_text().splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d.get("usage"), dict):
                usd += priced(d["usage"], price_in, price_out)
                n += 1
    except OSError:
        pass
    return usd, n


def read_secrets(stream) -> tuple[str, str]:
    key = stream.readline().strip()
    token = stream.readline().strip()
    return key, token


def main(argv=None, stdin=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--provider", choices=sorted(PATHS), required=True)
    ap.add_argument("--upstream", required=True, help="OpenAI-compatible base URL ending in /v1, or https://api.anthropic.com")
    ap.add_argument("--model", required=True)
    ap.add_argument("--max-tokens-cap", type=int, required=True)
    ap.add_argument("--refuse-fields", default="", metavar="NAME,NAME")
    ap.add_argument("--price-in", type=float, required=True, help="USD per million prompt tokens")
    ap.add_argument("--price-out", type=float, required=True, help="USD per million completion tokens")
    ap.add_argument("--cap-usd", type=float, required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=30050)
    ap.add_argument("--timeout", type=float, default=900)
    ap.add_argument("--allow-http", action="store_true", help="allow a plain-http upstream (a self-hosted server)")
    a = ap.parse_args(argv)
    if not re.match(r"^https://", a.upstream) and not (a.allow_http and re.match(r"^http://", a.upstream)):
        print("forward.py: the upstream must be https:// (or http:// with --allow-http)", file=sys.stderr)
        return 2
    key, token = read_secrets(stdin or sys.stdin)
    try:
        (stdin or sys.stdin).close()
    except OSError:
        pass
    if not key or not token:
        print("forward.py: two lines expected on stdin (the key, then the client token)", file=sys.stderr)
        return 2
    refused = sorted(f for f in a.refuse_fields.split(",") if f)
    url = upstream_url(a.provider, a.upstream)
    path = PATHS[a.provider]
    log_path = Path(a.log)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    spent0, requests0 = spend_in_log(log_path, a.price_in, a.price_out)

    source_sha = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    info = {"kind": "mddr reproduction-kit forwarder", "forwarder_sha256": source_sha, "provider": a.provider,
            "upstream": a.upstream.rstrip("/"), "model": a.model, "max_tokens_cap": a.max_tokens_cap,
            "paths": ["POST " + path], "refused_fields": refused,
            "price_usd_per_mtok": {"input": a.price_in, "output": a.price_out}, "cap_usd": a.cap_usd}
    lock = threading.Lock()
    stats = {"started": time.time(), "requests": 0, "refused": 0, "no_usable_reply": 0, "by_status": {},
             "prompt_tokens": 0, "completion_tokens": 0, "cache_read_tokens": 0, "reply_models": [],
             "usd": round(spent0, 6), "usd_before_start": round(spent0, 6), "requests_before_start": requests0,
             "cap_usd": a.cap_usd, "cap_reached": spent0 >= a.cap_usd}

    def record(**data):
        with lock, open(log_path, "a") as f:
            f.write(json.dumps({"time": round(time.time(), 3), **data}) + "\n")

    def authorized(headers) -> bool:
        bearer = headers.get("Authorization", "")
        given = bearer[len("Bearer "):] if bearer.startswith("Bearer ") else headers.get("x-api-key", "")
        return hmac.compare_digest(given.encode(), token.encode())

    class Handler(BaseHTTPRequestHandler):
        server_version = "mddr-forwarder"
        sys_version = ""

        def log_message(self, *args):
            pass

        def _send(self, code: int, body: bytes):
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _refuse(self, code: int, why: str):
            with lock:
                stats["refused"] += 1
            record(refused=code, why=why, path=self.path[:100])
            self._send(code, json.dumps({"error": {"message": f"forwarder: {why}", "type": "forwarder_refused",
                                                   "code": code}}).encode())

        def do_GET(self):
            if self.path == "/health":
                self._send(200, b'{"status":"ok"}')
            elif self.path == "/mddr/info":
                self._send(200, json.dumps(info, sort_keys=True).encode())
            elif self.path == "/mddr/stats":
                with lock:
                    self._send(200, json.dumps(stats).encode())
            else:
                self._refuse(404, f"only POST {path} is forwarded")

        def do_POST(self):
            if self.path != path:
                return self._refuse(404, f"only POST {path} is forwarded")
            if not authorized(self.headers):
                return self._refuse(401, "missing or wrong client token")
            with lock:
                over = stats["usd"] >= a.cap_usd
                if over:
                    stats["cap_reached"] = True
            if over:
                return self._refuse(402, f"the dollar cap of ${a.cap_usd:g} is reached (spent ${stats['usd']:.4f})")
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n <= 0 or n > BODY_LIMIT:
                return self._refuse(400, "a JSON body of at most 8 MB is required")
            raw = self.rfile.read(n)
            try:
                req = json.loads(raw)
            except ValueError:
                return self._refuse(400, "the body is not JSON")
            if not isinstance(req, dict) or req.get("model") != a.model:
                return self._refuse(403, f"only model {a.model!r} is forwarded")
            if req.get("stream"):
                return self._refuse(400, "streaming is not forwarded")
            if req.get("n") not in (None, 1):
                return self._refuse(400, "n must be 1")
            cap = req.get("max_tokens", req.get("max_completion_tokens"))
            if not isinstance(cap, int) or isinstance(cap, bool) or not 0 < cap <= a.max_tokens_cap:
                return self._refuse(400, f"max_tokens must be set, at most {a.max_tokens_cap}")
            present = [f for f in refused if f in req]
            if present:
                return self._refuse(400, f"{', '.join(present)} not accepted for this model")
            t0 = time.time()
            status, body, headers = call_upstream(a.provider, url, key, raw, a.timeout,
                                                  self.headers.get("anthropic-version"))
            try:
                obj = json.loads(body)
            except ValueError:
                obj = None
            usage = usage_of(a.provider, obj) if status == 200 else {}
            reply_model = obj.get("model") if isinstance(obj, dict) else None
            usd = priced(usage, a.price_in, a.price_out)
            with lock:
                stats["requests"] += 1
                stats["by_status"][str(status)] = stats["by_status"].get(str(status), 0) + 1
                for k, v in usage.items():
                    stats[k] += v
                stats["usd"] = round(stats["usd"] + usd, 6)
                if reply_model and reply_model not in stats["reply_models"]:
                    stats["reply_models"].append(str(reply_model)[:100])
            why = no_usable_reply(a.provider, body) if status == 200 else None
            if why is not None:
                with lock:
                    stats["no_usable_reply"] += 1
                body = json.dumps({"error": {"message": f"forwarder: no usable reply from the model ({why})",
                                             "type": "no_usable_reply", "code": 502}}).encode()
                status = 502
            record(status=status, seconds=round(time.time() - t0, 3), reply_model=reply_model, no_usable_reply=why,
                   usage=usage or None, usd=round(usd, 6),
                   request_id=headers.get("x-request-id") or headers.get("X-Request-Id") or headers.get("request-id"),
                   retry_after=headers.get("Retry-After") or headers.get("retry-after"))
            self._send(status, body)

    def _stop(signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGHUP, _stop)
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    srv.daemon_threads = True
    record(started=True, port=srv.server_address[1], provider=a.provider, model=a.model, upstream=info["upstream"],
           forwarder_sha256=source_sha, usd_before_start=round(spent0, 6), cap_usd=a.cap_usd)
    print(f"forward.py: listening on {a.host}:{srv.server_address[1]} for model {a.model} ({a.provider})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
