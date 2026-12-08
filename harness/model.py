"""The model is a harness setting, never part of an arm.

A model configuration is a small JSON file (harness/models/*.json):

    name            label used in manifests
    provider        "openai_compatible" (langchain_openai.ChatOpenAI) or "anthropic" (langchain_anthropic.ChatAnthropic)
    base_url        the endpoint; may be null for the provider's default
    base_url_env    optional: name of an environment variable that overrides base_url when set
    model           the model id sent to the endpoint
    api_key_env     NAME of the environment variable that holds the key when run_task starts. The key itself is
                    never in a file. run_task takes it out of its own environment and hands it to the agent process
                    on a pipe (see run_task.take_key).
    temperature     optional; omitted means the server's default (for SGLang: the model's generation_config.json)
    top_p, presence_penalty, frequency_penalty   optional sampling settings, sent when set
    max_tokens      optional cap on one completion (thinking tokens included)
    timeout_s       request timeout
    max_retries     client-side retries (connection errors and timeouts; the OpenAI client's own)
    extra_body      optional provider-specific request fields (openai_compatible only), e.g. top_k, min_p,
                    chat_template_kwargs
    replies         optional reply handling (harness/replies.py): {"retries": n, "json": "schema"|"repair"|"off"}.
                    retries: extra attempts when a reply is empty or, where JSON was asked for, unreadable;
                    json: how JSON replies are obtained. Omitted: no retries, no JSON handling.
    supports_seed   whether the run's seed is sent as the `seed` request field
    tiktoken_model  model name LammpsAgent uses for token counting when it trims text
    context_window  tokens; informational
    price_usd_per_mtok   {"input": x, "output": y, "cache_read": z, "cache_write": w} or null when there is no API price
    self_hosted     true when the cost is GPU time, not dollars (GPU minutes are then recorded)
    health_url      optional: a URL answering 200 when the server is up; run_task polls it once before each task
                    (recorded as model_health in the manifest; for the self-hosted server this also resets its idle
                    watchdog)
    server_info_env optional: NAME of an environment variable holding a JSON description of the server (code
                    commit, launch flags, weights revision); recorded as model.server and part of config_hash
    server_info_url optional, instead of server_info_env: a URL whose JSON answer describes the server, read once
                    when run_task or harness.pin starts (true means <base origin>/mddr/info: the course forwarder,
                    env/course/forward.py). Recorded as model.server and part of config_hash; null when it cannot
                    be read (run_task --require-clean then refuses)
    model_failure_ends_run  optional (hosted models): when a request fails for good on the model's side (HTTP
                    408/409/429/5xx, 401/402/403, a timeout or a dropped connection, after the transport retries),
                    the run ends as worker_error with `model_failure` set, a cause outside the arm, even if the agent
                    or the hook would carry on without that reply; later requests in the run are not sent

Keys starting with "_" are comments (the sources of the sampling values are kept there).

`build_chat_model` turns a configuration into the LangChain chat model that LammpsAgent takes as `llm`: the
provider's class with the reply handling of harness/replies.py, which writes one `llm_call` event per request
attempt (tokens, seconds, finish reason, attempt, outcome, and `source`: "agent" or "hook") to the run's event log.
The worker builds two instances, one for LammpsAgent and one for the hook, so the two can be told apart; only the
agent's one recognises upstream's JSON requests on its own (a hook asks with `ctx.llm.with_json(...)`).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


REQUIRED = ("name", "provider", "model", "api_key_env")
PLACEHOLDER_KEYS = ("base_url", "model")


class ModelConfigError(ValueError):
    pass


def load_model_config(path: str | Path) -> dict:
    cfg = json.loads(Path(path).read_text())
    cfg = {k: v for k, v in cfg.items() if not k.startswith("_")}       # keys starting with _ are comments
    for key in REQUIRED:
        if key not in cfg:
            raise ModelConfigError(f"{path}: missing '{key}'")
    if cfg["provider"] not in ("openai_compatible", "anthropic"):
        raise ModelConfigError(f"{path}: unknown provider {cfg['provider']!r}")
    blanks = [k for k in PLACEHOLDER_KEYS if cfg.get(k) in ("", "FILL_ME_IN")]
    if blanks:
        raise ModelConfigError(
            f"{path}: this configuration is a placeholder; fill in {', '.join(blanks)} "
            "(for hosted Claude they come from the course's Canvas announcement and must not be guessed)"
        )
    return cfg


def resolved_base_url(cfg: dict) -> str | None:
    env_name = cfg.get("base_url_env")
    if env_name and os.environ.get(env_name):
        return os.environ[env_name]
    return cfg.get("base_url") or None


def health_url(cfg: dict) -> str | None:
    if cfg.get("health_url_env") and os.environ.get(cfg["health_url_env"]):
        return os.environ[cfg["health_url_env"]]
    if cfg.get("health_url") is True:                      # derive it from the base URL: <origin>/health
        base = resolved_base_url(cfg) or ""
        return base[: -len("/v1")] + "/health" if base.endswith("/v1") else None
    return cfg.get("health_url") or None


def server_info_url(cfg: dict) -> str | None:
    url = cfg.get("server_info_url")
    if url is True:
        base = resolved_base_url(cfg) or ""
        return base[: -len("/v1")] + "/mddr/info" if base.endswith("/v1") else None
    return url or None


def server_info(cfg: dict) -> dict | None:
    if cfg.get("server_info_url"):
        import urllib.request

        url = server_info_url(cfg)
        if not url:
            return None
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                info = json.loads(r.read(1 << 20))
        except Exception:  # noqa: BLE001 - recorded as not described
            return None
        return info if isinstance(info, dict) else {"unreadable": True}
    name = cfg.get("server_info_env")
    if not name or not os.environ.get(name):
        return None
    try:
        info = json.loads(os.environ[name])
    except json.JSONDecodeError:
        return {"unreadable": True}
    return info if isinstance(info, dict) else {"unreadable": True}


def public_view(cfg: dict) -> dict:
    """The configuration as it may be written to a manifest: everything except secrets (there are none in the
    file; the key's environment variable is recorded by name only), with the resolved base URL and, where the
    configuration names one, the server's description."""
    out = dict(cfg)
    out["base_url"] = resolved_base_url(cfg)
    if cfg.get("server_info_env") or cfg.get("server_info_url"):
        out["server"] = server_info(cfg)
    return out


SAMPLING_KEYS = ("temperature", "top_p", "presence_penalty", "frequency_penalty", "max_tokens")


def reply_policy(cfg: dict, source: str) -> dict:
    """The reply handling for one model object: the configuration's `replies` block, plus whether this object
    recognises upstream LammpsAgent's JSON requests by itself (the agent's model does; the hook's does not)."""
    r = cfg.get("replies") or {}
    out = {"retries": int(r.get("retries", 0)), "json": r.get("json", "off"), "auto_json": source == "agent",
           # the configuration's max_retries, done by harness/replies.py, not by the HTTP client (R1 re-check,
           # finding 10): each one is logged and counted
           "transport_retries": int(cfg.get("max_retries", 2))}
    if cfg.get("model_failure_ends_run"):         # hosted models only; absent for the self-hosted Qwen
        out["end_run_on_model_failure"] = True
    return out


def build_chat_model(cfg: dict, key: str, events=None, seed: int | None = None, source: str = "agent"):
    """Build the LangChain chat model for a configuration with the given key. The key is not stored on disk,
    logged, or returned."""
    if not key:
        raise ModelConfigError(f"no key for model config '{cfg['name']}' (environment variable {cfg['api_key_env']})")
    from .replies import guarded_class

    common: dict[str, Any] = {"model": cfg["model"], "api_key": key, "timeout": cfg.get("timeout_s", 600),
                              "max_retries": 0,          # the client's own retries are invisible; replies.py does them
                              "mddr_events": events, "mddr_source": source,
                              "mddr_policy": reply_policy(cfg, source),
                              "disable_streaming": True}   # every request goes through _generate, where it is logged
    for k in SAMPLING_KEYS:
        if cfg.get(k) is not None:
            common[k] = cfg[k]
    base_url = resolved_base_url(cfg)
    if cfg["provider"] == "openai_compatible":
        kwargs = dict(common, base_url=base_url, stream_usage=True)
        if cfg.get("extra_body"):
            kwargs["extra_body"] = cfg["extra_body"]
        if seed is not None and cfg.get("supports_seed"):
            kwargs["seed"] = seed
        return guarded_class("openai_compatible")(**kwargs)
    kwargs = {k: v for k, v in common.items() if k not in ("presence_penalty", "frequency_penalty")}
    if base_url:
        kwargs["base_url"] = base_url
    return guarded_class("anthropic")(**kwargs)


def cost_usd(cfg: dict, totals: dict) -> float | None:
    """API cost of a run from its token totals, or None when the configuration has no price."""
    price = cfg.get("price_usd_per_mtok")
    if not price or price.get("input") is None or price.get("output") is None:
        return None
    price = {k: v for k, v in price.items() if v is not None}
    plain_in = totals.get("input_tokens", 0) - totals.get("cache_read_tokens", 0) - totals.get("cache_write_tokens", 0)
    usd = (
        max(plain_in, 0) * price.get("input", 0.0)
        + totals.get("cache_read_tokens", 0) * price.get("cache_read", price.get("input", 0.0))
        + totals.get("cache_write_tokens", 0) * price.get("cache_write", price.get("input", 0.0))
        + totals.get("output_tokens", 0) * price.get("output", 0.0)
    ) / 1e6
    return round(usd, 6)
