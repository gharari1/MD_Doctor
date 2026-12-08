#!/bin/bash
# The image's entrypoint. Every container of the kit starts here, as root, only long enough to make a home folder
# (and a passwd entry for a host uid the image does not know); then it drops to the unprivileged user
# MDDR_UID:MDDR_GID (the host user's ids on Linux, so files in /out are the person's own) with setpriv and runs the
# subcommand. The harness, the suite, the arms and both src/ trees are root-owned and read-only for every run:
#   /opt/mddr/project     src/ = 71c4cee06 (vG1): Baseline (B0), Full LLM check (B1, arm RVLC), MD Doctor (D1, RVG1)
#   /opt/mddr/project-d2  src/ = 1f39d7254: MD Doctor 2 (D2, arm RVD2)
# (the same harness, suite and tools in both; the driver runs each arm from its root)
#
#   entrypoint.sh check <out> [task ...]        check level, part 1 (needs suite/private mounted read-only)
#   entrypoint.sh access --provider P --base-url U --model M        one request; the key on stdin
#   entrypoint.sh resolve --endpoint E --model M                    presets as shell assignments
#   entrypoint.sh model <make_model.py write args>                  the run's harness model configuration
#   entrypoint.sh forward <forward.py args>                         the forwarder; key and token on stdin
#   entrypoint.sh fake-forward <forward.py args>                    the forwarder in front of the harness's fake
#                                                                   model server (check level, $0)
#   entrypoint.sh run <driver.py args>                              a batch; the token on stdin
#   entrypoint.sh score <score_batch.py args>                       scoring (suite/private mounted read-only)
#   entrypoint.sh compare <compare.py args>
#   entrypoint.sh info                                              versions, commits and hashes of this image
#   entrypoint.sh shell                                             a shell, for debugging
set -euo pipefail
P=${MDDR_PROJECT:-/opt/mddr/project}
R=/opt/mddr/repro
PY=/opt/conda/bin/python
uid=${MDDR_UID:-1000}
gid=${MDDR_GID:-1000}

if [ "$(id -u)" = 0 ]; then
    home=/tmp/home-$uid
    mkdir -p "$home"
    chown "$uid:$gid" "$home"
    # the harness looks up the user's home (pwd.getpwuid) for its deny list; a host uid the image does not know gets
    # an entry for this container's life only (every container is --rm)
    getent group "$gid" > /dev/null || echo "mddr-$gid:x:$gid:" >> /etc/group
    getent passwd "$uid" > /dev/null || echo "mddr-$uid:x:$uid:$gid:MD Doctor run:$home:/bin/bash" >> /etc/passwd
    export HOME=$home
    exec setpriv --reuid="$uid" --regid="$gid" --clear-groups --no-new-privs "$0" "$@"
fi

export HOME=${HOME:-/tmp/home-$(id -u)}
cmd=${1:-info}; [ $# -gt 0 ] && shift
cd "$P"
case $cmd in
    check)        exec bash "$R/container/check.sh" "$@" ;;
    access)       exec "$PY" "$R/container/check_access.py" "$@" ;;
    resolve)      exec "$PY" "$R/container/make_model.py" resolve "$@" ;;
    model)        exec "$PY" "$R/container/make_model.py" write "$@" ;;
    forward)      exec "$PY" "$R/forwarder/forward.py" "$@" ;;
    fake-forward)
        fake_log=$(mktemp)
        "$PY" -m harness.testing.fake_openai --port 30051 --script "$P/harness/toy/tasks/toy_lj_temperature/in.lammps" \
            --log "$fake_log" &
        for _ in $(seq 50); do "$PY" -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:30051/health", timeout=1)' 2>/dev/null && break; sleep 0.2; done
        exec "$PY" "$R/forwarder/forward.py" --provider openai --upstream http://127.0.0.1:30051/v1 --allow-http "$@" ;;
    run)          exec "$PY" "$R/container/driver.py" "$@" ;;
    score)        exec "$PY" "$R/container/score_batch.py" "$@" ;;
    compare)      exec "$PY" "$R/container/compare.py" "$@" ;;
    estimate)     exec "$PY" "$R/container/estimate.py" "$@" ;;
    info)
        cat /opt/mddr/IMAGE_INFO
        cat /opt/mddr/code/TREES
        exec "$PY" -c 'import sys; sys.path.insert(0, "'"$P"'"); from harness.settings import tool_versions; from pathlib import Path; v = tool_versions(Path(sys.prefix)); print("\n".join(f"{k}: {v[k]}" for k in ("lammps", "mpirun", "python", "ursa-ai", "langchain-core", "potentials_sha256", "platform")))' ;;
    shell)        exec bash "$@" ;;
    *) echo "entrypoint: unknown subcommand $cmd (check, access, resolve, model, forward, fake-forward, run, score, compare, info, shell)" >&2; exit 2 ;;
esac
