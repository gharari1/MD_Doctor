"""Everything B2 and D1 have in common, so that the two arms differ only in what the brief says they should.

  * prompts are read from src/md_doctor/prompts/ (part of the hashed configuration);
  * one way to send a request through ctx.llm, with the same time reserve;
  * one reply layout and one parser for it: corrections are given as edits of the current files (the lines to
    replace and what replaces them), which this module applies; a whole file is still accepted;
  * one reference text on LAMMPS command syntax (prompts/lammps_syntax.txt), put into both arms' prompts;
  * one set of guards on a proposed revision (which files, well-formed, no typed results);
  * one exchange loop: ask, parse, validate, and re-ask at most once when the reply cannot be used;
  * one rendering of the raw material (log excerpt, output-file excerpts).

Nothing in this module knows any physics.
"""
from __future__ import annotations

import ast
import dataclasses
import difflib
import json
import re
import time
from pathlib import Path
from typing import Callable

from . import lammps_script

PROMPT_DIR = Path(__file__).resolve().parent / "prompts"
SCRIPT_NAME, ANALYZE_NAME = "in.lammps", "analyze.py"
REVISABLE = (SCRIPT_NAME, ANALYZE_NAME)
FAULT_FAMILIES = ("units_parameters", "force_field", "integration_stability", "ensemble_thermostat",
                  "initialization", "equilibration", "sampling_uncertainty", "analysis_extraction", "none")

# -- budget (the same policy in both arms) ---------------------------------------------------------------------------
MODEL_RESERVE_S = 200.0      # do not start a model request with less than this left: a request can take over a
                             # minute through the self-hosted server, and its answer still has to be applied
MAX_REASKS = 1               # re-asks per round when a reply cannot be used (bad layout, or a revision the guards refuse)
REPLY_LOG_CHARS = 20000      # how much of each reply is kept in the event log
RERUN_MARGIN = 1.5           # a revision that needs a rerun is only asked for when 1.5x the last run's time is left


def prompt(name: str, **values) -> str:
    """A prompt file with its {{placeholders}} filled in."""
    text = (PROMPT_DIR / name).read_text()
    missing = sorted(set(re.findall(r"\{\{(\w+)\}\}", text)) - set(values))
    if missing:
        raise KeyError(f"prompt {name}: no value for {missing}")
    # one pass over the template, so braces inside an inserted file are never taken for placeholders
    return re.sub(r"\{\{(\w+)\}\}", lambda m: str(values[m.group(1)]), text)


def can_ask(ctx) -> bool:
    return ctx.seconds_left > MODEL_RESERVE_S


def rerun_fits(ctx, last_run_seconds: float | None) -> bool:
    """Whether a LAMMPS rerun is allowed and likely to finish: budget left, and time for one more run like the
    last one (or the per-run limit's share when the last run's time is unknown)."""
    if not ctx.can_rerun:
        return False
    expected = last_run_seconds if last_run_seconds is not None else min(ctx.lammps_timeout_s, 120)
    return ctx.seconds_left > RERUN_MARGIN * expected + MODEL_RESERVE_S


def ask(ctx, messages: list[tuple[str, str]], purpose: str) -> str | None:
    """One model request through ctx.llm (so its tokens are counted). Returns the reply text, or None when there
    is no time left for a request or the request failed; the reason goes to the event log."""
    if not can_ask(ctx):
        ctx.log("model_request_skipped", purpose=purpose, seconds_left=round(ctx.seconds_left, 1))
        return None
    t0 = time.time()
    try:
        reply = ctx.llm.invoke([(role, text) for role, text in messages])
    except Exception as exc:  # noqa: BLE001 - a failed request is an unusable reply, not a crash of the hook
        ctx.log("model_request_failed", purpose=purpose, seconds=round(time.time() - t0, 1),
                error=f"{type(exc).__name__}: {exc}"[:300])
        return None
    content = getattr(reply, "content", reply)
    if isinstance(content, list):                       # providers that return content blocks
        content = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    text = str(content or "")
    # the reply itself is kept in the event log, so that how it was read can be audited afterwards
    ctx.log("model_request", purpose=purpose, seconds=round(time.time() - t0, 1), prompt_chars=sum(len(t) for _, t in messages),
            reply_chars=len(text), reply=text[:REPLY_LOG_CHARS])
    return text


# -- the reply layout --------------------------------------------------------------------------------------------------
@dataclasses.dataclass
class Reply:
    verdict: str | None = None            # "correct", "wrong" or None when the line is missing
    fault_family: str | None = None
    diagnosis: str = ""
    files: dict[str, str] = dataclasses.field(default_factory=dict)    # complete new text of each file the reply changes
    problems: list[str] = dataclasses.field(default_factory=list)      # edits that could not be applied, and why
    left_out: list[str] = dataclasses.field(default_factory=list)      # files whose edits the caller asked to leave out
    edits: int = 0                        # REPLACE / WITH groups applied
    raw: str = ""


_FILE_BLOCK = re.compile(r"^=== ?FILE: *(?P<name>[^\n=]+?) *===[ \t]*\n(?P<body>.*?)\n?^=== ?END FILE ?===[ \t]*$", re.S | re.M)
_FENCED = re.compile(r"(?P<name>in\.lammps|analyze\.py)[^\n]*\n```[\w.+-]*\n(?P<body>.*?)\n```", re.S)
_FENCE_WRAP = re.compile(r"\A\s*```[\w.+-]*\n(.*?)\n```\s*\Z", re.S)


# An edit block runs from its `=== EDIT: name ===` line to `=== END EDIT ===`. Models often leave the closing line
# out, above all when they give several blocks, so a block also ends where the next block begins or the reply ends.
# The same reading for both arms.
_EDIT_BLOCK = re.compile(r"^=== ?EDIT: *(?P<name>[^\n=]+?) *===[ \t]*\n(?P<body>.*?)(?=^=== ?END EDIT ?===[ \t]*$|^=== ?EDIT:|\Z)",
                         re.S | re.M)
_EDIT_GROUP = re.compile(r"^-{2,} ?REPLACE ?-{2,}[ \t]*\n(?P<old>.*?)^-{2,} ?WITH ?-{2,}[ \t]*\n(?P<new>.*?)^-{2,} ?END ?-{2,}[ \t]*$", re.S | re.M)


def _squash(line: str) -> str:
    return " ".join(line.split())


def _lines(block: str) -> list[str]:
    """The lines of one side of an edit: code-fence lines and blank lines at either end dropped."""
    lines = [ln.rstrip() for ln in block.splitlines() if not ln.strip().startswith("```")]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def apply_edit(text: str, old: str, new: str, name: str) -> tuple[str, str | None]:
    """Replace the one place in `text` where the lines of `old` stand by the lines of `new`. Lines are compared
    with runs of spaces and tabs taken as one space, so column-aligned scripts need not be copied space for
    space. Returns (new text, None), or (text unchanged, why the edit could not be applied)."""
    current, want = text.splitlines(), _lines(old)
    if not want:
        return text, f"an edit of {name} has no lines after REPLACE"
    squashed, target = [_squash(ln) for ln in current], [_squash(ln) for ln in want]
    hits = [i for i in range(len(current) - len(target) + 1) if squashed[i:i + len(target)] == target]
    if not hits:
        return text, f"the lines to replace were not found in {name} (they must be copied from the current file): `{want[0].strip()[:120]}`"
    if len(hits) > 1:
        return text, f"the lines to replace match {len(hits)} places in {name}; include a neighbouring line: `{want[0].strip()[:120]}`"
    i = hits[0]
    out = current[:i] + _lines(new) + current[i + len(target):]
    return "\n".join(out) + "\n", None


def parse_reply(text: str, current: dict[str, str] | None = None, leave_out: tuple[str, ...] = ()) -> Reply:
    """Read the shared reply layout. Tolerant of case, of markdown emphasis around the keys and of code fences;
    anything else is left out rather than guessed. Edits (=== EDIT: name === blocks, closed by === END EDIT === or
    left open) are applied to the texts in
    `current`; an edit that cannot be applied is reported in `problems` and none of that reply's files is used.
    Edits and whole files for a name in `leave_out` are skipped and the name recorded (by default nothing is)."""
    text = text or ""
    out = Reply(raw=text)
    m = re.search(r"^\W*VERDICT\W*:\W*(correct|wrong)\b", text, re.I | re.M)
    if m:
        out.verdict = m.group(1).lower()
    m = re.search(r"^\W*FAULT[_ ]FAMILY\W*:\W*([a-z_]+)", text, re.I | re.M)
    if m and m.group(1).lower() in FAULT_FAMILIES:
        out.fault_family = m.group(1).lower()
    m = re.search(r"^\W*DIAGNOSIS\W*:[ \t*]*(.*?)(?=^=== ?(?:FILE|EDIT)|^```|\Z)", text, re.I | re.M | re.S)
    if m:
        out.diagnosis = " ".join(m.group(1).split())[:1500]
    current = current or {}
    edited: dict[str, str] = {}
    for b in _EDIT_BLOCK.finditer(text):
        name = b.group("name").strip().strip("`")
        if name in leave_out:
            out.left_out.append(name)
            continue
        if name not in current:
            out.problems.append(f"{name} cannot be edited (only in.lammps and analyze.py can)")
            continue
        groups = list(_EDIT_GROUP.finditer(b.group("body")))
        if not groups:
            out.problems.append(f"the edit of {name} has no REPLACE / WITH / END group")
        for g in groups:
            new_text, why = apply_edit(edited.get(name, current[name]), g.group("old"), g.group("new"), name)
            if why:
                out.problems.append(why)
            else:
                edited[name] = new_text
                out.edits += 1
    if out.problems:
        return out
    out.files.update(edited)
    blocks = [] if edited else (list(_FILE_BLOCK.finditer(text)) or list(_FENCED.finditer(text)))
    for b in blocks:
        name = b.group("name").strip().strip("`")
        if name in leave_out:
            out.left_out.append(name)
            continue
        body = b.group("body")
        wrapped = _FENCE_WRAP.match(body)
        if wrapped:
            body = wrapped.group(1)
        out.files[name] = body.rstrip("\n") + "\n"
    return out


def parse_json_reply(text: str) -> dict | None:
    """The last JSON object in a reply (models often wrap it in a fence or add a sentence before it)."""
    text = text or ""
    decoder = json.JSONDecoder()
    found, pos = None, 0
    while True:
        start = text.find("{", pos)
        if start < 0:
            return found
        try:
            obj, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            pos = start + 1
            continue
        if isinstance(obj, dict):
            found = obj
        pos = end                                       # continue after this object, not inside it


# -- guards on a proposed revision ---------------------------------------------------------------------------------------
_READ_CALLS = {"open", "loadtxt", "genfromtxt", "read_csv", "read_table", "read_fwf", "fromfile", "read_text",
               "read_bytes", "load", "fromregex", "read"}
_NUMBER = re.compile(r"(?<![\w.$])[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?(?![\w.])")


def _analysis_problems(new: str) -> list[str]:
    try:
        tree = ast.parse(new)
    except SyntaxError as e:
        return [f"analyze.py is not valid Python (line {e.lineno}: {e.msg})"]
    out = []
    calls = {(n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", ""))
             for n in ast.walk(tree) if isinstance(n, ast.Call)}
    if not calls & _READ_CALLS:
        out.append("analyze.py does not read any file, so its result cannot come from the simulation")
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                while isinstance(v, ast.UnaryOp):           # -5.1 is a sign applied to a constant
                    v = v.operand
                if (isinstance(k, ast.Constant) and k.value == "value" and isinstance(v, ast.Constant)
                        and isinstance(v.value, (int, float)) and not isinstance(v.value, bool)):
                    out.append("analyze.py reports a typed number as its value; the value must be computed from "
                               "the simulation's output")
    if '"metric"' not in new and "'metric'" not in new:
        out.append("analyze.py no longer prints the JSON object with the keys metric, value and units")
    return out


def _script_problems(new: str, current: str, analysis_source: str) -> list[str]:
    out = []
    script = lammps_script.parse(new)
    before = lammps_script.parse(current)
    if not script.segments:
        out.append("in.lammps has no run or minimize command")
    had = {c.name for c in before.commands}
    for c in script.commands:
        if c.name in ("shell", "python") and c.name not in had:
            out.append(f"in.lammps uses the `{c.name}` command, which the given script did not")
        if c.name == "print" or (c.name == "fix" and len(c.raw_args) >= 3 and c.raw_args[2] == "print"):
            body = " ".join(c.raw_args)
            if ("file" in c.raw_args or "append" in c.raw_args) and "$" not in body and "v_" not in body and _NUMBER.search(
                    " ".join(a for a in c.raw_args if a not in ("file", "append", "screen", "universe"))):
                out.append(f"in.lammps line {c.line} prints typed numbers into a file; output must come from the simulation")
    # the output files that analyze.py reads must still be written
    reads = {name for name in lammps_script.output_files(before) if name in analysis_source}
    missing = sorted(reads - lammps_script.output_files(script))
    if missing:
        out.append("in.lammps no longer writes " + ", ".join(missing) + ", which analyze.py reads")
    return out


def numeric_literals(text: str) -> set[str]:
    return set(_NUMBER.findall(text))


def check_revision(files: dict[str, str], *, script: str, analysis_source: str, rerun_allowed: bool) -> tuple[dict[str, str], list[str]]:
    """Apply the guards to a proposed revision. Returns (the files that may be written, the problems found).

    The same for both arms: only in.lammps and analyze.py can change; a file identical to the current one is not a
    change; in.lammps cannot change when no rerun is possible; analyze.py must be valid Python that reads a file,
    reports no typed constant and keeps the reporting line; in.lammps must still run something, keep the output
    files analyze.py reads, and must not write typed numbers into a file or start a shell or Python.
    """
    current = {SCRIPT_NAME: script, ANALYZE_NAME: analysis_source}
    ok, problems = {}, []
    for name, text in files.items():
        if name not in REVISABLE:
            problems.append(f"{name} cannot be changed (only in.lammps and analyze.py can)")
            continue
        if not text.strip():
            problems.append(f"{name} is empty")
            continue
        if text.strip() == current[name].strip():
            continue                                    # not a change
        ok[name] = text
    new_analysis = ok.get(ANALYZE_NAME, analysis_source)
    if ANALYZE_NAME in ok:
        problems += _analysis_problems(ok[ANALYZE_NAME])
    if SCRIPT_NAME in ok:
        if not rerun_allowed:
            problems.append("in.lammps cannot be changed now: no LAMMPS run is left (only analyze.py can change)")
        problems += _script_problems(ok[SCRIPT_NAME], script, new_analysis)
    return ok, problems


def syntax_reference() -> str:
    """General reference text on the LAMMPS commands these tasks use (prompts/lammps_syntax.txt). The same text
    goes into B2's review prompt and D1's repair prompt."""
    return (PROMPT_DIR / "lammps_syntax.txt").read_text().rstrip()


def crash_fix_note(ctx) -> str:
    """What both arms are told when the run they are looking at did not run their own last revision: the revised
    script stopped LAMMPS and the agent's crash-fix step rewrote it. From the harness's context, not from a check."""
    if not getattr(ctx, "script_from_crash_fix", False):
        return ""
    error = ""
    for run in reversed(getattr(ctx, "run_history", ())):
        if run.returncode not in (0, None):
            m = re.search(r"^ERROR[^\n]*", (run.stdout or "") + "\n" + (run.stderr or ""), re.M)
            error = f" LAMMPS had stopped with: {m.group(0)[:200]}" if m else ""
            break
    return (f"The last correction made LAMMPS stop with an error, and an automatic crash fix then rewrote in.lammps "
            f"{ctx.crash_fixes_since_revision} time(s) until it ran. The in.lammps shown above is that rewrite, not the "
            f"correction as it was written.{error}")


def diff(old: str, new: str, name: str) -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), f"{name} (before)", f"{name} (after)", n=1))[:6000]


# -- the exchange: ask, parse, validate, re-ask once ----------------------------------------------------------------------
@dataclasses.dataclass
class Exchange:
    reply: Reply | None                 # the last reply that could be parsed (None: no reply at all)
    files: dict[str, str]               # the revision that passed the guards and validators (may be empty)
    problems: list[str]                 # why the last reply's revision was not usable (empty when it was)
    requests: int                       # model requests made


def exchange(ctx, system: str, user: str, *, purpose: str, script: str, analysis_source: str, rerun_allowed: bool,
             needs_verdict: bool, extra_validator: Callable[[dict[str, str]], list[str]] | None = None,
             leave_out: tuple[str, ...] = ()) -> Exchange:
    """Ask for a review or a correction and return a revision that passed the guards.

    A reply is unusable when it has no verdict line (if one is needed), when it says "wrong" (or is a correction)
    and carries no file that differs from the current ones, or when its files fail the guards or the caller's
    validator. An unusable reply is answered once with the reasons (MAX_REASKS), in the same conversation.
    """
    messages = [("system", system), ("human", user)]
    last, files, problems, requests = None, {}, [], 0
    for attempt in range(1 + MAX_REASKS):
        text = ask(ctx, messages, purpose if attempt == 0 else purpose + "_reask")
        if text is None:
            break
        requests += 1
        last = parse_reply(text, {SCRIPT_NAME: script, ANALYZE_NAME: analysis_source}, leave_out)
        files, problems = {}, []
        if needs_verdict and last.verdict is None:
            problems.append("the reply has no line `VERDICT: correct` or `VERDICT: wrong`")
        elif needs_verdict and last.verdict == "correct":
            return Exchange(last, {}, [], requests)
        elif last.problems:
            problems = list(last.problems)
        else:
            files, problems = check_revision(last.files, script=script, analysis_source=analysis_source,
                                             rerun_allowed=rerun_allowed)
            if not files and not problems:
                problems.append("the reply gives no edit that changes a file" if text.strip() else "the reply is empty")
            if files and not problems and extra_validator is not None:
                problems += extra_validator(files)
        if not problems:
            return Exchange(last, files, [], requests)
        ctx.log("reply_unusable", purpose=purpose, attempt=attempt + 1, problems=problems)
        messages += [("ai", text), ("human", prompt("reask.txt", problems="\n".join(f"- {p}" for p in problems)))]
    return Exchange(last, {}, problems or ["no reply from the model"], requests)


# -- raw material, rendered for a prompt -----------------------------------------------------------------------------------
LOG_ROWS_KEPT = 12           # rows kept at each end of a long thermodynamic table
LOG_MAX_CHARS = 30000
FILE_HEAD, FILE_TAIL, FILES_MAX = 15, 5, 12


def _is_number_row(line: str) -> bool:
    parts = line.split()
    if len(parts) < 2:
        return False
    try:
        [float(p) for p in parts]
        return True
    except ValueError:
        return False


def log_excerpt(log_text: str) -> str:
    """The log with long runs of numeric rows shortened to their first and last rows. Every other line is kept."""
    out, run = [], []

    def flush():
        if len(run) > 2 * LOG_ROWS_KEPT + 5:
            out.extend(run[:LOG_ROWS_KEPT])
            out.append(f"   ... ({len(run) - 2 * LOG_ROWS_KEPT} rows not shown) ...")
            out.extend(run[-LOG_ROWS_KEPT:])
        else:
            out.extend(run)
        run.clear()

    for line in log_text.splitlines():
        if _is_number_row(line):
            run.append(line)
        else:
            flush()
            out.append(line)
    flush()
    text = "\n".join(out)
    if len(text) > LOG_MAX_CHARS:
        half = LOG_MAX_CHARS // 2
        text = text[:half] + f"\n... ({len(text) - LOG_MAX_CHARS} characters not shown) ...\n" + text[-half:]
    return text


def output_files_excerpt(workdir: Path, given_dir: Path) -> str:
    """The first and last lines of each text file the run wrote (files that were not given and are not the log)."""
    given = {p.name for p in Path(given_dir).iterdir()} if Path(given_dir).is_dir() else set()
    skip = given | {"log.lammps", SCRIPT_NAME, ANALYZE_NAME, "graph_store.sqlite"}
    parts = []
    for p in sorted(Path(workdir).iterdir()):
        if not p.is_file() or p.name in skip or p.name.startswith("."):
            continue
        if len(parts) >= FILES_MAX:
            parts.append("(more files not shown)")
            break
        try:
            with open(p, "rb") as f:
                head_bytes = f.read(4096)
            head_bytes.decode("utf-8")
            lines = p.read_text(errors="replace").splitlines() if p.stat().st_size < 20_000_000 else None
        except (UnicodeDecodeError, OSError):
            parts.append(f"--- {p.name} ({p.stat().st_size} bytes, not text)")
            continue
        if lines is None:
            parts.append(f"--- {p.name} ({p.stat().st_size} bytes, too large to show)")
        elif len(lines) <= FILE_HEAD + FILE_TAIL + 2:
            parts.append(f"--- {p.name} ({len(lines)} lines)\n" + "\n".join(ln[:300] for ln in lines))
        else:
            parts.append(f"--- {p.name} ({len(lines)} lines; first {FILE_HEAD} and last {FILE_TAIL} shown)\n"
                         + "\n".join(ln[:300] for ln in lines[:FILE_HEAD]) + "\n   ...\n"
                         + "\n".join(ln[:300] for ln in lines[-FILE_TAIL:]))
    return "\n".join(parts) if parts else "(the run wrote no other files)"


def analysis_report(analysis: dict) -> str:
    a = analysis or {}
    lines = [f"status: {a.get('status')}"]
    if a.get("status") == "ok":
        lines.append(f"value: {a.get('value')!r} {a.get('units') or ''}".rstrip())
        if a.get("extra"):
            lines.append(f"other keys printed: {json.dumps(a['extra'], default=str)[:800]}")
    else:
        if a.get("stdout_tail"):
            lines.append("stdout (end):\n" + str(a["stdout_tail"])[-1200:])
        if a.get("stderr_tail"):
            lines.append("stderr (end):\n" + str(a["stderr_tail"])[-1200:])
    return "\n".join(lines)


def last_run_seconds(log_text: str) -> float | None:
    m = re.search(r"^Total wall time:\s*(\d+):(\d+):(\d+)", log_text or "", re.M)
    return float(int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))) if m else None
