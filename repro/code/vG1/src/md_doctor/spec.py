"""D1 only: read from the task statement the conditions the simulation is supposed to be run at.

One model request per task. The model sees the statement and the metric, and nothing else: not the script, not
the log. What the script does must never colour what the statement is taken to ask for. The answer is kept in the
decision's evidence, so later rounds reuse it without another request.
"""
from __future__ import annotations

import math

from . import shared

ENSEMBLES = ("NVE", "NVT", "NPT", "NPH", "minimization", "unspecified")
TEMPERATURE_UNITS = ("K", "reduced")


# Ways a reply may write what the reader asks for in a fixed vocabulary. A reply that says "Kelvin" for "K" or
# "nvt" for "NVT" has read the statement correctly; without these it would be dropped and the check that needs
# the value would abstain. (vG1)
_TEMPERATURE_UNITS = {"k": "K", "kelvin": "K", "kelvins": "K", "°k": "K", "reduced": "reduced", "lj": "reduced",
                      "reduced units": "reduced", "lj units": "reduced", "lennard-jones units": "reduced",
                      "dimensionless": "reduced", "t*": "reduced", "epsilon/kb": "reduced", "epsilon/k_b": "reduced",
                      "ε/kb": "reduced"}
_PHASES = {"liquid": "liquid", "fluid": "liquid", "dense fluid": "liquid", "melt": "liquid", "molten": "liquid",
           "solid": "solid", "crystal": "solid", "crystalline": "solid", "crystalline solid": "solid", "gas": "gas",
           "vapor": "gas", "vapour": "gas"}
_ENSEMBLE_WORDS = (("NPT", ("npt", "isothermal-isobaric", "isobaric-isothermal")), ("NPH", ("nph", "isenthalpic")),
                   ("NVT", ("nvt", "canonical")), ("NVE", ("nve", "microcanonical")),
                   ("minimization", ("minimization", "minimisation", "static")))


def _number(value):
    """A finite number from a number or from text that is one ("0.9", "864"); None otherwise."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            value = float(value.strip().replace(",", ""))
        except ValueError:
            return None
    return float(value) if isinstance(value, (int, float)) and math.isfinite(value) else None


def _quantity(obj, allowed_units) -> dict:
    """{"value": number or None, "units": str or None}, with anything malformed turned into None."""
    if not isinstance(obj, dict):
        return {"value": None, "units": None}
    value, units = _number(obj.get("value")), obj.get("units")
    if allowed_units is not None:
        units = _TEMPERATURE_UNITS.get(units.strip().lower()) if isinstance(units, str) else None
        if units not in allowed_units:
            units = None
    return {"value": value, "units": units if isinstance(units, str) else None}


def _flag(value):
    if isinstance(value, str) and value.strip().lower() in ("true", "yes", "false", "no"):
        return value.strip().lower() in ("true", "yes")
    return value if isinstance(value, bool) else None


def _ensemble(value) -> str:
    if value in ENSEMBLES:
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        words = text.replace("(", " ").replace(")", " ").replace(",", " ").split()
        for name, names in _ENSEMBLE_WORDS:
            if name == "NVT" and "microcanonical" in text:
                continue                                    # "microcanonical" holds the word "canonical"
            if any(w in words or (len(w) > 4 and w in text) for w in names):
                return name
    return "unspecified"


def normalise(obj: dict) -> dict:
    n_atoms = _number(obj.get("n_atoms"))
    phase = obj.get("phase")
    return {
        "ensemble": _ensemble(obj.get("ensemble")),
        "temperature": _quantity(obj.get("temperature"), TEMPERATURE_UNITS),
        "pressure": _quantity(obj.get("pressure"), None),
        "density": _quantity(obj.get("density"), None),
        "n_atoms": int(n_atoms) if n_atoms is not None and n_atoms > 0 else None,
        "timestep": _quantity(obj.get("timestep"), None),
        "cutoff": _quantity(obj.get("cutoff"), None),
        "tail_correction": _flag(obj.get("tail_correction")),
        "shifted": _flag(obj.get("shifted")),
        "phase": _PHASES.get(phase.strip().lower()) if isinstance(phase, str) else None,
    }


def previous_targets(ctx) -> dict | None:
    for d in reversed(ctx.previous):
        t = (d.evidence or {}).get("targets")
        if isinstance(t, dict):
            return t
    return None


def read_targets(ctx) -> tuple[dict | None, int]:
    """(targets, model requests made). None when the model gave no usable answer."""
    kept = previous_targets(ctx)
    if kept is not None:
        return kept, 0
    system = shared.prompt("d1_spec_system.txt")
    user = shared.prompt("d1_spec_user.txt", statement=ctx.statement, metric_name=ctx.metric_name,
                         metric_units=ctx.metric_units or "(none given)")
    messages = [("system", system), ("human", user)]
    requests = 0
    for attempt in range(1 + shared.MAX_REASKS):
        text = shared.ask(ctx, messages, "d1_spec" if attempt == 0 else "d1_spec_reask")
        if text is None:
            return None, requests
        requests += 1
        obj = shared.parse_json_reply(text)
        if obj is not None:
            return normalise(obj), requests
        messages += [("ai", text), ("human", shared.prompt("reask.txt", problems="- the reply is not a JSON object"))]
    return None, requests
