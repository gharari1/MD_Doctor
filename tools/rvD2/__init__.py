"""Arm RVD2: arm RVG1 (B0's rewrite of the given in.lammps, then MD Doctor D1 vG1 after every LAMMPS run), with D1's
script checks made once more before the first run, so that no run is spent on a script already known to be wrong.

Built outside harness/ (2026-12-05, the user's go-ahead for the project's 125% goal, D2 against D1; harness/ stays
frozen). A copy of tools/rvG1 (arm RVG1), left byte-identical so its pins of record stay reproducible, with one node
added to the agent's graph: `_author` -> `_precheck` -> `_run_lammps` (agent.py). CATEGORY-GUIDED (vG1's checks),
IN-SAMPLE (the arm's design postdates the test results), UNREVIEWED, DESCRIPTION ONLY: compared with the RVG1 batches
run earlier, which is a comparison across batches.

What a run is:
  * B0's entry, unchanged: upstream LammpsAgent's `_author` node writes in.lammps from the statement
    (`simulation_task`) and the given script (`template`), with the same `agent_inputs`, `agent_task_text` and
    constructor arguments as harness.agent.build_b0 (agent.py);
  * before the first LAMMPS run, `_precheck` calls the D2 hook's `precheck` on the script the agent wrote
    (md_doctor.hooks:get_hook("D2"), src/md_doctor/d2_prerun.py): D1 vG1's checks that read only the statement and
    the script; if one fails, D1's own correction request, and the corrected script is the one that is run. The
    correction counts as one of the task's revisions;
  * after a LAMMPS run that exits 0, the harness's `_verify` node (harness.agent.HookedLammpsAgent._verify, called
    unchanged) runs the same hook's `verify`, which is D1 vG1's (MDDoctorFixed.verify, inherited), then `_post_run`;
  * everything else as D1: the guard, the shared run budget and its crash-fix condition, timeouts, summary step off,
    the sandbox, the model settings, the hook's statement (diagnosis) from the worker's pipe.

The harness's launch path is used as it is (harness.run_task, with --arm D2, so the manifest, answer.json and the
scorer read the run as D2's and the hook and its hash are D2's). run_rvD2.py changes two things around it, both
outside harness/: the agent process is mddr_rvD2.worker (this package, copied into the run's import folder, which
the sandbox can read and the run cannot write) instead of harness.worker, and the manifest gets `config_label`
"RVD2" and an `rvd2` block with the arm's pin. See README.md.

This file is also imported inside the run (as mddr_rvD2): standard library only here.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

CONFIG_LABEL = "RVD2"                  # the planner's label (2026-12-05); never "B0", "D1" or "D2" alone
ARM_FOR_HARNESS = "D2"                 # the name run_task and the scorer get: the run is treated as D2's
HOOK_OF_RECORD = "5617f5f7f9b0"        # the D2 hook's hook_source_hash (src/ on md_dr, 2026-12-05; all of src/)
OVERLAP_ENV = "MDDR_RVD2_OVERLAP"       # "0" in the agent's environment: no overlap (run_rvD2 --no-overlap); else on
# "1" in the agent's environment: the diagnostic run is also made early, beside the first LAMMPS run (run_rvD2
# --early-diagnostic). Off unless asked for: on the Haiku dev pilot of 2026-12-05 it cost more time than it hid.
EARLY_DIAGNOSTIC_ENV = "MDDR_RVD2_EARLY_DIAGNOSTIC"
PACKAGE_IN_RUN = "mddr_rvD2"           # the name of this package inside the run (<run dir>/pylib/mddr_rvD2/)
IN_RUN_FILES = ("__init__.py", "agent.py", "worker.py")        # copied into the run
PIN_FILES = (*IN_RUN_FILES, "run_rvD2.py")                     # everything of this arm that decides what a run does
HERE = Path(__file__).resolve().parent


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def files_sha256(root: Path = HERE, names=PIN_FILES) -> dict:
    return {n: sha256_bytes((Path(root) / n).read_bytes()) for n in names}


def rvD2_pin(config_hash: str, hook_source_hash: str | None, overlap: bool = True, early_diagnostic: bool = False) -> dict:
    """The arm's pin, H_RVD2: {"hash", and its parts}: the harness's config_hash (settings, model, versions,
    harness source), the hook's source hash (D2's, all of src/), this arm's own files, and which overlaps are on
    (agent.py): `overlap`, the statement request while the script is written (on unless --no-overlap), and
    `early_diagnostic`, the diagnostic run beside the first LAMMPS run (off unless --early-diagnostic). Each of the three
    settings has its own pin."""
    files = files_sha256()
    parts = {"config_label": CONFIG_LABEL, "arm_for_harness": ARM_FOR_HARNESS, "config_hash": config_hash,
             "hook_source_hash": hook_source_hash, "files_sha256": files, "overlap": bool(overlap),
             "early_diagnostic": bool(overlap) and bool(early_diagnostic)}
    blob = json.dumps(parts, sort_keys=True, separators=(",", ":"))
    return {"hash": sha256_bytes(blob.encode()), **parts}
