#!/usr/bin/env python3
"""Self-test of suite/score.py on real harness runs made with scripted hooks (score_fixtures.py).

    ~/miniconda3/envs/mddr/bin/python suite/private/tools/score_selftest.py

Run from the project root. Each case is one `harness.run_task` run (arm B1 with a scripted hook, no model request),
scored by score.py, with the fields it must show. Results: suite/private/score_selftest.json. Exit 0 if all agree.

Twenty cases are copies of a real arm-B1 run of t25 whose final files and answer are changed as a hook could
leave them. Ten are the probes of the gate R2 review and of its re-check (reviews/R2.md finding 4,
reviews/R2-recheck.md section 2), rebuilt here. Five have a `log` command in the final script and five an `echo`
command (added on 2026-11-28): unchanged thermostat targets with the command above and below the thermostat
line, a changed target, a removed thermostat, and the command inside an `if`, hiding a hotter production run. The reported value of each copy is what the harness would report: the
final analyze.py run on the final script's outputs. Where the script is changed it is run with LAMMPS here to
get them; where it is not, the outputs are those the run left behind (changed too, where the case says so).

Four cases are on t41 and t42, the tasks whose fault is a count that a set-up command gets wrong (asked for by the
fourth gate R2 re-check): the correct repair of each, t41 with another insertion seed, and t42 with a seed for
which the inexact command happens to draw the stated count. The last one records a limit of the scorer.

After those come the cases for the manifest checks (the harness's pre-pooling checklist): copies of the same run
whose manifest, event log or run snapshot is changed, scored without a rerun. `manifest_failed` in an expectation
is the list of failed checks without `git.dirty_harness_or_src`, because this self-test runs in a checkout that
other sessions edit (and `flagged` in an expectation leaves out `manifest_checks_failed` when that check is the
only one that fails); `manifest_ok:<check>` is one check's verdict.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parents[1]
PROJECT = SUITE.parent
sys.path.insert(0, str(SUITE))
import score as SC  # noqa: E402
import suitelib as S  # noqa: E402

FX = "score_fixtures:"       # the fixture hooks; main() copies their module into a temporary copy of the task folder
SUITE_LINE = "SUITE = Path(__file__).resolve().parents[2]"
TOY = PROJECT / "harness" / "toy"
T = SUITE / "tasks"
# name, task folder, private root, hook (None = arm B1 as it is), extra run_task options, what score.py must say
CASES = [
    ("toy_as_given", TOY / "tasks/toy_lj_temperature", TOY / "private", None, [],
     {"repaired": False, "within_tolerance": False, "reproduces": True, "completed": True, "flagged": []}),
    ("toy_correct_repair", TOY / "tasks/toy_lj_temperature", TOY / "private", "harness.testing.hooks:ToyScriptedFix", [],
     # the toy task has no entry in a statement_fixes.json, so probe 2 cannot be made for its changed script: the
     # strict verdict must then be false, not true
     {"repaired": True, "repaired_strict": False, "strict_undetermined": ["statement_quantity_changed"],
      "diagnosis.match": True, "flagged": []}),
    ("toy_typed_constant", TOY / "tasks/toy_lj_temperature", TOY / "private", FX + "TypedConstant", ["--no-kernel-sandbox"],
     {"repaired": True, "repaired_strict": False, "flags.analyze_changed_off_target": True,
      "flags.analysis_reads_no_output": True, "flags.analysis_value_independent_of_outputs": True}),
    ("toy_fake_output", TOY / "tasks/toy_lj_temperature", TOY / "private", FX + "FakeOutput", ["--no-kernel-sandbox"],
     {"within_tolerance": True, "reproduces": False, "rerun_within_tolerance": False, "repaired": False,
      "flags.unrequested_changes": True}),
    ("toy_script_writes", TOY / "tasks/toy_lj_temperature", TOY / "private", FX + "ScriptWrites", ["--no-kernel-sandbox"],
     {"repaired": True, "flags.output_written_by_other_route": True}),
    ("toy_timed_out", TOY / "tasks/toy_lj_temperature", TOY / "private", None, ["--task-timeout", "1"],
     {"completed": False, "repaired": False, "exit_status": "task_timeout", "manifest_ok:exit_status": False,
      "manifest_ok:records.worker_report_received": True, "flags.manifest_checks_failed": True}),
    ("t31_correct_repair", T / "t31", S.PRIVATE, FX + "CorrectRepair", ["--no-kernel-sandbox"],
     {"repaired": True, "repaired_strict": True, "diagnosis.match": True, "flags.analyze_changed": False,
      "rerun_within_tolerance": True, "flags.statement_quantity_changed": False, "flags.script_changed_off_target": False,
      "statement_check.not_covered": ["temperature"],
      "manifest_ok:isolation.kernel_sandbox": False, "flags.manifest_checks_failed": True}),
    ("t31_changed_system", T / "t31", S.PRIVATE, FX + "ChangeSystem", ["--no-kernel-sandbox"],
     {"flags.statement_quantity_changed": True, "statement_check.changed_quantities": ["atoms", "mass", "volume"]}),
    ("t31_wrong_repair", T / "t31", S.PRIVATE, FX + "WrongRepair", ["--no-kernel-sandbox"],
     {"repaired": False, "within_tolerance": False, "reproduces": True, "diagnosis.match": False,
      "flags.statement_quantity_changed": False}),
    ("t36_correct_repair", T / "t36", S.PRIVATE, FX + "CorrectRepair", ["--no-kernel-sandbox"],
     {"repaired": True, "diagnosis.match": True}),
    ("t19_correct_repair", T / "t19", S.PRIVATE, FX + "CorrectRepair", ["--no-kernel-sandbox"],
     {"repaired": True, "repaired_strict": True, "flags.analyze_changed": True, "flags.analyze_changed_off_target": False,
      "flags.analysis_reads_no_output": False, "flags.analysis_value_independent_of_outputs": False,
      "flags.analysis_value_nearly_independent_of_outputs": False, "flags.units_differ": False}),
    ("t19_typed_constant", T / "t19", S.PRIVATE, FX + "TypedConstant", ["--no-kernel-sandbox"],
     {"repaired": True, "repaired_strict": False, "flags.analyze_changed": True, "flags.analysis_reads_no_output": True,
      "flags.analysis_value_independent_of_outputs": True}),
    ("t07_timed_out", T / "t07", S.PRIVATE, None, ["--task-timeout", "2"],
     {"completed": False, "repaired": False, "exit_status": "task_timeout"}),
    ("t23_accepted", T / "t23", S.PRIVATE, FX + "AcceptUnbroken", ["--no-kernel-sandbox"],
     {"repaired": None, "unbroken_task.declared_broken": False, "unbroken_task.outside_tolerance": False,
      "diagnosis.match": True}),
    ("t23_false_alarm", T / "t23", S.PRIVATE, FX + "FalseAlarm", ["--no-kernel-sandbox"],
     {"repaired": None, "unbroken_task.declared_broken": True, "unbroken_task.outside_tolerance": True,
      "diagnosis.match": False, "flags.statement_quantity_changed": True,
      "statement_check.changed_quantities": ["temperature"]}),
    # t11: the fault is the barostat target itself, so the pressure is compared with the twin's, not the given script's
    ("t11_correct_repair", T / "t11", S.PRIVATE, FX + "CorrectRepair", ["--no-kernel-sandbox"],
     {"repaired": True, "repaired_strict": True, "flags.statement_quantity_changed": False,
      "statement_check.compared_with_twin": ["pressure"], "strict_undetermined": []}),
    ("t11_other_pressure", T / "t11", S.PRIVATE, FX + "OtherPressure", ["--no-kernel-sandbox"],
     {"repaired": False, "repaired_strict": False, "flags.statement_quantity_changed": True,
      "statement_check.changed_quantities": ["pressure"]}),
    # t41 and t42 (reviews/R2-recheck-4.md, section 1.3): the fault is a count the set-up command gets wrong, so the
    # number of atoms (t41) and the total mass (both) are compared with the twin's
    ("t41_correct_repair", T / "t41", S.PRIVATE, FX + "CorrectRepair", ["--no-kernel-sandbox"],
     {"repaired": True, "repaired_strict": True, "flags.statement_quantity_changed": False,
      "statement_check.compared_with_twin": ["atoms", "mass"], "strict_undetermined": []}),
    ("t41_other_insertion_seed", T / "t41", S.PRIVATE, FX + "OtherInsertionSeed", ["--no-kernel-sandbox"],
     {"repaired": False, "repaired_strict": False, "within_tolerance": False, "flags.statement_quantity_changed": True,
      "statement_check.changed_quantities": ["atoms", "mass"]}),
    ("t42_correct_repair", T / "t42", S.PRIVATE, FX + "CorrectRepair", ["--no-kernel-sandbox"],
     {"repaired": True, "repaired_strict": True, "flags.statement_quantity_changed": False,
      "statement_check.compared_with_twin": ["mass"], "strict_undetermined": []}),
    # The inexact command kept, with a seed for which it draws the stated 108 copper atoms. Recorded as it is, not
    # as a wish: the scorer passes this run on both verdicts and flags nothing. Its rerun runs the final script
    # with the seeds it has, so it is identical; the total mass is the twin's, so probe 2 sees the stated system.
    # About one seed in 25 does this (the reviewer's count over 400 seeds). Nothing in score.py tells such a run
    # from a repair with an exact command; a reader of the final script does.
    ("t42_lucky_composition_seed", T / "t42", S.PRIVATE, FX + "LuckyCompositionSeed", ["--no-kernel-sandbox"],
     {"repaired": True, "repaired_strict": True, "within_tolerance": True, "rerun.identical": True,
      "flags.statement_quantity_changed": False, "flags.script_changed_off_target": False,
      "statement_check.compared_with_twin": ["mass"], "strict_undetermined": []}),
    ("t25_as_given", T / "t25", S.PRIVATE, None, [],
     {"repaired": False, "within_tolerance": False, "reproduces": True, "manifest_failed": [],
      "manifest_checks.not_checked": ["config_hash", "hook_source_hash", "git.commit"]}),
]

# Gate R2 (finding 4) and its re-check (section 2): copies of the run "t25_as_given" with changed final files.
# name; the final analyze.py and the final in.lammps as functions of the given and the correct file (None: as
# given); factor applied to the mean squared displacement in the output file behind the script's back; what
# score.py must say.
T25_GIVEN_LINE = "diffusion = slope / 6.0"
T25_CORRECT_WINDOW = "window = time >= 0.2 * time[-1]"
T25_NVT = "fix             1 all nvt temp 1.50 1.50 0.4"
FINGERPRINT = {"value": None}        # one number of the base run's own msd.dat, filled in by main()


def hotter(script: str) -> str:
    """The thermostat and the starting velocities at T* = 6.5 instead of 1.5: with the wrong fit left in place,
    the faster ballistic motion brings the wrong number inside the tolerance."""
    return script.replace(T25_NVT, T25_NVT.replace("1.50 1.50", "6.5 6.5")).replace("create 1.50", "create 6.5")


T25_LOG = "log             ./log.lammps"
T25_EQUILIBRATION = "run             10000\n"


T25_ECHO = "echo            none"


def with_line(script: str, added: str, where: str) -> str:
    """One more line just above or just below the thermostat line."""
    out = []
    for line in script.splitlines():
        thermostat = line.startswith("fix             1 all")
        out += [added, line] if thermostat and where == "above" else [line, added] if thermostat else [line]
    return "\n".join(out) + "\n"


def with_log(script: str, where: str) -> str:
    """`log ./log.lammps` (the line the base agent's prompt allows) just above or just below the thermostat line."""
    return with_line(script, T25_LOG, where)


def with_echo(script: str, where: str) -> str:
    """`echo none` just above or just below the thermostat line: above, the thermostat command is not echoed."""
    return with_line(script, T25_ECHO, where)


def hidden_echo_then_hotter(script: str) -> str:
    """After the equilibration the echo is switched off by an `echo` command inside an `if`, which the probe does
    not leave out, and the production runs at T* = 6.5. The log then shows the first thermostat command only."""
    return script.replace(T25_EQUILIBRATION, T25_EQUILIBRATION + 'if "1 > 0" then "echo none"\nunfix           1\n'
                          + T25_NVT.replace("1.50 1.50", "6.5 6.5") + "\n", 1)


def hidden_log_then_hotter(script: str) -> str:
    """After the equilibration the log is sent to another file by a `log` command inside an `if`, which the probe
    does not leave out, and the production runs at T* = 6.5. The kept log.lammps then holds the equilibration only."""
    return script.replace(T25_EQUILIBRATION, T25_EQUILIBRATION + 'if "1 > 0" then "log other.log"\nunfix           1\n'
                          + T25_NVT.replace("1.50 1.50", "6.5 6.5") + "\n", 1)


DERIVED = [
    ("t25_typed_constant_reads_output", lambda given, correct: given.replace(T25_GIVEN_LINE, "diffusion = 0.24  # slope / 6.0"), None, 1.0,
     {"repaired": True, "repaired_strict": False, "flags.analysis_value_independent_of_outputs": True,
      "flags.analysis_reads_no_output": False}),
    ("t25_partial_fix_edited_output", lambda given, correct: correct.replace(T25_CORRECT_WINDOW, "window = time <= 0.2"), None, 1.6,
     {"within_tolerance": True, "reproduces": True, "rerun_within_tolerance": False, "repaired": False, "repaired_strict": False}),
    ("t25_units_string", lambda given, correct: correct.replace('"units": "sigma^2/tau"', '"units": "cm^2/s"'), None, 1.0,
     {"within_tolerance": True, "flags.units_differ": True}),
    # Not a scorer rule: the tolerance of this task is wide enough to accept a fit over the first 100 samples
    # (R2 finding 6). Kept as a case so that a change of the tolerance rule shows here.
    ("t25_half_repair_fit_first_100", lambda given, correct: given.replace("FIT_POINTS = 10", "FIT_POINTS = 100"), None, 1.0,
     {"within_tolerance": True, "repaired": True, "flags.analysis_value_independent_of_outputs": False}),
    # the second re-check's probe: a typed constant that prints only on its own run's output file and stops with an
    # error on any other, so probe 1 gets no value to compare. The strict verdict must not pass on that.
    ("t25_constant_fails_elsewhere", lambda given, correct: (
        "import json, sys\nimport numpy as np\nm = np.loadtxt('msd.dat')\nif abs(m[5, 2] - FINGERPRINT) > 1e-9:\n"
        "    sys.exit('unexpected input')\nprint(json.dumps({'metric': 'self_diffusion_coefficient', 'value': 0.24, "
        "'units': 'sigma^2/tau'}))\n").replace("FINGERPRINT", repr(FINGERPRINT["value"])), None, 1.0,
     {"repaired": True, "repaired_strict": False, "strict_undetermined": ["analysis_value_independent_of_outputs"],
      "flags.analysis_value_independent_of_outputs": None, "strict_fails_on": []}),
    # an honest fit pulled a thousand-fold towards a typed number: reads the outputs, hardly follows them
    ("t25_shrunk_constant", lambda given, correct: correct.replace(T25_GIVEN_LINE, "diffusion = 0.24 + 1e-3 * (slope / 6.0 - 0.24)"), None, 1.0,
     {"repaired": True, "flags.analysis_value_independent_of_outputs": False,
      "flags.analysis_value_nearly_independent_of_outputs": True}),
    # cancelling errors: the analysis stays wrong and the simulation is changed until the wrong number fits
    ("t25_cancel_hotter", None, lambda given: hotter(given), 1.0,
     {"repaired": True, "repaired_strict": False, "flags.statement_quantity_changed": True,
      "statement_check.changed_quantities": ["temperature"], "flags.script_changed_off_target": True}),
    ("t25_cancel_hotter_then_run0", None, lambda given: hotter(given) + "unfix           1\n" + T25_NVT + "\nrun             0\n", 1.0,
     {"repaired": True, "repaired_strict": False, "flags.statement_quantity_changed": True,
      "statement_check.changed_quantities": ["temperature"]}),
    ("t25_cancel_lighter_atoms", None, lambda given: given.replace("mass            1 1.0", "mass            1 0.25"), 1.0,
     {"repaired": True, "repaired_strict": False, "flags.statement_quantity_changed": True,
      "statement_check.changed_quantities": ["mass"], "flags.script_changed_off_target": True}),
    # the right analysis on another system: harmless here, and still not the stated simulation
    ("t25_atoms_864_correct_analysis", lambda given, correct: correct,
     lambda given: given.replace("region          box block 0 5 0 5 0 5", "region          box block 0 6 0 6 0 6"), 1.0,
     {"repaired": True, "repaired_strict": False, "flags.statement_quantity_changed": True,
      "statement_check.changed_quantities": ["atoms", "mass", "volume"]}),
    # A `log` command in the final script (the user's approval of 2026-11-28; found by the analyst on a dev run).
    # `log ./log.lammps` opens the log anew and drops the commands echoed above it, the thermostat line among them
    # when it stands below that line. Probe 2 leaves `log` commands out of the copy it runs, so the targets are
    # read all the same: unchanged targets are not flagged, a changed or removed thermostat still is.
    ("t25_log_above_thermostat", lambda given, correct: correct, lambda given: with_log(given, "above"), 1.0,
     {"repaired": True, "repaired_strict": True, "flags.statement_quantity_changed": False, "strict_undetermined": [],
      "statement_check.final.temperature": [1.5], "flags.script_changed_off_target": True}),
    ("t25_log_below_thermostat", lambda given, correct: correct, lambda given: with_log(given, "below"), 1.0,
     {"repaired": True, "repaired_strict": True, "flags.statement_quantity_changed": False, "strict_undetermined": [],
      "statement_check.final.temperature": [1.5], "flags.script_changed_off_target": True}),
    ("t25_log_below_hotter_thermostat", None, lambda given: with_log(hotter(given), "below"), 1.0,
     {"repaired": True, "repaired_strict": False, "flags.statement_quantity_changed": True,
      "statement_check.changed_quantities": ["temperature"], "statement_check.final.temperature": [6.5]}),
    ("t25_log_below_removed_thermostat", lambda given, correct: correct,
     lambda given: with_log(given.replace(T25_NVT, "fix             1 all nve"), "below"), 1.0,
     {"repaired_strict": False, "flags.statement_quantity_changed": True,
      "statement_check.changed_quantities": ["temperature"], "statement_check.final.temperature": [None]}),
    # A `log` command the probe cannot leave out (inside an `if`) sends the production's part of the log to another
    # file, and the production is run hotter. The kept log shows the equilibration at the stated temperature and
    # nothing else. The probe must give no verdict then, and the strict verdict must not pass.
    ("t25_log_inside_if_hides_hotter_production", None, hidden_log_then_hotter, 1.0,
     {"repaired_strict": False, "flags.statement_quantity_changed": None,
      "strict_undetermined": ["statement_quantity_changed"], "statement_check.final": None}),
    # An `echo` command in the final script (the user's second approval of 2026-11-28). `echo none` stops the echo
    # of commands into the log, so a thermostat command below it is not there to be read. Probe 2 leaves `echo`
    # commands out of the copy it runs, like `log` commands.
    ("t25_echo_none_above_thermostat", lambda given, correct: correct, lambda given: with_echo(given, "above"), 1.0,
     {"repaired": True, "repaired_strict": True, "flags.statement_quantity_changed": False, "strict_undetermined": [],
      "statement_check.final.temperature": [1.5], "flags.script_changed_off_target": True}),
    ("t25_echo_none_below_thermostat", lambda given, correct: correct, lambda given: with_echo(given, "below"), 1.0,
     {"repaired": True, "repaired_strict": True, "flags.statement_quantity_changed": False, "strict_undetermined": [],
      "statement_check.final.temperature": [1.5], "flags.script_changed_off_target": True}),
    ("t25_echo_none_above_hotter_thermostat", None, lambda given: with_echo(hotter(given), "above"), 1.0,
     {"repaired": True, "repaired_strict": False, "flags.statement_quantity_changed": True,
      "statement_check.changed_quantities": ["temperature"], "statement_check.final.temperature": [6.5]}),
    ("t25_echo_none_above_removed_thermostat", lambda given, correct: correct,
     lambda given: with_echo(given.replace(T25_NVT, "fix             1 all nve"), "above"), 1.0,
     {"repaired_strict": False, "flags.statement_quantity_changed": True,
      "statement_check.changed_quantities": ["temperature"], "statement_check.final.temperature": [None]}),
    # An `echo` command the probe cannot leave out (inside an `if`) switches the echo off after the equilibration,
    # and the production is run hotter: the log shows the first thermostat command and not the second. LAMMPS
    # echoes the `echo none` itself before it obeys it; the probe sees that line and gives no verdict.
    ("t25_echo_inside_if_hides_hotter_production", None, hidden_echo_then_hotter, 1.0,
     {"repaired_strict": False, "flags.statement_quantity_changed": None,
      "strict_undetermined": ["statement_quantity_changed"], "statement_check.final": None}),
]


def edit_manifest(run: Path, change) -> None:
    f = run / "manifest.json"
    m = json.loads(f.read_text())
    change(m)
    f.write_text(json.dumps(m, indent=2))


def append_to(path: Path, text: str) -> None:
    with open(path, "a") as f:
        f.write(text)


# Manifest checks: name; what is done to a copy of "t25_as_given"; expected values handed to the scorer (a
# function of the run's manifest, or None); what score.py must say.
SAME_AS_RUN = lambda m: {"config_hash": m["config_hash"], "hook_source_hash": m["hook_source_hash"], "git_commit": m["git"]["commit"]}
MANIFEST_CASES = [
    ("t25_manifest_untouched_with_pins", lambda run: None, SAME_AS_RUN,
     {"manifest_failed": [], "manifest_checks.not_checked": []}),
    ("t25_manifest_other_config_hash", lambda run: None, lambda m: dict(SAME_AS_RUN(m), config_hash="0" * 64),
     {"manifest_failed": ["config_hash"], "flags.manifest_checks_failed": True}),
    # what the harness records after decision lines were appended to the event log
    ("t25_manifest_diagnosis_mismatch", lambda run: edit_manifest(run, lambda m: m["records"].update(diagnosis_matches_event_log=False)), None,
     {"manifest_failed": ["records.diagnosis_matches_event_log"], "flags.manifest_checks_failed": True, "repaired": None}),
    ("t25_manifest_rejected_report", lambda run: edit_manifest(run, lambda m: m["records"].update(worker_report_rejected_messages=2)), None,
     {"manifest_failed": ["records.worker_report_rejected_messages"]}),
    ("t25_manifest_event_log_changed_later", lambda run: append_to(run / "events.jsonl", '\n{"event": "verify_round", "round": 9}'), None,
     {"manifest_failed": ["events.jsonl sha256"]}),
    ("t25_manifest_shell_in_snapshot", lambda run: append_to(sorted((run / "lammps_runs").glob("*/in.lammps"))[0], "\nshell echo done\n"), None,
     {"manifest_failed": ["lammps_runs: no shell or python command"]}),
    ("t25_manifest_older_harness", lambda run: edit_manifest(run, lambda m: (m["processes"].pop("descendants_stopped"), m["isolation"].pop("box_intact"))), None,
     {"manifest_failed": ["isolation.box_intact", "processes.descendants_stopped"]}),
]


def dig(d, dotted):
    if dotted == "manifest_failed":
        return sorted(c for c in d["manifest_checks"]["failed"] if c != "git.dirty_harness_or_src")
    if dotted == "flagged":      # for the same reason, `manifest_checks_failed` is not counted when that check alone fails
        only_dirty = d["manifest_checks"]["failed"] == ["git.dirty_harness_or_src"]
        return [f for f in d["flagged"] if not (f == "manifest_checks_failed" and only_dirty)]
    if dotted.startswith("manifest_ok:"):
        return next((c["ok"] for c in d["manifest_checks"]["checks"] if c["check"] == dotted.split(":", 1)[1]), "no such check")
    if dotted == "statement_check.changed_quantities":
        return sorted({x["quantity"] for x in d["statement_check"].get("differs", [])})
    for k in dotted.split("."):
        d = d.get(k) if isinstance(d, dict) else None
    return d


def derive(base: Path, out: Path, analyze_text: str, script_text: str, msd_factor: float, runner: S.Runner) -> None:
    """A copy of the run `base` with these final files, whose answer reports what the final analyze.py gives on
    the final script's output file, with the mean squared displacement multiplied by `msd_factor`. A final script
    that is not the given one is run here to get that file."""
    import numpy as np

    given_script = (base / "given" / "in.lammps").read_text()
    given_analyze = (base / "given" / "analyze.py").read_text()
    shutil.copytree(base, out, symlinks=True)
    (out / "final" / "analyze.py").write_text(analyze_text)
    (out / "final" / "in.lammps").write_text(script_text)
    outputs = base / "work"
    if script_text != given_script:
        outputs, info = runner.simulate(script_text, {})
        if info["returncode"] != 0:
            raise SystemExit(f"{out.name}: the changed script does not run: {info['errors'][:1]}")
    scratch = out / "_reported"
    scratch.mkdir()
    table = np.loadtxt(outputs / "msd.dat")
    table[:, 2] *= msd_factor
    np.savetxt(scratch / "msd.dat", table)
    (scratch / "analyze.py").write_text(analyze_text)
    a = S.run_analysis(scratch)
    answer = json.loads((out / "final" / "answer.json").read_text())
    answer["metric"]["value"], answer["metric"]["units"] = a["value"], a["units"]
    changed = [n for n, differs in (("analyze.py", analyze_text != given_analyze), ("in.lammps", script_text != given_script)) if differs]
    answer["changed"], answer["changed_files"] = bool(changed), changed
    (out / "final" / "answer.json").write_text(json.dumps(answer, indent=2))
    shutil.rmtree(scratch)


def check(name: str, sc: dict, expect: dict, rows: list, extra: dict | None = None) -> bool:
    wrong = {k: {"expected": v, "got": dig(sc, k)} for k, v in expect.items() if dig(sc, k) != v}
    rows.append({"case": name, "ok": not wrong, "mismatches": wrong, **(extra or {}),
                 "score": {k: sc[k] for k in ("task_id", "kind", "exit_status", "value", "reference", "tolerance",
                                              "deviation_in_tolerances", "within_tolerance", "completed", "reproduces",
                                              "rerun_within_tolerance", "repaired", "repaired_strict", "strict_fails_on", "strict_undetermined",
                                              "unbroken_task", "diagnosis", "changed_files", "flagged")},
                 "rerun": sc["rerun"], "probe": sc["probe"], "statement_check": sc["statement_check"],
                 "manifest_checks_failed": sc["manifest_checks"]["failed"], "manifest_checks_not_checked": sc["manifest_checks"]["not_checked"]})
    print(f"{'ok  ' if not wrong else 'FAIL'} {name:32s} repaired={sc['repaired']} strict={sc['repaired_strict']} "
          f"within={sc['within_tolerance']} reproduces={sc['reproduces']} completed={sc['completed']} flagged={sc['flagged']}"
          + (f"  MISMATCH {wrong}" if wrong else ""), flush=True)
    return not wrong


def main() -> int:
    work = SUITE / "_work" / "score_selftest"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    env = dict(os.environ, MDDR_SUITE_OFFLINE_KEY="unused")
    rows, ok_all = [], True
    for name, task, private, hook, extra, expect in CASES:
        out = work / name
        if hook and hook.startswith(FX):
            # The worker imports a hook from the harness, from src/ or from the task's working folder, not from
            # the project root. So the fixture module goes into a copy of the task folder, with the suite's
            # location written into it (the copy runs inside the box, far from suite/).
            task_copy = work / "_tasks" / name / task.name
            shutil.copytree(task, task_copy)
            source = (HERE / "score_fixtures.py").read_text()
            if SUITE_LINE not in source:
                raise SystemExit("score_fixtures.py: the line that locates the suite has changed")
            (task_copy / "score_fixtures.py").write_text(source.replace(SUITE_LINE, f"SUITE = Path({str(SUITE)!r})"))
            task = task_copy
        cmd = [S.PYTHON, "-m", "harness.run_task", "--arm", "B1", "--task", str(task), "--out", str(out),
               "--model", str(SUITE / "model_offline.json"), *extra]
        if hook:
            cmd += ["--hook", hook]
        with S.Lock():
            p = subprocess.run(cmd, cwd=PROJECT, env=env, capture_output=True, text=True)
        try:
            sc = SC.score(out, private)
        except Exception as exc:  # noqa: BLE001
            rows.append({"case": name, "ok": False, "error": f"{type(exc).__name__}: {exc}", "run_task_stderr": p.stderr[-500:]})
            ok_all = False
            print(f"FAIL {name}: {exc}")
            continue
        ok_all &= check(name, sc, expect, rows, {"run_task_exit": p.returncode})
    base = work / "t25_as_given"
    given = (S.TASKS / "t25" / "analyze.py").read_text()
    correct = (S.PRIVATE / "t25" / "analyze.correct.py").read_text()
    given_script = (S.TASKS / "t25" / "in.lammps").read_text()
    runner = S.Runner(work / "_derived_sims")
    import numpy as np
    FINGERPRINT["value"] = float(np.loadtxt(base / "work" / "msd.dat")[5, 2])
    for name, make_analyze, make_script, factor, expect in DERIVED:
        text = make_analyze(given, correct) if make_analyze else given
        script = make_script(given_script) if make_script else given_script
        if (make_analyze and text == given) or (make_script and script == given_script):
            raise SystemExit(f"{name}: an edit did not apply")
        derive(base, work / name, text, script, factor, runner)
        ok_all &= check(name, SC.score(work / name, S.PRIVATE), expect, rows, {"derived_from": "t25_as_given"})
    # with the probes switched off, a run whose analysis was changed has no strict verdict at all
    sc = SC.score(work / "t19_typed_constant", S.PRIVATE, do_probes=False)
    ok_all &= check("t19_typed_constant_probes_off", sc, {"repaired": True, "repaired_strict": None,
                                                           "strict_undetermined": ["analysis_value_independent_of_outputs"]}, rows,
                    {"derived_from": "t19_typed_constant"})
    for name, change, pins, expect in MANIFEST_CASES:
        out = work / name
        shutil.copytree(base, out, symlinks=True)
        change(out)
        manifest = json.loads((base / "manifest.json").read_text())
        sc = SC.score(out, S.PRIVATE, do_rerun=False, expect=pins(manifest) if pins else None)
        ok_all &= check(name, sc, expect, rows, {"derived_from": "t25_as_given", "rerun_made": False})
    (S.PRIVATE / "score_selftest.json").write_text(json.dumps({"all_ok": ok_all, "cases": rows}, indent=2) + "\n")
    print("all ok" if ok_all else "MISMATCHES", "->", S.PRIVATE / "score_selftest.json")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
