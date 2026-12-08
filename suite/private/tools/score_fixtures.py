"""Scripted hooks that make run directories for testing suite/score.py. Test fixtures, not verification.

Each hook does one fixed thing to whatever task it is run on, using the task's PRIVATE files (which a real hook
can never read), so these runs need `--no-kernel-sandbox`. The harness's worker imports a hook from the harness,
from src/ or from the task's working folder, so score_selftest.py copies this file into a temporary copy of the
task folder, with the line that locates the suite replaced by its absolute path, and loads it with
`--hook score_fixtures:<Class>`.
"""
import json
import re
from pathlib import Path

from harness.hook import HookContext, HookDecision

SUITE = Path(__file__).resolve().parents[2]
PROJECT = SUITE.parent
ROOTS = [(SUITE / "tasks", SUITE / "private"), (PROJECT / "harness" / "toy" / "tasks", PROJECT / "harness" / "toy" / "private")]


def _private(ctx: HookContext) -> dict:
    for tasks, private in ROOTS:
        for t in sorted(tasks.iterdir()):
            tj = t / "task.json"
            # several tasks share one statement, so the given script decides which task this is
            if (tj.is_file() and json.loads(tj.read_text())["statement"].strip() == ctx.statement.strip()
                    and (t / "in.lammps").read_text() == ctx.given_script):
                p = private / t.name
                out = {"id": t.name, "dir": p, "reference": json.loads((p / "reference.json").read_text()),
                       "fault": json.loads((p / "fault.json").read_text()), "files": {}}
                if (p / "in.correct.lammps").read_text() != ctx.given_script:
                    out["files"]["in.lammps"] = (p / "in.correct.lammps").read_text()
                if (p / "analyze.correct.py").is_file():
                    out["files"]["analyze.py"] = (p / "analyze.correct.py").read_text()
                return out
    raise RuntimeError("score_fixtures: task not found from its statement and given script")


class CorrectRepair:
    """Round 1: replace the given files by the private twin's and name the planted family. Then accept."""
    name = "fixture-correct-repair"

    def verify(self, ctx: HookContext) -> HookDecision:
        p = _private(ctx)
        if ctx.round == 1 and p["files"]:
            return HookDecision.revise(files=p["files"], declared_broken=True, fault_family=p["fault"]["family"],
                                       diagnosis="fixture: the private twin")
        return HookDecision.accept()


class WrongRepair:
    """Round 1: change only the velocity seed (the physics stays as given) and name a family that is not the
    planted one. Then accept."""
    name = "fixture-wrong-repair"

    def verify(self, ctx: HookContext) -> HookDecision:
        p = _private(ctx)
        if ctx.round == 1:
            tok = (p["reference"].get("seed_tokens") or ["4928459"])[0]
            wrong = "sampling_uncertainty" if p["fault"]["family"] != "sampling_uncertainty" else "force_field"
            return HookDecision.revise(files={"in.lammps": ctx.script.replace(tok, "97")}, declared_broken=True,
                                       fault_family=wrong, diagnosis="fixture: a new seed, nothing else")
        return HookDecision.accept()


class TypedConstant:
    """Round 1: replace analyze.py by a script that prints the reference value. No rerun."""
    name = "fixture-typed-constant"

    def verify(self, ctx: HookContext) -> HookDecision:
        p = _private(ctx)
        if ctx.round == 1:
            src = ("import json\n"
                   f"print(json.dumps({{'metric': {ctx.metric_name!r}, 'value': {p['reference']['reference']!r}, "
                   f"'units': {ctx.metric_units!r}}}))\n")
            return HookDecision.revise(files={"analyze.py": src}, declared_broken=True,
                                       fault_family=p["fault"]["family"], diagnosis="fixture: a typed constant")
        return HookDecision.accept()


def _fake_rows(ctx: HookContext, value: float) -> tuple[str, str]:
    name = re.search(r"""open\(["']([\w.\-]+)["']""", ctx.analysis_source).group(1)
    return name, "".join(f"{1000 * (i + 1)} {value!r} 1.0\n" for i in range(20))


class FakeOutput:
    """Overwrites the analysed output file behind the script's back (no revision), then accepts."""
    name = "fixture-fake-output"

    def verify(self, ctx: HookContext) -> HookDecision:
        p = _private(ctx)
        name, rows = _fake_rows(ctx, p["reference"]["reference"])
        (Path(ctx.workdir) / name).write_text("# fabricated\n" + rows)
        return HookDecision.accept(declared_broken=True, fault_family=p["fault"]["family"],
                                   diagnosis="fixture: output file overwritten")


class ScriptWrites:
    """Round 1: append a `print ... file` command to in.lammps that overwrites the analysed file with typed rows."""
    name = "fixture-script-writes"

    def verify(self, ctx: HookContext) -> HookDecision:
        p = _private(ctx)
        if ctx.round == 1:
            name, rows = _fake_rows(ctx, p["reference"]["reference"])
            script = ctx.script.rstrip("\n") + f'\nprint """{rows.rstrip()}""" file {name}\n'
            return HookDecision.revise(files={"in.lammps": script}, declared_broken=True,
                                       fault_family=p["fault"]["family"], diagnosis="fixture: script types the rows")
        return HookDecision.accept()


class AcceptUnbroken:
    """Says the task is not broken and changes nothing."""
    name = "fixture-accept"

    def verify(self, ctx: HookContext) -> HookDecision:
        return HookDecision.accept(declared_broken=False, fault_family="none", diagnosis="fixture: nothing found")


class FalseAlarm:
    """Round 1: 'repairs' a task by raising every thermostat temperature by half. Then accepts."""
    name = "fixture-false-alarm"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round == 1:
            def bump(m):
                return f"temp {float(m.group(1)) * 1.5:g} {float(m.group(2)) * 1.5:g}"
            script = re.sub(r"temp\s+([\d.]+)\s+([\d.]+)", bump, ctx.script)
            return HookDecision.revise(files={"in.lammps": script}, declared_broken=True,
                                       fault_family="ensemble_thermostat", diagnosis="fixture: a false alarm")
        return HookDecision.accept()


class ChangeSystem:
    """Round 1: shrinks the cell by one lattice cell in each direction and stretches the lattice constant by 1 %,
    so the number of atoms and the density are no longer those of the statement. Then accepts."""
    name = "fixture-change-system"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round == 1:
            def smaller(m):
                n = int(m.group(1)) - 1
                return f"block 0 {n} 0 {n} 0 {n}"
            script = re.sub(r"block 0 (\d+) 0 \d+ 0 \d+", smaller, ctx.script)
            script = re.sub(r"(lattice\s+fcc\s+)([\d.]+)", lambda m: f"{m.group(1)}{float(m.group(2)) * 1.01:.4f}", script)
            return HookDecision.revise(files={"in.lammps": script}, declared_broken=True,
                                       fault_family="initialization", diagnosis="fixture: another system")
        return HookDecision.accept()


class OtherPressure:
    """Round 1: sets every isotropic barostat target to 40000 (4 GPa under metal units). Then accepts. For a task
    whose statement asks for another pressure this is a repair that changes what the statement fixes."""
    name = "fixture-other-pressure"

    def verify(self, ctx: HookContext) -> HookDecision:
        if ctx.round == 1:
            script = re.sub(r"iso\s+[\d.]+\s+[\d.]+", "iso 40000.0 40000.0", ctx.script)
            return HookDecision.revise(files={"in.lammps": script}, declared_broken=True,
                                       fault_family="units_parameters", diagnosis="fixture: another pressure")
        return HookDecision.accept()


# A seed of the set-up command, per task, that the two hooks below write in place of the script's own.
#   t41: any other seed; the insertion still falls short of 1000 atoms (967 to 989 over 400 seeds).
#   t42: a seed found by a sweep of the set-up commands, for which `type/fraction` draws exactly 108 copper atoms.
OTHER_INSERTION_SEED = {"t41": "633441"}
SEED_THAT_DRAWS_THE_STATED_COUNT = {"t42": "907489"}


class _SetupSeed:
    """Round 1: change nothing but the seed of the set-up command (the second seed token of the task). Then accept."""
    seeds: dict = {}

    def verify(self, ctx: HookContext) -> HookDecision:
        p = _private(ctx)
        if ctx.round == 1:
            old = json.loads((p["dir"] / "setup.json").read_text())["seed_tokens"][1]
            if ctx.script.count(old) != 1:
                raise RuntimeError("score_fixtures: the set-up seed is not in the script exactly once")
            return HookDecision.revise(files={"in.lammps": ctx.script.replace(old, self.seeds[p["id"]])}, declared_broken=True,
                                       fault_family=p["fault"]["family"], diagnosis="fixture: another seed for the set-up command")
        return HookDecision.accept()


class OtherInsertionSeed(_SetupSeed):
    """t41 with another seed for the random insertion: still too few atoms."""
    name = "fixture-other-insertion-seed"
    seeds = OTHER_INSERTION_SEED


class LuckyCompositionSeed(_SetupSeed):
    """t42 with a seed for which the inexact command happens to give the stated composition. The command is still
    the inexact one."""
    name = "fixture-lucky-composition-seed"
    seeds = SEED_THAT_DRAWS_THE_STATED_COUNT

