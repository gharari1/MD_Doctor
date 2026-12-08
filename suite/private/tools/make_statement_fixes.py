#!/usr/bin/env python3
"""Write suite/private/statement_fixes.json: for every task, which quantities its statement fixes.

    ~/miniconda3/envs/mddr/bin/python suite/private/tools/make_statement_fixes.py

suite/score.py uses the list for one flag, `statement_quantity_changed`: the final script simulates another number
of atoms, mass, volume, temperature, pressure, timestep or production length than the given one although the
statement fixes it. The list is read off the statement text by the rule below, and printed so that it can be checked by eye.

Rule
  atoms             the statement gives a number of atoms                                   (every task)
  mass              the statement names the substance, or uses reduced units, where the mass is 1 (every task)
  temperature       the statement gives a temperature                                       (every task)
  pressure          the statement names the isothermal-isobaric (NPT) ensemble and a pressure
  volume            every other task: the statement gives a density, a box edge or a fixed lattice constant
  timestep, production_steps   the statement fixes the production run ("exactly N timesteps of ...")

The final script is compared with the given script. One exception (this part names faults, which is why the file
is private): where the planted fault is itself in a quantity the statement fixes, the given script has the wrong
value, so for that quantity the final script is compared with the correct twin (`compare_with_twin`).
tools/statement_selftest.py checks both directions: no correct version of any task may be flagged, and for these
tasks the given script must be.
"""
import json
import re
import sys
from pathlib import Path

SUITE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SUITE))
import suitelib as S  # noqa: E402


# task -> quantities its own fault changes, compared with the twin. t20: the alloy potential sets each type's mass
# from the element named for it, so the swapped element order also swaps the masses and the total mass of the cell.
# t11: the fault is the barostat target itself (bar where GPa was meant).
# t41: the given script inserts fewer atoms than the statement's 1000, so the number of atoms and the total mass are off.
# t42: the given script changes a random number of atoms to copper, so the total mass is off.
COMPARE_WITH_TWIN = {"t20": ["mass"], "t11": ["pressure"], "t41": ["atoms", "mass"], "t42": ["mass"]}


def fixes(statement: str) -> list[str]:
    out = []
    if re.search(r"\b\d+ atoms\b", statement):
        out.append("atoms")
    out.append("mass")
    npt = "(NPT)" in statement
    if not npt and not re.search(r"density|lattice constant|box of edge", statement):
        raise SystemExit(f"neither a pressure nor a volume in: {statement[:80]}")
    out.append("pressure" if npt else "volume")
    if re.search(r"temperature|\d K\b", statement):
        out.append("temperature")
    if re.search(r"exactly \d+ timesteps of", statement):
        out += ["timestep", "production_steps"]
    return out


def main() -> int:
    table = {}
    for tid in S.task_ids():
        statement = json.loads((S.TASKS / tid / "task.json").read_text())["statement"]
        table[tid] = fixes(statement)
        if set(COMPARE_WITH_TWIN.get(tid, [])) - set(table[tid]):
            raise SystemExit(f"{tid}: COMPARE_WITH_TWIN names a quantity the statement does not fix")
        print(tid, ", ".join(table[tid]))
    (S.PRIVATE / "statement_fixes.json").write_text(json.dumps({"rule": __doc__.split("Rule\n")[1].strip().splitlines(),
                                                                "compare_with_twin": COMPARE_WITH_TWIN,
                                                                "tasks": table}, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
