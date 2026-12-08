"""A stand-in for the model server, for the harness self-checks only. It is not a model.

    python -m harness.testing.fake_openai --port P --script FILE --log FILE

Serves on 127.0.0.1:
  GET  /health               200
  GET  /v1/models            one model, cs2680-model
  POST /v1/chat/completions  when a message mentions "input_script" (LammpsAgent's author and crash-fix prompts),
                             the reply is {"input_script": <contents of FILE>}; otherwise "ready". Every reply
                             carries usage {prompt 11, completion 7, total 18, reasoning_tokens 5}, with the
                             reasoning count at the top level of `usage`, where SGLang puts it.
                             A request that asks for JSON (response_format) and does not mention input_script
                             gets {"answer": "ready"}.
  --replies FILE             optional scripted replies, a JSON list consumed in order: each item
                             {"match": "input_script"|"other"|"any", "content": "...", "finish_reason": "stop"|"length",
                             "completion_tokens": n} answers the next request it matches; then the defaults apply.
                             An item {"status": 500} answers with that HTTP error instead; {"hang": s} waits s
                             seconds first (to make the client time out), then answers as usual; {"location": URL}
                             answers with a redirect there (status 307 unless "status" says otherwise).
  --list-model ID            also list this model in GET /v1/models, with a stand-in price (for the course
                             forwarder's checks; repeatable)
Each request is appended to the log file as one JSON line (method, path, the sha256 of its Authorization header;
for a completion also the model, the seed, the response_format type, max_tokens and the last message's text).
Standard library only.
"""
import argparse
import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USAGE = {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18, "reasoning_tokens": 5}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--script", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--replies")
    ap.add_argument("--list-model", action="append", default=[])
    a = ap.parse_args()
    scripted = json.load(open(a.replies)) if a.replies else []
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

        def _log(self, **extra):
            with lock, open(a.log, "a") as f:
                auth = self.headers.get("Authorization")
                f.write(json.dumps({"method": self.command, "path": self.path, "time": time.time(),
                                    "auth_sha256": hashlib.sha256(auth.encode()).hexdigest() if auth else None,
                                    **extra}) + "\n")

        def do_GET(self):
            self._log()
            if self.path == "/health":
                self._send(200, {"status": "ok"})
            elif self.path.endswith("/models"):
                extra = [{"id": m, "object": "model", "owned_by": "stand-in", "context_length": 131072,
                          "pricing": {"prompt": "1", "completion": "2"}} for m in a.list_model]
                self._send(200, {"object": "list", "data": [{"id": "cs2680-model", "object": "model"}, *extra]})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(n) or b"{}")
            msgs = req.get("messages", [])
            text = json.dumps(msgs)
            last = msgs[-1].get("content") if msgs else ""
            rf = (req.get("response_format") or {}).get("type")
            self._log(model=req.get("model"), reasoning_effort=req.get("reasoning_effort"), seed=req.get("seed"), response_format=rf, max_tokens=req.get("max_completion_tokens") or req.get("max_tokens"),
                      last_message=last if isinstance(last, str) else json.dumps(last))
            kind = "input_script" if "input_script" in text else "other"
            finish, usage = "stop", dict(USAGE)
            with lock:
                item = next((x for x in scripted if x.get("match", "any") in ("any", kind)), None)
                if item is not None:
                    scripted.remove(item)
            if item is not None and item.get("location"):          # a redirect (the forwarder must not follow it)
                self.send_response(int(item.get("status") or 307))
                self.send_header("Location", item["location"])
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if item is not None and item.get("status"):
                self._send(int(item["status"]), {"error": {"message": "scripted failure", "type": "server_error"}})
                return
            if item is not None and item.get("hang"):
                time.sleep(float(item["hang"]))
                item = None if "content" not in item else item
            if item is not None:
                content, finish = item.get("content", ""), item.get("finish_reason", "stop")
                if "completion_tokens" in item:
                    usage.update(completion_tokens=item["completion_tokens"],
                                 total_tokens=usage["prompt_tokens"] + item["completion_tokens"])
            elif kind == "input_script":
                with open(a.script) as f:
                    content = json.dumps({"input_script": f.read()})
            elif rf:
                content = json.dumps({"answer": "ready"})
            else:
                content = "ready"
            self._send(200, {
                "id": "fake-1", "object": "chat.completion", "created": int(time.time()), "model": req.get("model"),
                "choices": [{"index": 0, "finish_reason": finish, "message": {"role": "assistant", "content": content}}],
                "usage": usage,
            })

    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
