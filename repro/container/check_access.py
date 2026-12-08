"""Check API access with one small request. The key is read from stdin (one line) and never printed.

    printf '%s\\n' "$KEY" | python check_access.py --provider openai --base-url https://api.example/v1 --model m

Sends exactly one request: a chat completion (OpenAI-compatible) or a message (Anthropic) asking for the word "ok",
with max_tokens 16. Prints one line:
    ok: model <id> answered (reply model <id>, <n> prompt + <m> completion tokens)
or the HTTP status and the provider's error message (any copy of the key in it replaced by REDACTED).
Exit: 0 ok, 3 the key was refused (401/403), 4 another HTTP error, 5 the endpoint could not be reached.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "forwarder"))
from forward import ANTHROPIC_VERSION, upstream_url, usage_of  # noqa: E402


def redact(text: str, key: str) -> str:
    if key:
        text = text.replace(key, "REDACTED")
    return re.sub(r"\s+", " ", text)[:300]


def main(argv=None, stdin=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--provider", choices=["openai", "anthropic"], required=True)
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--timeout", type=float, default=60)
    a = ap.parse_args(argv)
    key = (stdin or sys.stdin).readline().strip()
    if not key:
        print("access: no key on stdin")
        return 3
    url = upstream_url(a.provider, a.base_url)
    body = {"model": a.model, "max_tokens": 16, "messages": [{"role": "user", "content": "Reply with the word ok."}]}
    headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "mddr-repro-access/1"}
    if a.provider == "openai":
        headers["Authorization"] = "Bearer " + key
    else:
        headers["x-api-key"] = key
        headers["anthropic-version"] = ANTHROPIC_VERSION
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=a.timeout) as r:
            status, raw = r.status, r.read(1 << 20)
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read(1 << 20)
    except (urllib.error.URLError, OSError) as e:
        print(f"access: {url} could not be reached ({redact(str(getattr(e, 'reason', e)), key)})")
        return 5
    try:
        obj = json.loads(raw)
    except ValueError:
        obj = None
    if status == 200 and isinstance(obj, dict):
        u = usage_of(a.provider, obj)
        print(f"ok: model {a.model} answered (reply model {obj.get('model')}, {u['prompt_tokens']} prompt + "
              f"{u['completion_tokens']} completion tokens)")
        return 0
    msg = ""
    if isinstance(obj, dict):
        err = obj.get("error")
        msg = err.get("message", "") if isinstance(err, dict) else str(err or obj.get("message") or "")
    print(f"access: HTTP {status} from {url}: {redact(msg or raw.decode('utf-8', 'replace'), key)}")
    return 3 if status in (401, 403) else 4


if __name__ == "__main__":
    sys.exit(main())
