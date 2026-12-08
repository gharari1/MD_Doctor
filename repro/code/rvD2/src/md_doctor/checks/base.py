"""What a check is, and the material every check works from."""
from __future__ import annotations

import dataclasses
import functools
from pathlib import Path
from typing import Callable

import numpy as np

from .. import diagnostics, lammps_log, lammps_script, outputs, probe, properties

PASS, FAIL, ABSTAIN = "pass", "fail", "abstain"


@dataclasses.dataclass(frozen=True)
class Series:
    """A scalar time series that bears on the reported value."""

    label: str                  # for the finding: where it is and what it is
    values: np.ndarray
    role: str                   # "analysed": analyze.py averages it. "proxy": a thermodynamic column over the same time
    file: str | None = None
    first_row: int = 0          # rows of the file before this one are not used by the analysis


@dataclasses.dataclass(frozen=True)
class Material:
    """One successful run, as the checks see it. Built from the hook context and nothing else."""

    statement: str
    metric_name: str
    metric_units: str
    script_text: str
    script: lammps_script.Script
    analysis_source: str
    log_text: str
    log: lammps_log.Log
    analysis: dict
    workdir: Path
    given_dir: Path | None = None
    use_probe: bool = True      # False: never run analyze.py on copies (the checks then assume it uses every row)
    # The diagnostic LAMMPS run (diagnostics.py). run_extra(script_text, label) makes one run and returns
    # {"returncode", "dir", "refused"}; in a hook it is ctx.run_extra_lammps and counts against the run budget.
    run_extra: Callable | None = None
    diagnostic_allowed: bool = False      # whether a run and the time for it are left for a diagnostic this round
    known_diagnostics: dict = dataclasses.field(default_factory=dict)   # script key -> results of earlier rounds
    carried: dict = dataclasses.field(default_factory=dict)   # results of an earlier script that a check accepted then
                                                              # and that the correction made since does not put in
                                                              # question, e.g. {"mobility": {...}}

    @classmethod
    def from_context(cls, ctx) -> "Material":
        script_text, log_text = ctx.script, ctx.log_text
        return cls(statement=ctx.statement, metric_name=ctx.metric_name, metric_units=ctx.metric_units,
                   script_text=script_text, script=lammps_script.parse(script_text),
                   analysis_source=ctx.analysis_source or "", log_text=log_text, log=lammps_log.parse(log_text),
                   analysis=dict(ctx.analysis or {}), workdir=Path(ctx.workdir), given_dir=Path(ctx.given_dir))

    # -- derived, each computed once ---------------------------------------------------------------------------------
    @functools.cached_property
    def kind(self) -> str | None:
        return properties.kind_of(self.metric_name, self.statement)

    @functools.cached_property
    def fixes(self) -> list[outputs.AveragingFix]:
        return outputs.averaging_fixes(self.script)

    @functools.cached_property
    def analysed_names(self) -> list[str]:
        given = self.given_dir if self.given_dir is not None else self.workdir / "__none__"
        return [p.name for p in outputs.analysed_files(self.workdir, given, self.analysis_source)]

    @functools.cached_property
    def tables(self) -> dict[str, outputs.Table]:
        """Every table the run wrote that analyze.py names or an averaging fix writes."""
        names = set(self.analysed_names) | {f.file for f in self.fixes if f.file}
        out = {}
        for name in sorted(names):
            if name == "log.lammps":
                continue
            t = outputs.read_table(self.workdir / name)
            if t is not None:
                out[name] = t
        return out

    @functools.cached_property
    def _probes(self) -> dict:
        return {}

    @functools.cached_property
    def _diag(self) -> dict:
        return {}

    def diagnose(self, want: set[str]) -> dict:
        """What the diagnostic run measured for this script: {"mobility": {...}, "energy": {...}}, with only the
        parts that are known. Makes the run when something wanted is missing, a run is allowed and none was made
        yet for this material; a later call asks for nothing new. D1 calls it once with everything the checks
        want, so one run serves them all."""
        k = diagnostics.key(self.script_text)
        have = dict(self.known_diagnostics.get(k) or {})
        have.update(self._diag.get("result") or {})
        missing = {w for w in want if w not in have}
        if missing and not self._diag.get("tried") and self.diagnostic_allowed and self.run_extra is not None:
            self._diag["tried"] = True
            text = diagnostics.instrument(self.script, missing)
            if text is not None:
                r = self.run_extra(text, "diagnostic")
                self._diag.update(ran=True, returncode=r.get("returncode"), wanted=sorted(missing))
                if r.get("returncode") == 0 and not r.get("refused"):
                    got = diagnostics.read(Path(r["dir"]), missing)
                    self._diag.setdefault("result", {}).update(got)
                    have.update(got)
        return have

    def probe(self, name: str) -> probe.FileProbe | None:
        if not self.use_probe or self.analysis.get("status") != "ok":
            return None
        if name not in self._probes:
            self._probes[name] = probe.probe_file(self.workdir, name, self.analysis.get("value"))
        return self._probes[name]

    @functools.cached_property
    def production_block(self) -> lammps_log.ThermoBlock | None:
        return properties._production_block(self.script, self.log)

    def fix_for(self, file: str) -> outputs.AveragingFix | None:
        return next((f for f in self.fixes if f.file == file), None)

    @functools.cached_property
    def analysed_means(self) -> list[Series]:
        """The series analyze.py averages: for each table it reads, the columns its value responds to, from the
        first row it responds to, provided it responds to every later stretch with the same sign (a mean, not a
        fit). Cumulative quantities (a running average, a mean squared displacement) are left out: they are not
        meant to be stationary. Without the probe, every value column of a one-row-per-time table is taken."""
        out = []
        msd_ids = {c.args[0] for c in self.script.find("compute") if len(c.args) >= 3 and "msd" in c.args[2]}
        for name in self.analysed_names:
            t = self.tables.get(name)
            if t is None or t.kind != "rows" or t.nrows < 2:
                continue
            fx = self.fix_for(name)
            if fx is not None and fx.ave != "one":
                continue
            cumulative = {j + 1 for j, v in enumerate(fx.values) if any(v.startswith(f"c_{i}") for i in msd_ids)} if fx else set()
            pr = self.probe(name)
            if pr is not None and pr.segment_response:
                first = pr.first_used_row()
                used = [r for r in pr.segment_response if abs(r) > probe.SENSITIVE]
                if first is None or not used or min(used) * max(used) <= 0:
                    continue                                  # not used, or weights of both signs: a fit, not a mean
                cols = [c for c in pr.columns_used if c != 0]
            elif pr is None and self.use_probe and self.analysis.get("status") == "ok":
                continue                                      # the probe could not run: do not guess
            else:
                first, cols = 0, list(range(1, t.ncols))
            for c in cols:
                if c in cumulative or c >= t.ncols:
                    continue
                label = f"column {c + 1}" + (f" ({fx.values[c - 1]})" if fx and c - 1 < len(fx.values) else "") + f" of {name}"
                out.append(Series(label, t.data[first:, c], "analysed", name, first))
        return out

    @functools.cached_property
    def proxies(self) -> list[Series]:
        """Thermodynamic columns of the production run that show whether the system was still relaxing: the
        potential energy, and the volume when it changes."""
        b = self.production_block
        if b is None or b.kind != "run" or b.rows < 2:
            return []
        out = []
        for name in ("PotEng", "E_pair", "Volume", "Density"):
            col = b.column(name)
            if col is None or float(np.ptp(col)) == 0.0:
                continue
            if name == "E_pair" and b.column("PotEng") is not None:
                continue
            if name == "Density" and b.column("Volume") is not None:
                continue
            out.append(Series(f"the {name} column of the production run in the log", col, "proxy"))
        return out


@dataclasses.dataclass(frozen=True)
class CheckResult:
    check: str                      # the check's name
    verdict: str                    # PASS, FAIL or ABSTAIN
    summary: str                    # one sentence a person can read
    evidence: dict = dataclasses.field(default_factory=dict)     # the numbers behind the verdict (JSON-serialisable)
    fault_family: str | None = None  # set when the verdict is FAIL
    suggestion: str = ""            # what to change, in words, when the verdict is FAIL
    needs_rerun: bool = True        # whether the preferred correction needs a new LAMMPS run
    analysis_fix: bool = False      # whether a change to analyze.py alone can also resolve it
    analysis_only: bool = False     # True when the files analyze.py reads were shown to hold the right data, so the
                                    # correction must be in analyze.py and in.lammps must stay as it is
    symptom: bool = False           # True when the finding only measures that something is off and names no setting:
                                    # another finding's cause may fully explain it

    def public(self) -> dict:
        return dataclasses.asdict(self)


class Check:
    """A check looks at one run and returns a CheckResult. `recheck_script` looks at a proposed corrected script,
    before any run is spent on it, and returns the reasons it cannot resolve this check's finding (empty when it
    can, or when the check has no opinion about scripts)."""

    name = "check"
    group = "other"                 # statement, log, equilibration, sampling or extraction

    def run(self, material: Material, targets: dict) -> CheckResult:
        raise NotImplementedError

    def recheck_script(self, script: lammps_script.Script, targets: dict, finding: CheckResult) -> list[str]:
        return []

    def wants(self, material: Material, targets: dict) -> set[str]:
        """What this check needs from the diagnostic run ("mobility", "energy"), if anything. Most need nothing."""
        return set()

    def abstain(self, why: str, **evidence) -> CheckResult:
        return CheckResult(self.name, ABSTAIN, why, evidence)

    def passed(self, why: str, **evidence) -> CheckResult:
        return CheckResult(self.name, PASS, why, evidence)
