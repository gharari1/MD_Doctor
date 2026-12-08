# syntax=docker/dockerfile:1
# The MD Doctor reproduction image (repro/README.md). Built by `bash repro/mddr.sh build`, which first stages the
# build context in repro/_build/ (repro/stage.sh: the committed harness, suite tasks and scorer, the RV arms, both src trees,
# and repro/; never suite/private, harness/toy/private, runs/ or any key). One image serves the forwarder, the
# runner and the scorer containers; it is built for the machine's own architecture (linux/amd64 or linux/arm64).
# Two project roots share one harness, suite and arms and differ only in src/: /opt/mddr/project (71c4cee06, vG1) for
# B0, Full LLM check (RVLC) and MD Doctor (RVG1); /opt/mddr/project-d2 (1f39d7254) for MD Doctor 2 (RVD2).
#
# What is pinned: the base image (tag and multi-arch digest, 2026-12-03), the conda packages (explicit
# lock per architecture, with md5: repro/env/conda-linux-*.lock, the versions of our Mac's lock), the pip packages
# (repro/env/requirements-linux.lock: our Mac's exact versions plus two Linux-only ones, --no-deps), the LAMMPS potentials (source tag
# stable_22Jul2025_update6, commit checked), the harness at the staged commit plus repro/patches/harness-linux.patch,
# the RV arms tools/rvlc, rvG1, rvD2, and the two src trees (their hook hashes are checked here and again before every batch). Ubuntu's own
# packages (git, procps, lsof, patch) come from the base image's release and are not pinned to versions. The base is
# Ubuntu 24.04 (glibc 2.39), not Debian 12: conda-forge's LAMMPS 2025.07.22 build for aarch64 needs glibc 2.38 and does
# not declare it, so on Debian 12 (glibc 2.36) lmp fails to load.
ARG MICROMAMBA_IMAGE=mambaorg/micromamba:2.0.5-ubuntu24.04@sha256:1c62a28916ad7a4533555a542a5410e55ea2ed2c1e29f00c8fc3f1c8add111d5
FROM ${MICROMAMBA_IMAGE}
ARG TARGETARCH
ARG LAMMPS_TAG=stable_22Jul2025_update6
ARG LAMMPS_COMMIT=9c5ab448c78a14fd534619622162ba418d6a1fb1
USER root
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates git procps lsof patch util-linux \
 && rm -rf /var/lib/apt/lists/*

# conda: python 3.12.16, LAMMPS 22 Jul 2025 Update 6 with Open MPI 5.0.11, numpy, mpi4py (explicit lock)
COPY repro/env/ /tmp/repro-env/
RUN case "$TARGETARCH" in amd64) lock=linux-64 ;; arm64) lock=linux-aarch64 ;; \
        *) echo "unsupported architecture $TARGETARCH" >&2; exit 1 ;; esac \
 && test -s "/tmp/repro-env/conda-$lock.lock" \
 && micromamba install -y -q -n base -f "/tmp/repro-env/conda-$lock.lock" \
 && micromamba clean -a -y -q

# pip: ursa-ai[lammps] 0.18.0 and every other pip package at our Mac's exact version (no resolution), plus the two
# Linux-only dependencies of keyring (repro/env/requirements-linux.lock, staged as requirements.txt). atomman 1.5.4
# has no Linux aarch64 wheel and builds from its source here, so a C compiler is present for this step only.
COPY requirements.txt /tmp/requirements.txt
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev \
 && /opt/conda/bin/python -m pip install -q --no-cache-dir --no-deps -r /tmp/requirements.txt \
 && /opt/conda/bin/python -m pip check \
 && /opt/conda/bin/python -c "import importlib.metadata as m; assert m.version('ursa-ai') == '0.18.0'; assert m.version('atomman') == '1.5.4'; import atomman" \
 && apt-get purge -y --auto-remove gcc libc6-dev && rm -rf /var/lib/apt/lists/*

# The conda compilers bring a glibc 2.39 sysroot (sysroot_linux-*), and liblammps carries an RPATH into it, so lmp
# loaded the sysroot's libresolv.so.2 ahead of the system's. On amd64 that copy is built for x86-64-v3 (AVX2) and does
# not load on an older CPU or under Rosetta ("CPU ISA level is lower than required"). The runtime copies of glibc's
# own libraries are removed from the sysroot, so the loader takes Ubuntu's (the same glibc 2.39, x86-64 baseline).
# The compilers are not used at run time; lmp and liblammps, which config_hash covers, are not touched.
RUN case "$TARGETARCH" in amd64) t=x86_64 ;; arm64) t=aarch64 ;; esac \
 && n=0 && for f in /opt/conda/$t-conda-linux-gnu/sysroot/{lib,lib64,usr/lib,usr/lib64}/lib*.so.[0-9]*; do \
        [ -e "$f" ] || [ -L "$f" ] || continue; \
        [ -e "/lib/$t-linux-gnu/$(basename "$f")" ] || continue; \
        rm -f "$f"; n=$((n + 1)); \
    done \
 && echo "removed $n sysroot copies of system glibc libraries" \
 && LD_DEBUG=libs LD_DEBUG_OUTPUT=/tmp/ld /opt/conda/bin/lmp -h > /dev/null \
 && ! cat /tmp/ld.* | grep 'calling init:' | grep -q sysroot \
 && rm -f /tmp/ld.*

# LAMMPS potentials and the smoke test's example, from the LAMMPS source at the tag of the executable
RUN git clone --quiet --depth 1 --branch "$LAMMPS_TAG" --filter=blob:none --sparse https://github.com/lammps/lammps.git /tmp/lammps \
 && git -C /tmp/lammps sparse-checkout set potentials examples/melt examples/min \
 && test "$(git -C /tmp/lammps rev-parse HEAD)" = "$LAMMPS_COMMIT" \
 && mkdir -p /opt/mddr/project/env/lammps-src \
 && cp -a /tmp/lammps/potentials /tmp/lammps/examples /opt/mddr/project/env/lammps-src/ \
 && rm -rf /tmp/lammps

COPY project/ /opt/mddr/project/
COPY code/ /opt/mddr/code/
COPY repro/ /opt/mddr/repro/
COPY IMAGE_INFO /opt/mddr/IMAGE_INFO
ENV MDDR_PROJECT=/opt/mddr/project MDDR_ENV_PREFIX=/opt/conda PATH=/opt/conda/bin:/usr/local/bin:/usr/bin:/bin \
    PYTHONDONTWRITEBYTECODE=1 OMPI_MCA_rmaps_base_oversubscribe=1
RUN cd /opt/mddr/project \
 && patch -p1 --no-backup-if-mismatch < /opt/mddr/repro/patches/harness-linux.patch \
 && mkdir -p suite/_work suite/private harness/toy/private \
 && chmod 1777 suite/_work \
 && chown -R 0:0 /opt/mddr && chmod -R a+rX,go-w /opt/mddr && chmod 1777 suite/_work \
 && chmod 755 /opt/mddr/repro/container/entrypoint.sh \
 && cp -a /opt/mddr/code/vG1/src /opt/mddr/project/src \
 && cp -a /opt/mddr/project /opt/mddr/project-d2 \
 && rm -rf /opt/mddr/project-d2/src && cp -a /opt/mddr/code/rvD2/src /opt/mddr/project-d2/src \
 && chmod 1777 /opt/mddr/project-d2/suite/_work \
 && : > /opt/mddr/code/TREES \
 && for pair in vG1:/opt/mddr/project rvD2:/opt/mddr/project-d2; do \
        v=${pair%%:*} root=${pair#*:}; \
        h=$(cd "$root" && /opt/conda/bin/python -c "import sys; from pathlib import Path; sys.path.insert(0, '.'); from harness.settings import source_tree; print(source_tree(Path('src'))['hash'])"); \
        echo "src $v in $root: $h" >> /opt/mddr/code/TREES; \
        grep -q "\"$v\": \"$h\"" /opt/mddr/repro/reference/expected.json || { echo "tree $v has hash $h, not ours" >&2; exit 1; }; \
    done \
 && cmp -s <(cd /opt/mddr/project && find harness suite tools -type f -not -path '*/_work/*' | sort | xargs sha256sum) \
           <(cd /opt/mddr/project-d2 && find harness suite tools -type f -not -path '*/_work/*' | sort | xargs sha256sum) \
 && /opt/conda/bin/lmp -h > /tmp/lmp-h.txt && grep -q '22 Jul 2025 - Update 6' /tmp/lmp-h.txt && rm -f /tmp/lmp-h.txt \
 && echo "built $(date -u +%Y-%m-%dT%H:%M:%SZ) for linux/$TARGETARCH" >> /opt/mddr/IMAGE_INFO

LABEL org.opencontainers.image.title="MD Doctor reproduction image" \
      org.opencontainers.image.description="LAMMPS 22 Jul 2025 U6, ursa-ai 0.18.0, the MD Doctor harness, suite tasks and scorer (no private task data)"
WORKDIR /opt/mddr/project
ENTRYPOINT ["/opt/mddr/repro/container/entrypoint.sh"]
CMD ["info"]
