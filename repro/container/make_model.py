"""Model presets and the run's harness model configuration (inside the image).

    python make_model.py resolve --endpoint course --model claude-haiku-5.5
        prints shell assignments the entry script reads: PRESET, REFERENCE, ROUTE, PRICE_IN, PRICE_OUT (empty when
        the person must enter them), CAP_PILOT, CAP_TEST, REFUSE_FIELDS, MAX_TOKENS_CAP
    python make_model.py write --provider openai --model claude-haiku-5.5 --preset claude-haiku-5.5 \\
        --price-in 0.1 --price-out 0.5 --fw http://mddr-fw:30050 --out /out/<batch>/_driver/model.json

`write` starts from the harness model configuration our runs used for that model (models/presets.json:
base_config), so the sampling settings, token cap, retries and reply handling are ours, and changes only the
connection: the base URL is the kit's forwarder, the key variable is MDDR_REPRO_TOKEN (the per-batch token, not
the person's key), health and server description come from the forwarder, and the price is the one given. The file
is written outside harness/, so harness_source_hash is not touched. No key is ever written.
"""
from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
from pathlib import Path

REPRO = Path(__file__).resolve().parent.parent
PROJECT = Path(__import__("os").environ.get("MDDR_PROJECT", REPRO.parent))
TOKEN_VAR = "MDDR_REPRO_TOKEN"


def presets() -> dict:
    return json.loads((REPRO / "models" / "presets.json").read_text())


def find_preset(model: str, endpoint: str) -> tuple[str, dict]:
    p = presets()["models"]
    if model in p and model != "other":
        return model, p[model]
    for name, entry in p.items():
        if model in (entry.get("aliases") or {}).get(endpoint, []):
            return name, entry
    return "other", p["other"]


def resolve(endpoint: str, model: str) -> dict:
    name, e = find_preset(model, endpoint)
    price = (e.get("price_usd_per_mtok") or {}).get(endpoint) or {}
    route = e.get("route")
    if name != "other" and endpoint != route:
        route = f"{endpoint} (ours: {route})"
    return {"PRESET": name, "REFERENCE": e.get("reference") or "", "ROUTE": route or endpoint,
            "PRICE_IN": price.get("input", ""), "PRICE_OUT": price.get("output", ""),
            "CAP_PILOT": e["cap_usd"]["pilot"], "CAP_TEST": e["cap_usd"]["test"],
            "REFUSE_FIELDS": e.get("refuse_fields", ""), "MAX_TOKENS_CAP": e.get("max_tokens_cap", 32768)}


def build_config(provider: str, model: str, preset: str, price_in: float, price_out: float, fw: str,
                 endpoint: str, upstream: str) -> dict:
    entry = presets()["models"][preset]
    base = json.loads((PROJECT / entry["base_config"]).read_text())
    cfg = {k: v for k, v in base.items() if not k.startswith("_")}
    for k in ("base_url_env", "server_info_env", "health_url_env", "forwarder_upstream"):
        cfg.pop(k, None)
    fw = fw.rstrip("/")
    cfg.update({
        "_repro": (f"Written by repro/container/make_model.py from {entry['base_config']} (preset {preset}); only the "
                   f"connection fields changed. Reached through the kit's forwarder ({fw}), which holds the key and "
                   f"forwards to {upstream} ({endpoint}). The run holds only the per-batch token ({TOKEN_VAR})."),
        "name": f"repro-{model}",
        "provider": "openai_compatible" if provider == "openai" else "anthropic",
        "base_url": fw + "/v1" if provider == "openai" else fw,
        "model": model,
        "api_key_env": TOKEN_VAR,
        "health_url": fw + "/health",
        "server_info_url": fw + "/mddr/info",
        "model_failure_ends_run": True,
        "price_usd_per_mtok": {"input": price_in, "output": price_out},
        "self_hosted": entry.get("route") == "self-hosted" and price_in == 0 and price_out == 0,
    })
    if upstream:
        # run_task's server check: the forwarder's /mddr/info must name this model and this upstream (it reports
        # --upstream without a trailing slash), as our course forwarder's description names api.cs2680.com
        cfg["forwarder_upstream"] = upstream.rstrip("/")
    return cfg


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("resolve")
    r.add_argument("--endpoint", required=True, choices=sorted(presets()["endpoints"]))
    r.add_argument("--model", required=True)
    w = sub.add_parser("write")
    w.add_argument("--provider", choices=["openai", "anthropic"], required=True)
    w.add_argument("--model", required=True)
    w.add_argument("--preset", required=True)
    w.add_argument("--price-in", type=float, required=True)
    w.add_argument("--price-out", type=float, required=True)
    w.add_argument("--fw", required=True)
    w.add_argument("--endpoint", default="custom")
    w.add_argument("--upstream", default="")
    w.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "resolve":
        if not re.fullmatch(r"[A-Za-z0-9._:/@-]{1,200}", a.model):
            print("make_model: the model id has characters a model id does not have", file=sys.stderr)
            return 2
        for k, v in resolve(a.endpoint, a.model).items():
            print(f"{k}={shlex.quote(str(v))}")
        return 0
    cfg = build_config(a.provider, a.model, a.preset, a.price_in, a.price_out, a.fw, a.endpoint, a.upstream)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(cfg, indent=2) + "\n"
    if out.exists() and out.read_text() != text:
        print(f"make_model: {out} exists with another configuration; a batch keeps one model configuration "
              "(start a new batch folder)", file=sys.stderr)
        return 3
    out.write_text(text)
    print(f"make_model: wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
