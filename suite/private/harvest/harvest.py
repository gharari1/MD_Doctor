#!/usr/bin/env python3
"""Fault harvest: what does unmodified LammpsAgent get wrong when it writes a simulation from a description?

    source env/qwen/env.sh
    ~/miniconda3/envs/mddr/bin/python suite/private/harvest/harvest.py \
        --model harness/models/qwen.json --out suite/private/harvest/runs [--only p01,p02] [--repeat 0] \
        [--time-budget 7200]

Run from the project root. For every prompt in prompts.json it builds the upstream class
`ursa.agents.LammpsAgent` (ursa-ai 0.18.0, no subclass, no hook) with

  * no template (the model writes the input from the description),
  * the potential given through upstream's user-potential arguments (so nothing is searched or downloaded),
  * the summary step off, 4 MPI processes, at most 3 crash-fix attempts (--max-fix changes that),
  * `mpirun_cmd` pointing at tools/lmp_locked.py: one LAMMPS job at a time, killed after 300 s,

and keeps what came out: the final script, every attempt's script and the tail of its output, LAMMPS's log, the
return code and the token counts. Labelling right from wrong is done afterwards (label.py), against the suite
builder's own simulations of the same prompts.

The model key is read from the environment variable the model configuration names, handed to the chat model and
removed from this process's environment. It is never printed or written.
"""
import argparse
import json
import os
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
sys.path.insert(0, str(PROJECT))
POTENTIALS = PROJECT / "env" / "lammps-src" / "potentials"
LOCKED = HERE.parent / "tools" / "lmp_locked.py"


def run_prompt(prompt: dict, cfg: dict, key: str, out: Path, rep: int, max_fix: int = 3) -> dict:
    from ursa.agents import LammpsAgent

    from harness.events import EventLog
    from harness.model import build_chat_model

    run_dir = out / f"{prompt['id']}_r{rep}"
    work = run_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    events = EventLog(run_dir / "events.jsonl")
    llm = build_chat_model(cfg, key, events=events, seed=rep, source="agent")
    os.environ["URSA_CACHE_HOME"] = str(run_dir / "ursa_cache")
    os.environ["SUITE_LMP_LOG"] = str(run_dir / "lammps_launches.jsonl")
    agent = LammpsAgent(
        llm=llm,
        potential_files=[str(POTENTIALS / f) for f in prompt.get("potential_files", [])],
        pair_style=prompt["pair_style"],
        pair_coeff=prompt["pair_coeff"],
        max_fix_attempts=max_fix,
        mpi_procs=4,
        workspace=work,
        lammps_cmd="lmp",
        mpirun_cmd=str(LOCKED),
        tiktoken_model=cfg.get("tiktoken_model", "gpt-4o"),
        summarize_results=False,
    )
    t0 = time.time()
    result = {"id": prompt["id"], "repeat": rep, "status": "error", "max_fix_attempts": max_fix}
    try:
        state = agent.invoke({"simulation_task": prompt["task"], "elements": prompt.get("elements", []),
                              "template": None})
        rc = state.get("run_returncode")
        hist = state.get("run_history", [])
        result.update(status="exit0" if rc == 0 else ("timeout" if rc == 124 else "lammps_failed"),
                      run_returncode=rc, fix_attempts=state.get("fix_attempts", 0), lammps_runs=len(hist))
        for i, h in enumerate(hist):
            (run_dir / f"attempt_{i:02d}.in.lammps").write_text(h.get("input_script") or "")
            (run_dir / f"attempt_{i:02d}.out.txt").write_text(
                f"returncode={h.get('returncode')}\n--- stdout (tail) ---\n{(h.get('stdout') or '')[-6000:]}\n"
                f"--- stderr (tail) ---\n{(h.get('stderr') or '')[-3000:]}\n")
        (run_dir / "final.in.lammps").write_text(state.get("input_script") or "")
        (run_dir / "final.stdout.txt").write_text(state.get("run_stdout") or "")
    except Exception as exc:  # noqa: BLE001 - a failed prompt is a result, not a reason to stop
        result.update(error=f"{type(exc).__name__}: {exc}"[:1500], traceback=traceback.format_exc()[-3000:])
    result["seconds"] = round(time.time() - t0, 1)
    result["model_config"] = {"name": cfg["name"], "max_tokens": cfg.get("max_tokens"), "extra_body": cfg.get("extra_body")}
    calls = [e for e in events.read() if e.get("type") == "llm_call"]
    result["model_requests"] = len(calls)
    result["input_tokens"] = sum(e.get("input_tokens", 0) for e in calls)
    result["output_tokens"] = sum(e.get("output_tokens", 0) for e in calls)
    result["model_seconds"] = round(sum(e.get("seconds") or 0 for e in calls), 1)
    result["requests_at_token_cap"] = sum(1 for e in calls if cfg.get("max_tokens") and e.get("output_tokens", 0) >= cfg["max_tokens"])
    result["reasoning_tokens"] = sum(e.get("reasoning_tokens", 0) for e in calls)
    (run_dir / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--prompts", default=str(HERE / "prompts.json"))
    ap.add_argument("--only", default="")
    ap.add_argument("--repeat", type=int, default=0)
    ap.add_argument("--max-fix", type=int, default=3, help="LammpsAgent max_fix_attempts (upstream default 10)")
    ap.add_argument("--time-budget", type=float, default=7200, help="start no new prompt after this many seconds")
    args = ap.parse_args()

    from harness.model import load_model_config

    cfg = load_model_config(args.model)
    key = os.environ.pop(cfg["api_key_env"], "")
    if not key:
        print(f"harvest: environment variable {cfg['api_key_env']} is not set", file=sys.stderr)
        return 1
    os.environ.setdefault("MPLBACKEND", "Agg")
    os.environ["SUITE_LMP_TIMEOUT"] = "300"
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    prompts = json.loads(Path(args.prompts).read_text())["prompts"]
    only = {s for s in args.only.split(",") if s}
    t0 = time.time()
    for p in prompts:
        if only and p["id"] not in only:
            continue
        if (out / f"{p['id']}_r{args.repeat}" / "result.json").exists():
            continue
        if time.time() - t0 > args.time_budget:
            print(f"harvest: time budget used up before {p['id']}", flush=True)
            break
        r = run_prompt(p, cfg, key, out, args.repeat, args.max_fix)
        print(f"HARVEST {r['id']} r{r['repeat']} status={r['status']} fixes={r.get('fix_attempts')} "
              f"runs={r.get('lammps_runs')} requests={r['model_requests']} seconds={r['seconds']}", flush=True)
    print("HARVEST done", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
