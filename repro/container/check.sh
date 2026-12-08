#!/bin/bash
# The kit's check level, part 1 (no model, no network): LAMMPS on this machine.
#
#     check.sh <out folder> [task ...]          (inside the image, run by entrypoint.sh check)
#
# 1. LAMMPS smoke, as env/smoke/run_smoke.sh does it on our Mac (that script finds LAMMPS through conda; this copy
#    takes the image's prefix): LAMMPS's own melt example on 1 and 4 MPI processes against the developers' reference
#    logs (every thermo value within 1e-4 * max(1, |ref|)), the Cu_u3.eam cohesive energy -3.54 +- 0.005 eV/atom and
#    a Cu-Ni eam/alloy run, and the pair styles the suite needs.
#    On Linux aarch64 the developers' melt logs cannot match, and that check is reported, not failed: in.melt draws
#    velocities with `loop geom`, which seeds each atom's generator from a hash of its coordinate bytes read through
#    plain char (RanPark::reset), and plain char is unsigned on Linux aarch64 but signed on x86-64 and Apple arm64.
#    Positions are bit-identical and every velocity differs (measured 2026-12-03). Check 1b holds everywhere: the same
#    melt with `loop all` (no coordinate hash) against our Mac's logs (repro/reference/smoke/), which this image
#    matched exactly on 1 and 4 processes.
# 2. suite/validate.py on a few tasks (default: dev tasks t40, t28, t36, the quickest broken, control and broken),
#    with suite/private mounted read-only: the given scripts run, a broken task misses its reference by at least
#    2 tolerances in every seed, a control is inside, the correct twin is inside in every held-out seed and its
#    mean is the stored reference. Test 5 (the harness under the macOS sandbox) is skipped (--skip-harness), so
#    validate.py itself reports the tasks as not passing overall; check_summary.py reads tests 1-4 and 6.
# Writes <out>/smoke.log, <out>/validation.json and <out>/check.json; exit 0 when everything read passes.
set -uo pipefail
out=${1:?usage: check.sh <out folder> [task ...]}; shift
tasks=("$@"); [ ${#tasks[@]} -eq 0 ] && tasks=(t40 t28 t36)
P=${MDDR_PROJECT:-/opt/mddr/project}
prefix=$(python -c 'import sys; print(sys.prefix)')
lmp=$prefix/bin/lmp mpirun=$prefix/bin/mpirun py=$prefix/bin/python
src=$P/env/lammps-src
smoke=$P/env/smoke
mkdir -p "$out"
work=$(mktemp -d)
fail=0
{
echo "LAMMPS: $("$lmp" -h | head -2 | tail -1)"
echo "MPI: $("$mpirun" --version 2>/dev/null | head -1)"
echo "CPU: $(uname -m), $(nproc) processors"
for np in 1 4; do
    d=$work/melt_np$np; mkdir -p "$d"; cp "$src/examples/melt/in.melt" "$d/"
    (cd "$d" && "$mpirun" -np $np "$lmp" -in in.melt -log log.lammps > screen.out 2>&1)
    rc=$?
    echo "check 1: melt on $np process(es): exit $rc"
    if [ $rc = 0 ] && "$py" "$smoke/compare_thermo.py" "$d/log.lammps" "$src/examples/melt/log.8Apr21.melt.g++.$np" --rtol 1e-4; then
        echo "  PASS"
    elif [ $rc = 0 ] && [ "$(uname -s)" = Linux ] && [ "$(uname -m)" = aarch64 ]; then
        echo "  NOT COMPARABLE on Linux aarch64 (loop geom hashes coordinates through unsigned char here); check 1b decides"
    else
        echo "  FAIL"; fail=1
    fi
done
for np in 1 4; do
    d=$work/melt_all_np$np; mkdir -p "$d"; sed 's/loop geom/loop all/' "$src/examples/melt/in.melt" > "$d/in.melt"
    (cd "$d" && "$mpirun" -np $np "$lmp" -in in.melt -log log.lammps > screen.out 2>&1)
    rc=$?
    echo "check 1b: melt with loop all on $np process(es), against our Mac's log: exit $rc"
    if [ $rc != 0 ] || ! "$py" "$smoke/compare_thermo.py" "$d/log.lammps" "/opt/mddr/repro/reference/smoke/log.melt_loop_all.mac.$np" --rtol 1e-4; then
        echo "  FAIL"; fail=1
    else
        echo "  PASS"
    fi
done
d=$work/eam; mkdir -p "$d"; cp "$smoke/in.eam_check" "$d/"
(cd "$d" && LAMMPS_POTENTIALS=$src/potentials "$mpirun" -np 1 "$lmp" -in in.eam_check -log log.lammps > screen.out 2>&1)
rc=$?
epa=$(sed -n 's/^MDDR_CHECK cu_u3_pe_per_atom //p' "$d/log.lammps" | tail -1)
alloy=$(grep -c '^MDDR_CHECK cuni_alloy_ran 1' "$d/log.lammps")
echo "check 2: EAM: exit $rc, Cu_u3.eam energy per atom ${epa:-none} eV (reference -3.54, tolerance 0.005), Cu-Ni eam/alloy ran: $alloy"
if [ $rc = 0 ] && [ "$alloy" = 1 ] && "$py" -c "import sys; sys.exit(0 if abs(float('${epa:-nan}') + 3.54) <= 0.005 else 1)"; then
    echo "  PASS"
else
    echo "  FAIL"; fail=1
fi
styles=$("$lmp" -h | awk '/^\* Pair styles:/{on=1; next} /^\* /{on=0} on' | tr -s ' \t' '\n')
missing=
for s in lj/cut lj/cut/coul/cut eam eam/alloy eam/fs; do grep -qx "$s" <<< "$styles" || missing="$missing $s"; done
echo "check 3: pair styles lj/cut, eam, eam/alloy, eam/fs compiled in:${missing:+ MISSING$missing}"
if [ -z "$missing" ]; then echo "  PASS"; else echo "  FAIL"; fail=1; fi
[ $fail = 0 ] && echo "smoke: ALL PASS" || echo "smoke: FAILED"
} 2>&1 | tee "$out/smoke.log"
smoke_ok=0; grep -q '^smoke: ALL PASS' "$out/smoke.log" && smoke_ok=1

targs=(); for t in "${tasks[@]}"; do targs+=(--task "$t"); done
echo "validate: ${tasks[*]} (suite/validate.py --skip-harness; a few minutes per task)"
(cd "$P" && "$py" suite/validate.py "${targs[@]}" --skip-harness --work "$work/validate" --report "$out/validation.json") \
    > "$out/validation.log" 2>&1
"$py" "$(dirname "$0")/check_summary.py" --out "$out" --smoke-ok "$smoke_ok"
rc=$?
rm -rf "$work"
exit $rc
