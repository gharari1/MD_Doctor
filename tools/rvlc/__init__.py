"""Arm RVLC: B0's start (upstream LammpsAgent rewrites the given in.lammps), then B2's generic re-check.

Built outside harness/ (2026-12-04, the user's word: "run B0 rewrite + full LLM check starting from Haiku, then
sonnet, opus, then standard"; harness/ stays frozen). The like-for-like partner of arm RVG1 (B0's rewrite, then D1
vG1): a copy of tools/rvG1 with B2's hook (generic-recheck-b2, md_doctor.hooks:get_hook("B2")) in place of D1's.
`diff -r tools/rvG1 tools/rvlc` shows only names, labels, the arm given to the harness (B2 for D1), the manifest's
status line, the checks' expectations about the hook and the README. tools/rvG1, tools/rv20 and tools/rv14 are left
byte-identical. No MD Doctor checks run in this arm: B2 is the model alone, asked whether the result is right.
IN-SAMPLE (the arm's design postdates the test results), UNREVIEWED, DESCRIPTION ONLY: never pooled with or
differenced against other batches, nor across models.

What a run is:
  * B0's entry, unchanged: upstream LammpsAgent's `_author` node writes in.lammps from the statement
    (`simulation_task`) and the given script (`template`), with the same `agent_inputs`, `agent_task_text` and
    constructor arguments as harness.agent.build_b0 (agent.py);
  * after a LAMMPS run that exits 0, the harness's `_verify` node (harness.agent.HookedLammpsAgent._verify, called
    unchanged) runs B2's hook from src/ (md_doctor.hooks:get_hook("B2"), GenericRecheck, generic-recheck-b2;
    hook_source_hash 2af3c1910953, the hash of all of src/, the same as D1's) on the script the agent wrote, then
    `_post_run`;
  * everything else as B2 (and D1, which the harness runs identically apart from the hook): the guard, the shared
    run budget (6) and its crash-fix condition, the verification rounds (max_revisions 3, one more call after),
    timeouts, summary step off, the sandbox, the model settings, the hook's statement (diagnosis) from the worker's
    pipe.

The harness's launch path is used as it is (harness.run_task, with --arm B2, so the scorer reads the run as B2 and
the hook, its hash and the diagnosis are B2's). run_rvlc.py changes two things around it, both outside harness/:
the agent process is mddr_rvlc.worker (this package, copied into the run's import folder, which the sandbox can
read and the run cannot write) instead of harness.worker, and the manifest gets `config_label` "RVLC" and an `rvlc`
block with the arm's pin. See README.md.

This file is also imported inside the run (as mddr_rvlc): standard library only here.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

CONFIG_LABEL = "RVLC"                  # never "B0", "B2", "D1" or "D2", and contains none of them
ARM_FOR_HARNESS = "B2"                 # the name run_task and the scorer get: the run is treated as B2's
HOOK_OF_RECORD = "2af3c1910953"        # B2's hook_source_hash: all of src/ (D1 vG1's tree, 71c4cee06)
PACKAGE_IN_RUN = "mddr_rvlc"           # the name of this package inside the run (<run dir>/pylib/mddr_rvlc/)
IN_RUN_FILES = ("__init__.py", "agent.py", "worker.py")        # copied into the run
PIN_FILES = (*IN_RUN_FILES, "run_rvlc.py")                     # everything of this arm that decides what a run does
HERE = Path(__file__).resolve().parent


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def files_sha256(root: Path = HERE, names=PIN_FILES) -> dict:
    return {n: sha256_bytes((Path(root) / n).read_bytes()) for n in names}


def rvlc_pin(config_hash: str, hook_source_hash: str | None) -> dict:
    """The arm's pin, H_RVLC: {"hash", and its parts}: the harness's config_hash (settings, model, versions,
    harness source), the hook's source hash (B2's, all of src/), and this arm's own files."""
    files = files_sha256()
    parts = {"config_label": CONFIG_LABEL, "arm_for_harness": ARM_FOR_HARNESS, "config_hash": config_hash,
             "hook_source_hash": hook_source_hash, "files_sha256": files}
    blob = json.dumps(parts, sort_keys=True, separators=(",", ":"))
    return {"hash": sha256_bytes(blob.encode()), **parts}
