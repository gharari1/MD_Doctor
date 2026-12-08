#!/usr/bin/env python3
"""Summarize the harvest runs: status, the reported RESULT, and the features of each final script that matter for
labelling (units, timestep, damping, initial temperature, run structure, averaging, warnings, neighbour statistics).

    ~/miniconda3/envs/mddr/bin/python suite/private/harvest/summarize.py [--runs suite/private/harvest/runs]

Writes runs/summary.json and prints one block per run. The labels themselves (labels.json) are written by hand
from this summary and the scripts; HARVEST.md is the account.
"""
import argparse
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent


def last_script(run: Path) -> str:
    for p in (run / "final.in.lammps", run / "work" / "in.lammps"):
        if p.is_file() and p.read_text().strip():
            return p.read_text()
    return ""


def log_text(run: Path) -> str:
    parts = []
    for p in (run / "final.stdout.txt", run / "work" / "log.lammps"):
        if p.is_file():
            parts.append(p.read_text(errors="replace"))
    return "\n".join(parts)


def features(script: str, log: str) -> dict:
    lines = [ln.split("#", 1)[0].strip() for ln in script.splitlines()]
    lines = [ln for ln in lines if ln]

    def grab(pat):
        return [m.group(0) for ln in lines for m in [re.match(pat, ln)] if m]

    runs = [int(m.group(1)) for ln in lines for m in [re.match(r"run\s+(\d+)", ln)] if m]
    f = {
        "units": (grab(r"units\s+\S+") or ["(default lj)"])[0],
        "timestep": (grab(r"timestep\s+\S+") or ["(default)"])[0],
        "lattice": grab(r"lattice\s+.*"),
        "velocity": grab(r"velocity\s+.*"),
        "integrators": grab(r"fix\s+\S+\s+\S+\s+(nve|nvt|npt|nph|langevin|temp/\S+|press/\S+).*"),
        "pair": grab(r"pair_(style|coeff|modify)\s+.*"),
        "neigh": grab(r"neigh(bor|_modify)\s+.*"),
        "thermo_modify": grab(r"thermo_modify\s+.*"),
        "averaging": grab(r"fix\s+\S+\s+\S+\s+ave/\S+.*"),
        "computes": grab(r"compute\s+.*"),
        "minimize": bool(grab(r"minimize\s+.*")),
        "runs": runs,
        "prints": grab(r"print\s+.*"),
        "lines": len(lines),
    }
    f["warnings"] = sorted({ln.strip()[:160] for ln in log.splitlines() if ln.lstrip().startswith("WARNING")})
    f["errors"] = sorted({ln.strip()[:200] for ln in log.splitlines() if ln.lstrip().startswith("ERROR")})
    m = re.findall(r"Dangerous builds\s*=\s*(\d+)", log)
    f["dangerous_builds"] = [int(x) for x in m]
    m = re.findall(r"^RESULT\s+(\S+)", log, re.M)
    f["result_lines"] = m[-3:]
    return f


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default=str(HERE / "runs"))
    args = ap.parse_args()
    root = Path(args.runs)
    prompts = {p["id"]: p for p in json.loads((HERE / "prompts.json").read_text())["prompts"]}
    out = []
    for run in sorted(p for p in root.iterdir() if (p / "result.json").is_file()):
        res = json.loads((run / "result.json").read_text())
        script, log = last_script(run), log_text(run)
        # a run that ended in an agent error left its last script only in work/ (not committed): keep a copy
        if not (run / "final.in.lammps").is_file() and script:
            (run / "last_script.in.lammps").write_text(script)
            if (run / "work" / "log.lammps").is_file():
                (run / "last_log_tail.txt").write_text((run / "work" / "log.lammps").read_text(errors="replace")[-4000:])
        rec = {"run": run.name, "prompt": res["id"], "property": prompts[res["id"]]["property"],
               "units_asked": prompts[res["id"]]["units"], "status": res["status"],
               "fix_attempts": res.get("fix_attempts"), "lammps_runs": res.get("lammps_runs"),
               "model_requests": res.get("model_requests"), "seconds": res.get("seconds"),
               "agent_error": (res.get("error") or "")[:160], "features": features(script, log)}
        out.append(rec)
        f = rec["features"]
        print(f"=== {rec['run']}  {rec['status']}  {rec['property']} [{rec['units_asked']}]  fixes={rec['fix_attempts']} "
              f"requests={rec['model_requests']}  RESULT={f['result_lines']}")
        for k in ("units", "timestep", "lattice", "velocity", "integrators", "pair", "neigh", "thermo_modify",
                  "averaging", "runs", "minimize", "dangerous_builds", "warnings", "errors", "agent_error"):
            v = f.get(k, rec.get(k))
            if v not in ([], "", False, None):
                print(f"    {k}: {v}")
    (root / "summary.json").write_text(json.dumps(out, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
