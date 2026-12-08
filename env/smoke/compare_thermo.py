#!/usr/bin/env python3
"""Compare the thermodynamic output of a LAMMPS log against a reference log, value by value.

    python compare_thermo.py NEW_LOG REFERENCE_LOG [--rtol 1e-4]

Reads the first thermo table (the block that starts with a line beginning "Step" and ends at "Loop time") from each
log. Every column the two logs share is compared at every printed step. A value passes when
|new - ref| <= rtol * max(1, |ref|). Exit status 0 when all values pass.
"""
import argparse
import sys


def thermo_table(path):
    header, rows = None, []
    with open(path) as f:
        for line in f:
            parts = line.split()
            if header is None:
                if parts and parts[0] == "Step":
                    header = parts
                continue
            if line.startswith("Loop time"):
                break
            try:
                rows.append([float(x) for x in parts])
            except ValueError:
                continue  # a warning printed in the middle of the table
    if header is None or not rows:
        sys.exit(f"compare_thermo: no thermo table in {path}")
    return header, rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("new")
    ap.add_argument("ref")
    ap.add_argument("--rtol", type=float, default=1e-4)
    a = ap.parse_args()
    h_new, r_new = thermo_table(a.new)
    h_ref, r_ref = thermo_table(a.ref)
    cols = [c for c in h_ref if c in h_new]
    if len(r_new) != len(r_ref):
        sys.exit(f"compare_thermo: {len(r_new)} thermo rows, reference has {len(r_ref)}")
    worst, bad = 0.0, 0
    for new, ref in zip(r_new, r_ref):
        for c in cols:
            x, y = new[h_new.index(c)], ref[h_ref.index(c)]
            err = abs(x - y) / max(1.0, abs(y))
            worst = max(worst, err)
            if err > a.rtol:
                bad += 1
                print(f"  MISMATCH step {int(ref[0])} {c}: {x} vs reference {y}")
    last_new, last_ref = r_new[-1], r_ref[-1]
    summary = ", ".join(f"{c}={last_new[h_new.index(c)]:g} (ref {last_ref[h_ref.index(c)]:g})" for c in cols if c != "Step")
    print(f"  {len(r_ref)} steps x {len(cols)} columns compared; largest scaled difference {worst:.2e} (tolerance {a.rtol:g})")
    print(f"  last step: {summary}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
