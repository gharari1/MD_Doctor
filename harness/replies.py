"""Reply handling in the model adapter: the same for every arm, and nothing an agent does is changed.

The chat model the harness hands to an agent is a thin subclass of the provider's LangChain class (GuardedChatOpenAI,
GuardedChatAnthropic). It differs from the plain class only inside `_generate` / `_agenerate`, one model request:

  1. Every attempt is logged as its own `llm_call` event: tokens, seconds, finish reason, attempt number, whether it
     was a retry, and what the reply was (`outcome`: ok, empty, json_repaired, json_invalid, error).
  2. Empty reply: when the answer text is empty (for a reasoning model, typically: the request ended at the token cap
     while still thinking), the request is sent again, up to `replies.retries` more times. The seed changes on each
     retry (seed + 1000 x retry), because the same request with the same seed can give the same reply.
  3. JSON, only where a request asks for it:
       - automatically for the agent's own model (source "agent"), when the prompt carries upstream LammpsAgent's
         JSON instruction (JSON_MARKER below). In ursa-ai 0.18.0 that is exactly the three requests whose reply is
         parsed with json.loads: author, crash fix and potential choice. Their schema is read off the prompt
         (`"input_script": "<string>"`, or the choice schema); any other JSON-only prompt gets a plain JSON object.
       - for a hook, only when it asks: `ctx.llm.with_json(schema)` (see harness/hook.py). Hook requests are never
         changed otherwise.
     With `replies.json` = "schema" the request carries the server's constrained output (`response_format`
     json_schema, sent in the request body); with "repair" it does not. Either way the reply is checked the way
     upstream will parse it (LammpsAgent._safe_json_loads, and the schema's required keys); if that would fail, the
     reply text is repaired: the first JSON object is taken (text before and after it, and code fences, dropped),
     raw control characters inside strings are accepted, invalid backslash escapes are doubled; the object is
     written back as plain JSON. A reply that still cannot be read is retried like an empty one.
  4. When the attempts run out, the last reply is returned as it came, so upstream fails exactly as it would have;
     the event log says why.
  5. Transport failures (a timeout, a dropped connection, HTTP 408/409/429/5xx) are retried here too, up to the
     configuration's `max_retries`, with a pause of 1, 2, 4, 8 s. The HTTP client itself is built with
     max_retries 0, so no request is ever sent that the log does not show (R1 re-check, finding 10). Each attempt
     writes `llm_request_start` before it is sent, so a request cut off by the task timeout shows as a start with
     no `llm_call`.

  6. A model-side failure (2026-11-29, hosted models only: `model_failure_ends_run` in the configuration). When a
     request fails for good after the transport retries with a cause on the model's side (model_side below), a
     `model_failure` event is written, the failure is kept in MODEL_FAILURE, and every later request of the run
     raises ModelUnavailable without being sent. The worker then ends the run as worker_error with
     `model_failure` set, whatever the agent or hook did with the error: the run's outcome is outside the arm.
     Without that setting (the self-hosted Qwen) nothing here changes.

A configuration without a `replies` block gets none of 2 and 3 (the behaviour before 2026-11-27).
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

JSON_MARKER = "Return your answer **only** as valid JSON"
SEED_STEP = 1000
MODEL_FAILURE: dict | None = None        # the first model-side failure of this process (item 6 above)


class ModelUnavailable(RuntimeError):
    """A request not sent because an earlier one failed on the model's side (item 6 above)."""

INPUT_SCRIPT_SCHEMA = {"type": "object", "properties": {"input_script": {"type": "string"}},
                       "required": ["input_script"], "additionalProperties": False}
CHOOSE_SCHEMA = {"type": "object", "properties": {"Chosen index": {"type": "integer"}, "rationale": {"type": "string"},
                                                  "Potential name": {"type": "string"}},
                 "required": ["Chosen index", "rationale", "Potential name"], "additionalProperties": False}


# -- reading requests and replies ------------------------------------------------------------------------------------
def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(b if isinstance(b, str) else str(b.get("text") or "") for b in content
                       if isinstance(b, str) or (isinstance(b, dict) and b.get("type") in (None, "text")))
    return ""


def json_request(messages, auto: bool, explicit) -> dict | None:
    """What JSON this request asks for: {"schema": {...} or None, "how": "auto"|"explicit"} or None."""
    if explicit:
        return {"schema": explicit if isinstance(explicit, dict) else None, "how": "explicit"}
    if not auto or not messages:
        return None
    text = _text_of(getattr(messages[-1], "content", ""))
    if JSON_MARKER not in text:
        return None
    if '"input_script": "<string>"' in text:
        return {"schema": INPUT_SCRIPT_SCHEMA, "how": "auto"}
    if '"Chosen index": <int>' in text:
        return {"schema": CHOOSE_SCHEMA, "how": "auto"}
    return {"schema": None, "how": "auto"}


def _upstream_parse(text: str):
    """The parse LammpsAgent applies to the reply (ursa-ai 0.18.0, LammpsAgent._safe_json_loads)."""
    try:
        from ursa.agents.lammps_agent import LammpsAgent

        return LammpsAgent._safe_json_loads(text)
    except ImportError:                       # same code, for a process without ursa
        s = text.strip()
        if s.startswith("```"):
            s = s.strip("`")
            i = s.find("\n")
            if i != -1:
                s = s[i + 1:].strip()
        return json.loads(s)


def _fits(obj, schema: dict | None) -> bool:
    if not isinstance(obj, dict):
        return schema is None and obj is not None
    return all(k in obj for k in (schema or {}).get("required", []))


def reply_is_usable_json(text: str, schema: dict | None) -> bool:
    try:
        return _fits(_upstream_parse(text), schema)
    except (ValueError, TypeError):
        return False


def _fix_escapes(s: str) -> str:
    return re.sub(r'\\(?![\\/"bfnrtu])', r"\\\\", s)


def repair_json_text(text: str, schema: dict | None = None, max_starts: int = 50) -> str | None:
    """The first JSON object in `text` that has the schema's required keys, as plain JSON text; None if there is
    none. Accepts raw control characters inside strings, text around the object, code fences, and invalid
    backslash escapes."""
    candidates = [m.group(1) for m in re.finditer(r"```[a-zA-Z]*\s*\n(.*?)```", text, re.S)] + [text]
    decoder = json.JSONDecoder(strict=False)
    for cand in candidates:
        for variant in (cand, _fix_escapes(cand)):
            i, tries = variant.find("{"), 0
            while i != -1 and tries < max_starts:
                tries += 1
                try:
                    obj, _ = decoder.raw_decode(variant, i)
                except ValueError:
                    obj = None
                if isinstance(obj, dict) and _fits(obj, schema):
                    return json.dumps(obj, ensure_ascii=False)
                i = variant.find("{", i + 1)
    return None


def parse_json_reply(text: str, schema: dict | None = None) -> Any:
    """For hooks: the JSON object in a model reply, read tolerantly (see repair_json_text). Raises ValueError."""
    try:
        obj = json.loads(text.strip())
        if _fits(obj, schema):
            return obj
    except ValueError:
        pass
    fixed = repair_json_text(text, schema)
    if fixed is None:
        raise ValueError("no JSON object with the required keys in the reply")
    return json.loads(fixed)


def usage_of(result) -> tuple[dict, bool]:
    """Token counts of one ChatResult (SGLang puts reasoning tokens at the top level of `usage`)."""
    usage = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cache_read_tokens": 0,
             "cache_write_tokens": 0, "reasoning_tokens": 0}
    found = False
    for gen in result.generations:
        msg = getattr(gen, "message", None)
        meta = getattr(msg, "usage_metadata", None)
        if not meta:
            continue
        found = True
        usage["input_tokens"] += int(meta.get("input_tokens") or 0)
        usage["output_tokens"] += int(meta.get("output_tokens") or 0)
        usage["total_tokens"] += int(meta.get("total_tokens") or 0)
        d_in, d_out = meta.get("input_token_details") or {}, meta.get("output_token_details") or {}
        usage["cache_read_tokens"] += int(d_in.get("cache_read") or 0)
        usage["cache_write_tokens"] += int(d_in.get("cache_creation") or 0)
        reasoning = int(d_out.get("reasoning") or 0)
        if not reasoning:
            raw = (getattr(msg, "response_metadata", None) or {}).get("token_usage") or {}
            reasoning = int(raw.get("reasoning_tokens") or 0)
        usage["reasoning_tokens"] += reasoning
    raw_out = (result.llm_output or {}).get("token_usage") or {}
    if found and not usage["reasoning_tokens"]:     # inside _generate the response's usage is still in llm_output
        usage["reasoning_tokens"] = int(raw_out.get("reasoning_tokens") or 0)
    if not found:
        raw = raw_out
        usage.update(input_tokens=int(raw.get("prompt_tokens") or 0), output_tokens=int(raw.get("completion_tokens") or 0),
                     total_tokens=int(raw.get("total_tokens") or 0), reasoning_tokens=int(raw.get("reasoning_tokens") or 0))
        found = bool(raw)
    return usage, found


def _finish_reason(result) -> str | None:
    gen = result.generations[0] if result.generations else None
    if gen is None:
        return None
    info = getattr(gen, "generation_info", None) or {}
    meta = getattr(getattr(gen, "message", None), "response_metadata", None) or {}
    return info.get("finish_reason") or meta.get("finish_reason") or meta.get("stop_reason")


# -- the guarded model ----------------------------------------------------------------------------------------------
class _ReplyGuard:
    """Mixin for a LangChain chat model class. Fields are declared on the concrete subclasses (pydantic)."""

    def with_json(self, schema: dict | None = None):
        """This model, asking for a JSON object (constrained to `schema` where the server supports it) and
        repairing the reply text when needed. For hooks: `ctx.llm.with_json(schema).invoke(messages)`; read the
        reply with harness.replies.parse_json_reply(reply.content, schema)."""
        return self.bind(mddr_json=schema if schema else True)

    # per attempt: the request arguments
    def _attempt_kwargs(self, kwargs: dict, attempt: int, want: dict | None) -> tuple[dict, int | None]:
        kw = dict(kwargs)
        seed = kw.get("seed", getattr(self, "seed", None))
        if seed is not None and attempt > 1:
            seed = int(seed) + SEED_STEP * (attempt - 1)
            kw["seed"] = seed
        if want and self.mddr_policy.get("json") == "schema" and hasattr(self, "openai_api_base"):
            rf = ({"type": "json_schema", "json_schema": {"name": "reply", "strict": True, "schema": want["schema"]}}
                  if want["schema"] else {"type": "json_object"})
            kw["extra_body"] = {**(getattr(self, "extra_body", None) or {}), **(kw.get("extra_body") or {}),
                                "response_format": rf}
        return kw, seed

    def _judge(self, result, want: dict | None) -> str:
        gen = result.generations[0] if result.generations else None
        msg = getattr(gen, "message", None)
        text = _text_of(getattr(msg, "content", ""))
        if not text.strip() and not getattr(msg, "tool_calls", None):
            return "empty"
        if want is None or self.mddr_policy.get("json", "off") == "off":
            return "ok"
        if reply_is_usable_json(text, want["schema"]):
            return "ok"
        fixed = repair_json_text(text, want["schema"])
        if fixed is None:
            return "json_invalid"
        msg.content = fixed
        if hasattr(gen, "text"):
            try:
                gen.text = fixed
            except Exception:  # noqa: BLE001 - ChatGeneration derives text from the message
                pass
        return "json_repaired"

    def _log(self, **data) -> None:
        if self.mddr_events is not None:
            self.mddr_events.write("llm_call", source=self.mddr_source, **data)

    def _record(self, result, attempt, seed, want, t0, outcome):
        usage, found = usage_of(result)
        text = _text_of(getattr(getattr(result.generations[0], "message", None), "content", "")) if result.generations else ""
        self._log(ok=True, usage_reported=found, seconds=round(time.time() - t0, 3), attempt=attempt,
                  retry=attempt > 1, outcome=outcome, finish_reason=_finish_reason(result), seed=seed,
                  json_request=(want["how"] + (":schema" if want["schema"] else ":object")) if want else None,
                  reply_chars=len(text), **usage)

    # One logical request: attempts until a usable reply, within two budgets. Reply retries (empty or unreadable
    # replies, `replies.retries`) and transport retries (a timeout, a dropped connection, HTTP 408/409/429/5xx;
    # the configuration's `max_retries`, which the HTTP client no longer does itself: R1 re-check, finding 10).
    # Each attempt writes `llm_request_start` before it is sent and `llm_call` when it ends, so a request cut off by
    # the task timeout is visible as a start without an end.
    def _plan(self, messages, kwargs):
        want = json_request(messages, self.mddr_policy.get("auto_json", False), kwargs.pop("mddr_json", None))
        return want, {"reply": max(0, int(self.mddr_policy.get("retries", 0))),
                      "transport": max(0, int(self.mddr_policy.get("transport_retries", 0)))}

    def _start(self, attempt, seed):
        if self.mddr_events is not None:
            self.mddr_events.write("llm_request_start", source=self.mddr_source, attempt=attempt, seed=seed)

    def _after_error(self, exc, attempt, seed, t0, left) -> bool:
        """Log a failed attempt; True when it should be tried again (and the transport budget allows it)."""
        global MODEL_FAILURE
        again = transient(exc) and left["transport"] > 0
        self._log(ok=False, seconds=round(time.time() - t0, 3), attempt=attempt, retry=attempt > 1,
                  outcome="error", seed=seed, error=f"{type(exc).__name__}: {exc}"[:500], will_retry=again)
        if again:
            left["transport"] -= 1
        elif self.mddr_policy.get("end_run_on_model_failure") and model_side(exc) and MODEL_FAILURE is None:
            MODEL_FAILURE = {"source": self.mddr_source, "status": status_of(exc), "error": f"{type(exc).__name__}: {exc}"[:500],
                             "attempts": attempt}
            if self.mddr_events is not None:
                self.mddr_events.write("model_failure", **MODEL_FAILURE)
        return again

    def _refuse_after_failure(self) -> None:
        if self.mddr_policy.get("end_run_on_model_failure") and MODEL_FAILURE is not None:
            if self.mddr_events is not None:
                self.mddr_events.write("llm_call", source=self.mddr_source, ok=False, outcome="not_sent",
                                       error="an earlier request failed on the model's side", attempt=0)
            raise ModelUnavailable(f"not sent: the model failed earlier in this run ({MODEL_FAILURE.get('error')})")

    def _after_reply(self, result, want, attempt, seed, t0, left) -> bool:
        """Judge and log a reply; True when it should be tried again (and the reply budget allows it)."""
        outcome = self._judge(result, want)
        self._record(result, attempt, seed, want, t0, outcome)
        if outcome in ("ok", "json_repaired") or left["reply"] <= 0:
            return False
        left["reply"] -= 1
        return True

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self._refuse_after_failure()
        want, left = self._plan(messages, kwargs)
        result, attempt = None, 0
        while True:
            attempt += 1
            kw, seed = self._attempt_kwargs(kwargs, attempt, want)
            self._start(attempt, seed)
            t0 = time.time()
            try:
                result = super()._generate(messages, stop=stop, run_manager=run_manager, **kw)
            except Exception as exc:
                if not self._after_error(exc, attempt, seed, t0, left):
                    raise
                time.sleep(backoff_s(attempt))
                continue
            if not self._after_reply(result, want, attempt, seed, t0, left):
                return result

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        import asyncio

        self._refuse_after_failure()
        want, left = self._plan(messages, kwargs)
        result, attempt = None, 0
        while True:
            attempt += 1
            kw, seed = self._attempt_kwargs(kwargs, attempt, want)
            self._start(attempt, seed)
            t0 = time.time()
            try:
                result = await super()._agenerate(messages, stop=stop, run_manager=run_manager, **kw)
            except Exception as exc:
                if not self._after_error(exc, attempt, seed, t0, left):
                    raise
                await asyncio.sleep(backoff_s(attempt))
                continue
            if not self._after_reply(result, want, attempt, seed, t0, left):
                return result


TRANSIENT_STATUS = {408, 409, 429}


def transient(exc: BaseException) -> bool:
    """A failure worth sending again, the same cases the OpenAI and Anthropic clients retry by themselves: a
    timeout or dropped connection, or HTTP 408, 409, 429 or 5xx."""
    name = type(exc).__name__          # LangChain re-raises some under its own names (OpenAITimeoutError)
    if any(w in name for w in ("Timeout", "ConnectionError", "ConnectError", "RemoteProtocolError")):
        return True
    code = getattr(exc, "status_code", None)
    if code is None:
        code = getattr(getattr(exc, "response", None), "status_code", None)
    return isinstance(code, int) and (code in TRANSIENT_STATUS or code >= 500)


def status_of(exc: BaseException) -> int | None:
    code = getattr(exc, "status_code", None)
    if code is None:
        code = getattr(getattr(exc, "response", None), "status_code", None)
    return code if isinstance(code, int) else None


def model_side(exc: BaseException) -> bool:
    """A failure that is the model service's, not the agent's: what transient() retries, and a refused key or
    budget (HTTP 401, 402, 403). A 400 (a request the API rejects, such as one over the context) is not one."""
    return transient(exc) or status_of(exc) in (401, 402, 403)


def backoff_s(attempt: int) -> float:
    """Pause before the next attempt after a transport failure: 1, 2, 4, then 8 s (the clients' own range)."""
    return float(min(8, 2 ** max(0, attempt - 2)))


_CLASSES: dict[str, type] = {}


def guarded_class(provider: str) -> type:
    """GuardedChatOpenAI or GuardedChatAnthropic (made once, on first use)."""
    if provider in _CLASSES:
        return _CLASSES[provider]
    from pydantic import Field

    if provider == "openai_compatible":
        from langchain_openai import ChatOpenAI as Base
    else:
        from langchain_anthropic import ChatAnthropic as Base

    class Guarded(_ReplyGuard, Base):
        mddr_events: Any = Field(default=None, exclude=True)
        mddr_source: str = "agent"
        mddr_policy: dict = Field(default_factory=dict)

    Guarded.__name__ = Guarded.__qualname__ = "Guarded" + Base.__name__
    _CLASSES[provider] = Guarded
    return Guarded
