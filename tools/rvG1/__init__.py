"""Arm RVG1: B0's start (upstream LammpsAgent rewrites the given in.lammps), then MD Doctor D1 vG1's checks.

Built outside harness/ (2026-12-04, the user's word: "what i want is B0 rewrite + vG1"; harness/ stays frozen). A
copy of tools/rv20 (arm RV20, B0 then D1 v2.0), itself a copy of tools/rv14 (B0 then D1 v1.4); both left
byte-identical so their pins of record stay reproducible. D1 vG1 (category-guided, md-doctor-d1-vG1, landed
71c4cee06; tests/reports/guided_vG1.md) in place of v2.0: `diff -r tools/rv20 tools/rvG1` shows only names, labels,
the hook of record, the manifest's status line, the checks' one LAMMPS rank and the README. CATEGORY-GUIDED (vG1),
IN-SAMPLE (the arm's design postdates the test results), UNREVIEWED, DESCRIPTION ONLY: never pooled with or
differenced against other batches, nor across models.

What a run is:
  * B0's entry, unchanged: upstream LammpsAgent's `_author` node writes in.lammps from the statement
    (`simulation_task`) and the given script (`template`), with the same `agent_inputs`, `agent_task_text` and
    constructor arguments as harness.agent.build_b0 (agent.py);
  * after a LAMMPS run that exits 0, the harness's `_verify` node (harness.agent.HookedLammpsAgent._verify, called
    unchanged) runs the frozen D1 hook from src/ (md_doctor.hooks:get_hook("D1"), hook_source_hash 2af3c1910953 on
    2026-12-03) on the script the agent wrote, then `_post_run`;
  * everything else as D1: the guard, the shared run budget and its crash-fix condition, timeouts, summary step off,
    the sandbox, the model settings, the hook's statement (diagnosis) from the worker's pipe.

The harness's launch path is used as it is (harness.run_task, with --arm D1, so the scorer reads the run as D1 and
the hook, its hash and the diagnosis are D1's). run_rvG1.py changes two things around it, both outside harness/:
the agent process is mddr_rvG1.worker (this package, copied into the run's import folder, which the sandbox can
read and the run cannot write) instead of harness.worker, and the manifest gets `config_label` "RVG1" and an `rvG1`
block with the arm's pin. See README.md.

This file is also imported inside the run (as mddr_rvG1): standard library only here.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

CONFIG_LABEL = "RVG1"                  # never "B0", "D1" or "D2", and contains none of them
ARM_FOR_HARNESS = "D1"                 # the name run_task and the scorer get: the run is treated as D1's
HOOK_OF_RECORD = "2af3c1910953"        # D1 vG1's hook_source_hash (src/ on md_dr, 2026-12-03)
PACKAGE_IN_RUN = "mddr_rvG1"           # the name of this package inside the run (<run dir>/pylib/mddr_rvG1/)
IN_RUN_FILES = ("__init__.py", "agent.py", "worker.py")        # copied into the run
PIN_FILES = (*IN_RUN_FILES, "run_rvG1.py")                     # everything of this arm that decides what a run does
HERE = Path(__file__).resolve().parent


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def files_sha256(root: Path = HERE, names=PIN_FILES) -> dict:
    return {n: sha256_bytes((Path(root) / n).read_bytes()) for n in names}


def rvG1_pin(config_hash: str, hook_source_hash: str | None) -> dict:
    """The arm's pin, H_RVG1: {"hash", and its parts}: the harness's config_hash (settings, model, versions,
    harness source), the hook's source hash (D1's, all of src/), and this arm's own files."""
    files = files_sha256()
    parts = {"config_label": CONFIG_LABEL, "arm_for_harness": ARM_FOR_HARNESS, "config_hash": config_hash,
             "hook_source_hash": hook_source_hash, "files_sha256": files}
    blob = json.dumps(parts, sort_keys=True, separators=(",", ":"))
    return {"hash": sha256_bytes(blob.encode()), **parts}
