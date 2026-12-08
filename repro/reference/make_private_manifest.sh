#!/bin/bash
# Write repro/reference/private_manifest.sha256: the sha256 of every committed file the scorer reads from the
# private halves (suite/private/t*/, suite/private/*.json, harness/toy/private/), as committed at HEAD. Hashes only:
# nothing of the files' content is in the manifest. score_batch.py refuses to score with a mounted copy that differs.
#
#     bash repro/reference/make_private_manifest.sh            # from project_md_dr/
set -euo pipefail
cd "$(dirname "$0")/../.."
out=repro/reference/private_manifest.sha256
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
git archive HEAD suite/private harness/toy/private | tar -x -C "$tmp"
(
  cd "$tmp"
  { find suite/private -mindepth 2 -type f -path 'suite/private/t[0-9]*/*'
    find suite/private -maxdepth 1 -type f -name '*.json'
    find harness/toy/private -type f; } | LC_ALL=C sort | while read -r f; do
      printf '%s  %s\n' "$(shasum -a 256 "$f" | cut -d' ' -f1)" "$f"
  done
) > "$out"
echo "make_private_manifest: $(wc -l < "$out" | tr -d ' ') files written to $out (from HEAD $(git rev-parse --short HEAD))"
