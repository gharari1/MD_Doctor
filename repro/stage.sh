#!/bin/bash
# Stage the Docker build context in repro/_build/ (not committed). Run by `bash repro/mddr.sh build`.
#
#     bash repro/stage.sh
#
# In a git checkout of the project (ours), everything comes from commits, so uncommitted edits in the shared
# checkout never reach the image:
#   project/   HEAD's harness/ (without toy/private, evidence, measure, _scratch), suite/tasks, suite/score.py,
#              suite/suitelib.py, suite/validate.py, suite/split.json, suite/README.md, env/smoke, env/environment.yml,
#              and the rewrite-first arms tools/rvlc, tools/rvG1, tools/rvD2 (with tools/rv14, whose fake model their
#              self-tests use)
#   code/vG1/src    src/ at 71c4cee06 (D1 vG1): the tree of Full LLM check (B1, arm RVLC) and MD Doctor (D1, RVG1)
#   code/rvD2/src   src/ at 1f39d7254 (vG1 plus the D2 pre-run step): the tree of MD Doctor 2 (D2, arm RVD2)
#   repro/     HEAD's repro/ when it is committed there, else the working copy (while the kit is being written)
# Without git history (a public export), the same paths are copied from the tree, and the two trees from
# repro/code/<version>/src.
# Never staged: suite/private, harness/toy/private, runs/, analysis/, .state/ folders, the session archive, keys.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(dirname "$here")                      # project_md_dr/ (or the export's root)
out=$here/_build
VG1=71c4cee06
VD2=1f39d7254
rm -rf "$out"
mkdir -p "$out/project" "$out/code/vG1" "$out/code/rvD2" "$out/repro"
public=(harness suite/tasks suite/score.py suite/suitelib.py suite/validate.py suite/split.json suite/README.md
        env/smoke env/environment.yml env/requirements.lock tools/rvlc tools/rvG1 tools/rvD2 tools/rv14)
excl=(--exclude='harness/toy/private' --exclude='harness/evidence' --exclude='harness/measure' --exclude='*/_scratch'
      --exclude='__pycache__' --exclude='*.pyc' --exclude='.DS_Store')

cd "$root"
if git rev-parse --git-dir >/dev/null 2>&1 && git cat-file -e "$VG1^{commit}" 2>/dev/null; then
    prefix=$(git rev-parse --show-prefix)              # project_md_dr/ inside the course repository
    head=$(git rev-parse HEAD)
    git archive HEAD "${public[@]}" | tar -x -C "$out/project" "${excl[@]}"
    git archive "$VG1" src | tar -x -C "$out/code/vG1"
    git archive "$VD2" src | tar -x -C "$out/code/rvD2"
    if [ -n "$(git ls-tree -r --name-only HEAD repro | head -1)" ] && git diff --quiet HEAD -- repro && \
       [ -z "$(git ls-files --others --exclude-standard repro)" ]; then
        git archive HEAD repro | tar -x -C "$out"
        repro_from="HEAD $head"
    else
        tar -C "$root" -cf - --exclude='repro/_build' --exclude='repro/out' --exclude='__pycache__' repro | tar -x -C "$out"
        repro_from="working copy (repro/ has uncommitted changes)"
    fi
    source_line="git: HEAD $head (${prefix:-.}); src vG1 = $(git rev-parse "$VG1"), rvD2 = $(git rev-parse "$VD2")"
else
    for p in "${public[@]}"; do
        mkdir -p "$out/project/$(dirname "$p")"
        tar -C "$root" -cf - "${excl[@]}" "$p" | tar -x -C "$out/project"
    done
    for v in vG1 rvD2; do
        [ -d "$root/repro/code/$v/src" ] || { echo "stage: no git history and no repro/code/$v/src" >&2; exit 1; }
        cp -R "$root/repro/code/$v/src" "$out/code/$v/"
    done
    tar -C "$root" -cf - --exclude='repro/_build' --exclude='repro/out' --exclude='repro/code' --exclude='__pycache__' repro | tar -x -C "$out"
    repro_from="tree"
    source_line="no git history: tree at $root; src trees from repro/code/"
fi
rm -rf "$out/repro/repro/code" "$out/repro/code" 2>/dev/null || true
# what never goes in, checked
for bad in project/suite/private project/harness/toy/private project/runs; do
    [ ! -e "$out/$bad" ] || { echo "stage: $bad must not be staged" >&2; exit 1; }
done
# pip: the Mac's exact pins, or the Linux override when one is committed
if [ -s "$here/env/requirements-linux.lock" ]; then
    grep -v '^#' "$here/env/requirements-linux.lock" > "$out/requirements.txt"; pip_from=repro/env/requirements-linux.lock
else
    cp "$out/project/env/requirements.lock" "$out/requirements.txt"; pip_from=env/requirements.lock
fi
cp "$here/Dockerfile" "$out/Dockerfile"
{
    echo "MD Doctor reproduction image"
    echo "staged $(date -u +%Y-%m-%dT%H:%M:%SZ) from $source_line"
    echo "repro/ from $repro_from"
    echo "pip pins from $pip_from"
    echo "base image: $(sed -n 's/^ARG MICROMAMBA_IMAGE=//p' "$here/Dockerfile")"
} > "$out/IMAGE_INFO"
echo "stage: context in repro/_build ($(du -sh "$out" | cut -f1)); $source_line"
