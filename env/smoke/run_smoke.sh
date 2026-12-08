#!/bin/bash
# LAMMPS smoke test for the mddr environment.
#
#     bash env/smoke/run_smoke.sh
#
# Check 1 (the documented reference): LAMMPS's own example examples/melt/in.melt (4000 Lennard-Jones atoms, 250 steps
#   of NVE), run on 1 and on 4 MPI processes, compared with the reference logs the LAMMPS developers ship beside it
#   (log.8Apr21.melt.g++.1 and .4). Every thermo value (Temp, E_pair, E_mol, TotEng, Press) at every printed step
#   (0, 50, ..., 250) must agree within 1e-4 * max(1, |reference|). On this Mac the agreement is exact to the 8
#   printed digits; the tolerance leaves room for another compiler or MPI.
# Check 2: the EAM pair styles and shipped potential files (in.eam_check): fcc Cu with Cu_u3.eam must give the
#   potential's fitted cohesive energy, -3.54 eV/atom, within 0.005 eV, and a Cu-Ni eam/alloy run must complete.
# Check 3: the pair styles the suite needs are compiled in.
#
# Needs env/create_env.sh and env/fetch_lammps_files.sh to have run. Output goes to env/_scratch/smoke/ (not
# committed). Exit status 0 when everything passes.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
env_dir=$(dirname "$here")
prefix=$(conda run -n "${MDDR_ENV:-mddr}" python -c 'import sys; print(sys.prefix)' 2>/dev/null) || prefix=$HOME/miniconda3/envs/${MDDR_ENV:-mddr}
lmp=$prefix/bin/lmp mpirun=$prefix/bin/mpirun py=$prefix/bin/python
src=$env_dir/lammps-src
[ -x "$lmp" ] && [ -x "$mpirun" ] || { echo "smoke: no lmp/mpirun in $prefix/bin; run env/create_env.sh" >&2; exit 1; }
[ -f "$src/examples/melt/in.melt" ] || { echo "smoke: no $src/examples/melt; run env/fetch_lammps_files.sh" >&2; exit 1; }
out=$env_dir/_scratch/smoke; rm -rf "$out"; mkdir -p "$out"
fail=0

echo "LAMMPS: $("$lmp" -h | head -2 | tail -1)"
for np in 1 4; do
    d=$out/melt_np$np; mkdir -p "$d"; cp "$src/examples/melt/in.melt" "$d/"
    (cd "$d" && "$mpirun" -np $np "$lmp" -in in.melt -log log.lammps > screen.out 2>&1)
    rc=$?
    echo "check 1: melt on $np process(es): exit $rc"
    if [ $rc != 0 ] || ! "$py" "$here/compare_thermo.py" "$d/log.lammps" "$src/examples/melt/log.8Apr21.melt.g++.$np" --rtol 1e-4; then
        echo "  FAIL"; fail=1
    else
        echo "  PASS"
    fi
done

d=$out/eam; mkdir -p "$d"; cp "$here/in.eam_check" "$d/"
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
exit $fail
