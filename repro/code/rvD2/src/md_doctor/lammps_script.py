"""A reader for LAMMPS input scripts: enough structure for the checks, no more.

It splits a script into commands (continuation lines joined, comments removed), substitutes the variables it can
evaluate, and cuts the script into run segments, each with the fixes, timestep and thermo interval that were in
force when the segment started. It does not execute anything.

What it does not understand it says: `Script.control_flow` is True when the script uses loops, jumps, conditionals
or includes, and a check that depends on the order of commands should then abstain.
"""
from __future__ import annotations

import ast
import dataclasses
import math
import operator
import re

CONTROL_FLOW = {"jump", "label", "next", "if", "include", "loop"}
ACCELERATOR_SUFFIXES = ("/omp", "/kk", "/gpu", "/intel", "/opt", "/kk/host", "/kk/device")

# units styles in which temperature is in kelvin; in "lj" it is reduced (epsilon / kB)
KELVIN_UNITS = {"real", "metal", "si", "cgs", "electron", "micro", "nano"}


@dataclasses.dataclass(frozen=True)
class Command:
    line: int                 # 1-based number of the first physical line
    name: str
    args: tuple[str, ...]     # after variable substitution, where a variable could be evaluated
    raw_args: tuple[str, ...]  # as written
    text: str                 # the logical line as written, without its comment


@dataclasses.dataclass(frozen=True)
class Thermostat:
    fix_id: str
    style: str
    group: str
    t_start: float | None     # None when the value is not a number the reader can evaluate
    t_stop: float | None
    command: Command

    @property
    def is_ramp(self) -> bool:
        return self.t_start is not None and self.t_stop is not None and not _close(self.t_start, self.t_stop)


@dataclasses.dataclass(frozen=True)
class Segment:
    """One `run` or `minimize` command and the state it started from."""

    index: int                        # 0-based among all run and minimize commands
    kind: str                         # "run" or "minimize"
    steps: int | None                 # run length, when it is a number
    command: Command
    fixes: dict[str, Command]         # fix id -> command, for every fix defined and not yet removed
    timestep: float | None            # None: never set (the units style's default applies)
    thermo_every: int | None

    @property
    def thermostats(self) -> list[Thermostat]:
        return [t for t in (thermostat_of(c) for c in self.fixes.values()) if t is not None]


@dataclasses.dataclass(frozen=True)
class Script:
    text: str
    commands: tuple[Command, ...]
    segments: tuple[Segment, ...]
    units: str                        # "lj" is the LAMMPS default
    variables: dict[str, str]
    control_flow: bool

    @property
    def temperature_units(self) -> str:
        return "K" if self.units in KELVIN_UNITS else "reduced"

    def production_segment(self) -> Segment | None:
        """The last `run` with a positive (or unevaluated) number of steps: where the reported data come from in
        the usual equilibrate-then-produce layout."""
        for seg in reversed(self.segments):
            if seg.kind == "run" and (seg.steps is None or seg.steps > 0):
                return seg
        return None

    def find(self, name: str) -> list[Command]:
        return [c for c in self.commands if c.name == name]


def _close(a: float, b: float, rel: float = 1e-9) -> bool:
    return abs(a - b) <= rel * max(abs(a), abs(b), 1e-300)


def strip_suffix(style: str) -> str:
    for suf in sorted(ACCELERATOR_SUFFIXES, key=len, reverse=True):
        if style.endswith(suf):
            return style[: -len(suf)]
    return style


# -- lines and tokens --------------------------------------------------------------------------------------------
def _strip_comment(line: str) -> str:
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#":
            return line[:i]
    return line


def logical_lines(text: str) -> list[tuple[int, str]]:
    """(first line number, text) for each command, with `&` continuations joined and comments removed."""
    out, buf, start = [], "", None
    for no, raw in enumerate(text.splitlines(), 1):
        line = _strip_comment(raw).rstrip()
        if start is None:
            start = no
        if line.endswith("&"):
            buf += line[:-1] + " "
            continue
        buf += line
        if buf.strip():
            out.append((start, buf.strip()))
        buf, start = "", None
    if buf.strip():
        out.append((start or 1, buf.strip()))
    return out


_TOKEN = re.compile(r'"""(.*?)"""|"([^"]*)"|\'([^\']*)\'|(\S+)', re.S)


def tokenize(line: str) -> list[str]:
    return [next(g for g in m.groups() if g is not None) for m in _TOKEN.finditer(line)]


# -- variables ---------------------------------------------------------------------------------------------------
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {"sqrt": math.sqrt, "exp": math.exp, "ln": math.log, "log": math.log10, "abs": abs, "floor": math.floor,
          "ceil": math.ceil, "round": round}
_CONSTS = {"PI": math.pi}


def evaluate(expr: str, variables: dict[str, str], depth: int = 0) -> float | None:
    """The value of an equal-style expression made of numbers, + - * / ^, parentheses, a few functions and other
    variables (v_name). None when it uses anything else (thermo keywords, computes, atom properties)."""
    if depth > 20:
        return None
    try:
        tree = ast.parse(expr.strip().replace("^", "**"), mode="eval")
    except SyntaxError:
        return None

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.operand))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and not node.keywords:
            return float(_FUNCS[node.func.id](*[ev(a) for a in node.args]))
        if isinstance(node, ast.Name):
            if node.id in _CONSTS:
                return _CONSTS[node.id]
            if node.id.startswith("v_") and node.id[2:] in variables:
                inner = evaluate(variables[node.id[2:]], variables, depth + 1)
                if inner is not None:
                    return inner
        raise ValueError("not a plain number")

    try:
        value = ev(tree)
    except (ValueError, TypeError, ZeroDivisionError, OverflowError):
        return None
    return value if isinstance(value, float) and math.isfinite(value) else None


def _format(value: float) -> str:
    return str(int(value)) if value == int(value) and abs(value) < 1e15 else repr(value)


_SUBST = re.compile(r"\$\{(\w+)\}|\$\(([^()]*(?:\([^()]*\)[^()]*)*)\)|\$([A-Za-z])")


def substitute(token: str, variables: dict[str, str], text_variables: frozenset | set = frozenset()) -> str:
    """Replace ${name}, $x and $(expression) where the value can be evaluated; leave the rest as written. A
    variable named in `text_variables` (index and string styles) is replaced by its text when it is not a number."""
    def repl(m):
        name = m.group(1) or m.group(3)
        if name is not None:
            if name not in variables:
                return m.group(0)
            value = evaluate(variables[name], variables)
            if value is not None:
                return _format(value)
            return variables[name] if name in text_variables else m.group(0)
        value = evaluate(m.group(2).split(":")[0], variables)
        return _format(value) if value is not None else m.group(0)

    return _SUBST.sub(repl, token)


def number(token: str, variables: dict[str, str] | None = None) -> float | None:
    """A token as a number: a literal, or v_name / an expression the reader can evaluate."""
    try:
        return float(token)
    except ValueError:
        return evaluate(token, variables or {})


# -- thermostats -------------------------------------------------------------------------------------------------
def thermostat_of(fix: Command, variables: dict[str, str] | None = None) -> Thermostat | None:
    """The thermostat a fix command defines, if it is one. Covers the styles that set a target temperature."""
    if len(fix.args) < 3:
        return None
    fix_id, group, style = fix.args[0], fix.args[1], strip_suffix(fix.args[2])
    rest = list(fix.args[3:])
    pair = None
    head = style.split("/")[0]
    if head in ("nvt", "npt"):                          # keyword form: temp Tstart Tstop Tdamp
        if "temp" in rest and rest.index("temp") + 2 < len(rest):
            i = rest.index("temp")
            pair = (rest[i + 1], rest[i + 2])
    elif style in ("langevin", "temp/berendsen", "temp/csvr", "temp/csld") and len(rest) >= 2:
        pair = (rest[0], rest[1])
    elif style == "temp/rescale" and len(rest) >= 3:
        pair = (rest[1], rest[2])
    if pair is None:
        return None
    return Thermostat(fix_id, style, group, number(pair[0], variables), number(pair[1], variables), fix)


# -- the script --------------------------------------------------------------------------------------------------
def parse(text: str) -> Script:
    variables: dict[str, str] = {}
    text_vars: set[str] = set()
    commands: list[Command] = []
    segments: list[Segment] = []
    fixes: dict[str, Command] = {}
    units, timestep, thermo_every, control_flow = "lj", None, None, False

    for line_no, line in logical_lines(text):
        raw = tokenize(line)
        if not raw:
            continue
        name = raw[0]
        if name == "variable" and len(raw) >= 4:
            # keep the definition; the value is evaluated when it is used
            style = raw[2]
            if style == "equal":
                variables[raw[1]] = substitute(" ".join(raw[3:]), variables, text_vars)
                text_vars.discard(raw[1])
            elif style == "string" or (style in ("index", "world", "universe") and raw[1] not in variables):
                variables[raw[1]] = substitute(raw[3], variables, text_vars)
                text_vars.add(raw[1])
            elif style == "loop":
                control_flow = True
            args = tuple(raw[1:])
        else:
            args = tuple(substitute(t, variables, text_vars) for t in raw[1:])
        cmd = Command(line_no, name, args, tuple(raw[1:]), line)
        commands.append(cmd)

        if name in CONTROL_FLOW:
            control_flow = True
        elif name == "units" and args:
            units = args[0]
        elif name == "timestep" and args:
            timestep = number(args[0], variables)
        elif name == "thermo" and args:
            n = number(args[0], variables)
            thermo_every = int(n) if n is not None else None
        elif name == "fix" and len(args) >= 3:
            fixes[args[0]] = cmd
        elif name == "unfix" and args:
            fixes.pop(args[0], None)
        elif name == "clear":
            fixes, timestep, thermo_every, units = {}, None, None, "lj"
        elif name in ("run", "minimize"):
            steps = None
            if name == "run" and args:
                n = number(args[0], variables)
                steps = int(n) if n is not None else None
                if "every" in args:
                    control_flow = True                  # run N every M "commands": more than one thermo block
            segments.append(Segment(len(segments), name, steps, cmd, dict(fixes), timestep, thermo_every))

    return Script(text, tuple(commands), tuple(segments), units, variables, control_flow)


def output_files(script: Script) -> set[str]:
    """Names of the files the script writes: `file`/`append` keywords of fixes and prints, dumps, and logs."""
    names: set[str] = set()
    for c in script.commands:
        a = list(c.args)
        if c.name in ("fix", "print"):
            for key in ("file", "append"):
                for i, tok in enumerate(a[:-1]):
                    if tok == key:
                        names.add(a[i + 1])
        elif c.name == "dump" and len(a) >= 5:
            names.add(a[4])
        elif c.name in ("log", "write_data", "write_restart", "write_dump") and a:
            names.add(a[-1] if c.name == "write_dump" and len(a) >= 3 else a[0])
    return {n for n in names if n and not n.startswith("$")}
