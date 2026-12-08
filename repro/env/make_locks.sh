#!/bin/bash
# Solve the Linux conda environments once per architecture and write the explicit locks the Dockerfile installs.
#
#     bash repro/env/make_locks.sh              # both architectures (arm64 natively on Apple silicon; amd64 emulated)
#     bash repro/env/make_locks.sh arm64        # one
#
# The request is env/environment.yml's (python 3.12, LAMMPS 22 Jul 2025 with Open MPI, pip) with the versions our Mac
# lock (env/conda-osx-arm64.lock) resolved to pinned, so the Linux environment has the same versions with Linux
# builds: python 3.12.16, lammps 2025.07.22 (cpu, py312, mpi_openmpi), openmpi 5.0.11, numpy 2.5.5, mpi4py 4.1.2.
# The pip packages are not solved here: the Dockerfile installs env/requirements.lock (our Mac's pip lock, exact
# versions) with --no-deps, then runs pip check; a pin with no Linux wheel would stop the build and go into
# repro/env/requirements-linux.lock with the reason.
#
# Writes repro/env/conda-linux-64.lock and/or repro/env/conda-linux-aarch64.lock (explicit, with md5). Needs Docker
# and the network; about 5 minutes per architecture (more under emulation). Run it only when the pins change.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
image=$(sed -n 's/^ARG MICROMAMBA_IMAGE=//p' "$here/../Dockerfile")
[ -n "$image" ] || { echo "make_locks: no MICROMAMBA_IMAGE in repro/Dockerfile" >&2; exit 1; }
specs='python=3.12.16 "lammps=2025.07.22=cpu_py312*mpi_openmpi*" openmpi=5.0.11 numpy=2.5.5 mpi4py=4.1.2 pip'
archs=("$@"); [ ${#archs[@]} -eq 0 ] && archs=(arm64 amd64)
for arch in "${archs[@]}"; do
    case $arch in
        arm64) name=linux-aarch64 ;;
        amd64) name=linux-64 ;;
        *) echo "make_locks: architecture arm64 or amd64, not $arch" >&2; exit 2 ;;
    esac
    echo "make_locks: solving for linux/$arch with $image"
    docker run --rm --platform "linux/$arch" "$image" bash -c "
        set -e
        micromamba create -y -q -n lock -c conda-forge --override-channels $specs >/dev/null
        micromamba env export -n lock --explicit --md5" > "$here/conda-$name.lock.tmp"
    grep -q '^@EXPLICIT' "$here/conda-$name.lock.tmp" || { echo "make_locks: no explicit lock came back for $arch" >&2; exit 1; }
    for p in python-3.12.16 lammps-2025.07.22 openmpi-5.0.11 numpy-2.5.5 mpi4py-4.1.2; do
        grep -q "/$p-" "$here/conda-$name.lock.tmp" || { echo "make_locks: $p missing from the $arch solve" >&2; exit 1; }
    done
    { echo "# repro/env/conda-$name.lock: written by repro/env/make_locks.sh on $(date -u +%Y-%m-%d) with $image"
      echo "# request: $specs (env/environment.yml, versions pinned to env/conda-osx-arm64.lock)"
      cat "$here/conda-$name.lock.tmp"; } > "$here/conda-$name.lock"
    rm -f "$here/conda-$name.lock.tmp"
    echo "make_locks: wrote repro/env/conda-$name.lock ($(grep -c '^https' "$here/conda-$name.lock") packages)"
done
