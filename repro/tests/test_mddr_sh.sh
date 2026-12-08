#!/bin/bash
# Host-only test of repro/mddr.sh with Docker replaced by a stub that records every call's arguments, environment
# and stdin. No Docker, no network, no model. Runs the script under macOS's bash 3.2 when present.
#
#     bash repro/tests/test_mddr_sh.sh
#
# Checks: a toy level asks for access, checks it, resolves the preset, asks for the cap and a yes, starts the
# forwarder and the runner, scores and compares; the key reaches only the stdin of the access check and of the
# forwarder, never an argument list, an environment, the runner, a file in the output folder or home folder, or the
# script's output (also under bash -x); the runner gets the per-batch token on stdin; the forwarder is on the
# internal network; the scorer has no network and the private folders read-only; a refused start runs nothing; a
# Git-Bash/Cygwin shell is refused with the WSL message.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repro=$(dirname "$here")
BASH_BIN=/bin/bash; [ -x "$BASH_BIN" ] || BASH_BIN=$(command -v bash)
KEY=dummy-repro-test-value-abcdefghijklmnopq
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
fails=0
ok() { if eval "$2"; then echo "ok   $1"; else echo "FAIL $1"; fails=$((fails + 1)); fi; }

mkdir -p "$T/bin" "$T/stub" "$T/home"
cat > "$T/bin/docker" <<'EOF'
#!/bin/bash
S=$STUB
n=$(cat "$S/n" 2>/dev/null || echo 0); n=$((n + 1)); echo $n > "$S/n"
printf '%s\n' "$@" > "$S/argv.$n"
env > "$S/env.$n"
sub= prev=
for a in "$@"; do [ "$prev" = "mddr-repro:local" ] && [ -z "$sub" ] && sub=$a; prev=$a; done
case $1 in
  info) [ "${2:-}" = --format ] && case $3 in *Architecture*) echo aarch64 ;; *) echo /var/lib/docker ;; esac; exit 0 ;;
  image|network|create|rm) exit 0 ;;
  start) cat > "$S/stdin.$n"; echo "forward.py: listening on 0.0.0.0:30050 for model claude-haiku-5.5 (openai)"; sleep 1; exit 0 ;;
  run)
    printf '%s\n' "$@" | grep -qx -- -i && cat > "$S/stdin.$n"
    echo "$sub" > "$S/sub.$n"
    case $sub in
      access) echo "ok: model claude-haiku-5.5 answered (reply model claude-haiku-5.5, 12 prompt + 1 completion tokens)" ;;
      resolve) printf "PRESET=claude-haiku-5.5\nREFERENCE=haiku55\nROUTE=course\nPRICE_IN=0.1\nPRICE_OUT=0.5\nCAP_PILOT=2.0\nCAP_TEST=4.0\nREFUSE_FIELDS=temperature,top_p\nMAX_TOKENS_CAP=32768\n" ;;
      estimate) printf "EST_USD=0.01\nEST_MIN=4\nEST_BASIS='our claude-haiku-5.5 runs'\n" ;;
      model) for a in "$@"; do case $a in /out/*) :;; esac; done; echo "make_model: wrote /out/_driver/model.json" ;;
      *) echo "$sub done" ;;
    esac ;;
esac
exit 0
EOF
chmod +x "$T/bin/docker"
export STUB=$T/stub

run_mddr() {   # answers-file args...
    local answers=$1; shift
    rm -f "$T/stub/"*
    HOME=$T/home PATH="$T/bin:$PATH" MDDR_TTY_IN="$answers" MDDR_IMAGE=mddr-repro:local \
        "$BASH_BIN" "$repro/mddr.sh" "$@" --out "$T/out" > "$T/stdout" 2> "$T/stderr"
}
call_of() {   # subcommand -> the stub's call number of the first such docker run
    grep -lx "$1" "$T/stub/"sub.* 2>/dev/null | head -1 | sed 's/.*sub\.//'
}

# ---- 1. a toy level, answered: endpoint 1, default model, key, default cap, yes
printf '1\n\n%s\n\ny\n' "$KEY" > "$T/answers"
run_mddr "$T/answers" toy; rc=$?
ok "toy level exits 0" "[ $rc = 0 ]"
ok "it asked for the cap with our Haiku cap for four arms (\$4.00)" "grep -q 'our cap for this model: \\\$4.00' '$T/stderr'"
for sub in access resolve estimate model run score compare; do
    ok "docker run ... $sub was called" "[ -n \"\$(call_of $sub)\" ]"
done
a=$(call_of access); r=$(call_of run); s=$(call_of score)
fw=$(grep -lx start "$T/stub/"argv.* | head -1 | sed 's/.*argv\.//')
ok "the key reached the access check on stdin" "grep -qx -- '$KEY' '$T/stub/stdin.$a'"
ok "the key reached the forwarder on stdin (first line), with a token (second line)" \
   "[ \"\$(sed -n 1p '$T/stub/stdin.$fw')\" = '$KEY' ] && [ \"\$(sed -n 2p '$T/stub/stdin.$fw' | wc -c | tr -d ' ')\" = 49 ]"
tok=$(sed -n 2p "$T/stub/stdin.$fw")
ok "the runner got the same token on stdin and not the key" "grep -qx -- '$tok' '$T/stub/stdin.$r' && ! grep -q -- '$KEY' '$T/stub/stdin.$r'"
ok "the key is in no docker argument list" "! grep -rq -- '$KEY' '$T/stub/'argv.*"
ok "the key is in no docker environment" "! grep -rq -- '$KEY' '$T/stub/'env.*"
ok "the token is in no argument list or environment" "! grep -rq -- '$tok' '$T/stub/'argv.* '$T/stub/'env.*"
ok "the key is in no file of the output folder" "! grep -rq -- '$KEY' '$T/out'"
ok "the key is in no file of the home folder" "! grep -rq -- '$KEY' '$T/home'"
ok "the key is not in the script's output" "! grep -q -- '$KEY' '$T/stdout' '$T/stderr'"
ok "the saved access settings hold no key" "[ -f '$T/out/.access' ] && ! grep -q -- '$KEY' '$T/out/.access'"
ok "the runner is on the internal network only" "grep -A1 -x -- --network '$T/stub/argv.$r' | grep -q '^mddr-int-'"
ok "an internal network was created" "grep -l -x create '$T/stub/'argv.* >/dev/null && grep -h -A1 -x network '$T/stub/'argv.* | grep -qx create && grep -rhq -x -- --internal '$T/stub/'argv.*"
ok "the forwarder joined it under the alias mddr-fw" "grep -rh -A1 -x -- --alias '$T/stub/'argv.* | grep -qx mddr-fw"
ok "the scorer has no network" "grep -A1 -x -- --network '$T/stub/argv.$s' | grep -qx none"
ok "the scorer mounts suite/private read-only" "grep -q 'suite/private:/opt/mddr/project/suite/private:ro' '$T/stub/argv.$s'"
ok "no container is privileged and all drop capabilities" "! grep -rqx -- --privileged '$T/stub/' && [ \"\$(grep -lx -- --cap-drop '$T/stub/'argv.* | wc -l)\" -ge 7 ]"
ok "the runner got the four arms B0,B1,D1,D2" "grep -A1 -x -- --arms '$T/stub/argv.$r' | grep -qx B0,B1,D1,D2 && ! grep -q MDDR_CODE '$T/stub/argv.$r'"

# ---- 2. the same under bash -x: the trace never shows the key
printf '1\n\n%s\n\ny\n' "$KEY" > "$T/answers"
rm -f "$T/stub/"*
HOME=$T/home PATH="$T/bin:$PATH" MDDR_TTY_IN="$T/answers" "$BASH_BIN" -x "$repro/mddr.sh" toy --out "$T/out2" > "$T/stdout" 2> "$T/stderr"
ok "under bash -x the key is not in the output" "! grep -q -- '$KEY' '$T/stdout' '$T/stderr'"

# ---- 3. a refused start runs nothing
printf '1\n\n%s\n\nn\n' "$KEY" > "$T/answers"
run_mddr "$T/answers" toy; rc=$?
ok "answering no stops before any run" "[ $rc != 0 ] && [ -z \"\$(call_of run)\" ] && grep -q 'not started' '$T/stderr'"

# ---- 4. an empty key stops before any request
printf '1\n\n\n' > "$T/answers"
run_mddr "$T/answers" toy; rc=$?
ok "an empty key stops before the access check" "[ $rc != 0 ] && [ -z \"\$(call_of access)\" ]"

# ---- 5. Git-Bash / Cygwin is refused with the WSL message
mkdir -p "$T/win"
printf '#!/bin/sh\necho MINGW64_NT-10.0\n' > "$T/win/uname"; chmod +x "$T/win/uname"
PATH="$T/win:$T/bin:$PATH" "$BASH_BIN" "$repro/mddr.sh" check > "$T/stdout" 2> "$T/stderr"; rc=$?
ok "a Git-Bash shell is refused with the WSL2 message" "[ $rc != 0 ] && grep -q WSL2 '$T/stderr'"

# ---- 6. bad options
HOME=$T/home PATH="$T/bin:$PATH" "$BASH_BIN" "$repro/mddr.sh" pilot --arms B2,D1 --out "$T/out" > /dev/null 2> "$T/stderr"; rc=$?
ok "an arm the kit does not have (B2) is refused" "[ $rc != 0 ] && grep -q 'comma list of B0 (Baseline)' '$T/stderr'"
HOME=$T/home PATH="$T/bin:$PATH" "$BASH_BIN" "$repro/mddr.sh" pilot --code v1.4 --out "$T/out" > /dev/null 2> "$T/stderr"; rc=$?
ok "the old --code option is gone" "[ $rc != 0 ] && grep -q 'unknown option --code' '$T/stderr'"

# ---- 7. a one-run task uses the real model, and an http:// endpoint gets --allow-http (2026-12-07: paid_level passed
#         the run count as run_batch's fake flag, so one run went to the fake model and http lost --allow-http)
fw_argv() { for f in "$T/stub/"argv.*; do [ "$(head -1 "$f")" = create ] && { echo "$f"; return; }; done; }
printf '1\n\n%s\n\ny\n' "$KEY" > "$T/answers"
run_mddr "$T/answers" task t07 D1; rc=$?
ok "task t07 D1 exits 0" "[ $rc = 0 ]"
ok "a one-run task starts the real forwarder, not the fake model" \
   "f=\$(fw_argv) && grep -qx forward \"\$f\" && ! grep -qx fake-forward \"\$f\""
printf '3\nhttp://example.test:30030/v1\nsome-model\n%s\ny\n' "$KEY" > "$T/answers"   # the stub resolves to a priced preset
run_mddr "$T/answers" task t07 D1,D2 --cap 1; rc=$?
ok "an http:// endpoint runs (task t07 D1,D2)" "[ $rc = 0 ]"
ok "the forwarder for an http:// upstream gets --allow-http" "f=\$(fw_argv) && grep -qx -- --allow-http \"\$f\""
ok "every container may pass on signals (KILL), so a terminal resize does not stop it" \
   "[ \"\$(grep -lx -- KILL '$T/stub/'argv.* | wc -l)\" -ge 3 ]"

echo
[ $fails = 0 ] && echo "ALL PASS" || echo "$fails FAILED"
exit $fails
