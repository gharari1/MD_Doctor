#!/usr/bin/env bash
# MD Doctor reproduction kit: one entry script. Asks for API access, checks it, builds the image, runs it.
#
#     bash repro/mddr.sh                 # a menu
#     bash repro/mddr.sh build           # build the image for this machine (once; ~10-20 min, ~4-6 GB)
#     bash repro/mddr.sh check           # no API: LAMMPS on this CPU, a few suite tasks, the harness on a fake model
#     bash repro/mddr.sh toy             # the toy task under every arm, with your model
#     bash repro/mddr.sh task t05 D1 [seed]      # or several arms: task t05 D1,D2
#     bash repro/mddr.sh pilot           # the 14 dev tasks, every arm, seed 0
#     bash repro/mddr.sh test            # the 28 test tasks, every arm, seeds 0-2
#     bash repro/mddr.sh compare <batch folder> [--check <check folder>]
#     bash repro/mddr.sh access          # only ask for access and check it
#
# The arms: B0 Baseline (no checks), B1 Full LLM check (arm RVLC), D1 MD Doctor (arm RVG1), D2 MD Doctor 2 (arm
# RVD2); B1, D1 and D2 start from B0's rewrite and are in-sample (designed after our test results were read).
# Options: --arms B0,B1,D1,D2 (default: all four)   --cap <USD>   --out <folder>
#          --resume <batch folder>   --yes (no confirmation; a paid level still needs a cap)
#
# The key: typed with hidden input, kept in a shell variable that is never exported, and handed to containers only
# on stdin (printf is a shell builtin, so it never appears in a process list). It is never written to a file, a log,
# an argument list, an environment or the shell history. Only the forwarder container holds it; the runs get a
# per-batch token that works only on the kit's internal network. See repro/README.md.
set -euo pipefail
case $- in *x*) set +x ;; esac            # never trace: a traced line could show the key

REPRO=$(cd "$(dirname "$0")" && pwd)
ROOT=$(dirname "$REPRO")
DOCKER=${MDDR_DOCKER:-docker}
IMAGE=${MDDR_IMAGE:-mddr-repro:local}     # with MDDR_PLATFORM set, give the other architecture its own tag
OUT=$REPRO/out
CODE=rv ARMS= CAP= YES= RESUME= CHECK_DIR=
MIN_FREE_GB=${MDDR_MIN_FREE_GB:-25}
TTY_IN=${MDDR_TTY_IN:-/dev/tty}          # where answers are read from (the tests point it at a file)
{ exec 9<"$TTY_IN"; } 2>/dev/null || exec 9</dev/null   # opened once, so answers are read in order
MDDR_K=                                    # the key: a plain shell variable, never exported
typeset +x MDDR_K 2>/dev/null || true

say() { printf '%s\n' "$*" >&2; }
die() { say "mddr: $*"; exit 1; }

# ---- platform ---------------------------------------------------------------------------------------------------------
case $(uname -s) in
    Darwin|Linux) ;;
    MINGW*|MSYS*|CYGWIN*) die "this is a Unix script: on Windows, open a WSL2 shell (Ubuntu) with Docker Desktop's WSL integration on, clone the repository there, and run it from WSL" ;;
    *) die "unsupported system $(uname -s); macOS, Linux or Windows through WSL2" ;;
esac

# ---- arguments ----------------------------------------------------------------------------------------------------------
CMD=${1:-menu}; [ $# -gt 0 ] && shift
POS=()
while [ $# -gt 0 ]; do
    case $1 in
        --arms) ARMS=${2:?}; shift 2 ;;
        --cap) CAP=${2:?}; shift 2 ;;
        --out) OUT=${2:?}; shift 2 ;;
        --resume) RESUME=${2:?}; shift 2 ;;
        --check) CHECK_DIR=${2:?}; shift 2 ;;
        --yes) YES=1; shift ;;
        -h|--help) sed -n '2,23p' "$0"; exit 0 ;;
        --*) die "unknown option $1" ;;
        *) POS+=("$1"); shift ;;
    esac
done
[ -n "$ARMS" ] || ARMS=B0,B1,D1,D2
[[ $ARMS =~ ^(B0|B1|D1|D2)(,(B0|B1|D1|D2))*$ ]] || die "--arms is a comma list of B0 (Baseline), B1 (Full LLM check), D1 (MD Doctor), D2 (MD Doctor 2)"
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)

# ---- docker -------------------------------------------------------------------------------------------------------------
need_docker() {
    command -v "$DOCKER" >/dev/null 2>&1 || die "Docker is not installed (Docker Desktop on macOS/Windows, Docker Engine on Linux)"
    "$DOCKER" info >/dev/null 2>&1 || die "Docker is installed but not running (start Docker Desktop, or the docker service)"
}
arch() {   # MDDR_PLATFORM=amd64|arm64 builds and runs the other architecture under emulation (slow; for testing a lock)
    case ${MDDR_PLATFORM:-$("$DOCKER" info --format '{{.Architecture}}' 2>/dev/null)} in
        x86_64|amd64) echo amd64 ;;
        aarch64|arm64) echo arm64 ;;
        *) die "Docker reports an architecture other than amd64 or arm64" ;;
    esac
}
have_image() { "$DOCKER" image inspect "$IMAGE" >/dev/null 2>&1; }
uid_flags() { printf '%s\n' -e "MDDR_UID=$(id -u)" -e "MDDR_GID=$(id -g)"; }
# every container: no extra privileges; root only for the entrypoint's setup, then the person's uid. KILL lets the
# init process (tini, root) pass on the signals docker run forwards (a terminal resize sends SIGWINCH) to the process
# running as the person's uid; without it tini stopped with "forwarding signal: Operation not permitted" and the
# container with it (2026-12-07, the scorer of a Haiku pilot). It reaches only processes inside the container.
BASE=(--rm --init --shm-size 1g --cap-drop ALL --cap-add SETUID --cap-add SETGID --cap-add CHOWN --cap-add KILL
      --security-opt no-new-privileges)
case ${MDDR_PLATFORM:-} in
    '') ;;
    amd64|arm64) BASE+=(--platform "linux/$MDDR_PLATFORM") ;;
    *) die "MDDR_PLATFORM is amd64 or arm64" ;;
esac

free_gb() {
    local dir=$1
    df -Pk "$dir" 2>/dev/null | awk 'NR==2 {printf "%d", $4 / 1048576}'
}

cmd_build() {
    need_docker
    local a lock
    a=$(arch)
    [ "$a" = amd64 ] && lock=linux-64 || lock=linux-aarch64
    [ -s "$REPRO/env/conda-$lock.lock" ] || die "no repro/env/conda-$lock.lock: run bash repro/env/make_locks.sh $a first"
    local where=/ root
    if [ "$(uname -s)" = Linux ]; then
        root=$("$DOCKER" info --format '{{.DockerRootDir}}' 2>/dev/null || true)
        [ -n "$root" ] && [ -d "$root" ] && where=$root
    fi
    local free
    free=$(free_gb "$where")
    if [ -n "$free" ] && [ "$free" -lt "$MIN_FREE_GB" ]; then
        die "only ${free} GB free on $where; the build needs about ${MIN_FREE_GB} GB (Docker images and layers). Free some space first"
    fi
    say "mddr: ${free:-?} GB free; staging the build context"
    bash "$REPRO/stage.sh" >&2
    say "mddr: building $IMAGE for linux/$a (about 10-20 minutes the first time)"
    "$DOCKER" build --platform "linux/$a" -t "$IMAGE" -f "$REPRO/_build/Dockerfile" "$REPRO/_build" >&2
    "$DOCKER" run "${BASE[@]}" $(uid_flags) --network none "$IMAGE" info >&2
}
ensure_image() { need_docker; have_image || { say "mddr: no image $IMAGE yet; building it"; cmd_build; }; }

# ---- access -----------------------------------------------------------------------------------------------------------
ACCESS_FILE=$OUT/.access                 # endpoint, provider, base URL and model only; never the key
ENDPOINT= PROVIDER= BASE_URL= MODEL=
ask() {   # prompt default -> REPLY
    local p=$1 d=${2:-}
    if [ -n "$d" ]; then printf '%s [%s]: ' "$p" "$d" >&2; else printf '%s: ' "$p" >&2; fi
    IFS= read -r REPLY <&9 || REPLY=
    [ -n "$REPLY" ] || REPLY=$d
}
ask_access() {
    if [ -f "$ACCESS_FILE" ]; then
        # shellcheck disable=SC1090
        . "$ACCESS_FILE"
    fi
    say ""
    say "Model access. Endpoints:"
    say "  1) CS2680 course API (OpenAI-compatible, https://api.cs2680.com/v1): the route of our hosted runs"
    say "  2) Anthropic API (native, https://api.anthropic.com)"
    say "  3) another OpenAI-compatible endpoint (OpenAI, OpenRouter, a self-hosted vLLM or SGLang server, ...)"
    local dflt=1 prev_endpoint=$ENDPOINT prev_url=$BASE_URL prev_model=$MODEL
    case $ENDPOINT in anthropic) dflt=2 ;; custom) dflt=3 ;; esac
    ask "Endpoint" "$dflt"
    case $REPLY in
        1) ENDPOINT=course PROVIDER=openai BASE_URL=https://api.cs2680.com/v1 ;;
        2) ENDPOINT=anthropic PROVIDER=anthropic BASE_URL=https://api.anthropic.com ;;
        3) ENDPOINT=custom PROVIDER=openai
           [ "$prev_endpoint" = custom ] || prev_url=
           ask "Base URL (ending in /v1)" "$prev_url"
           BASE_URL=$REPLY ;;
        *) die "choose 1, 2 or 3" ;;
    esac
    [ "$prev_endpoint" = "$ENDPOINT" ] || MODEL=
    : "$prev_model"
    [[ $BASE_URL =~ ^https?://[A-Za-z0-9.:_/-]+$ ]] || die "that base URL does not look like one"
    local mdflt=$MODEL
    [ -n "$mdflt" ] || { [ "$ENDPOINT" = anthropic ] && mdflt=claude-haiku-5-5 || mdflt=claude-haiku-5.5; }
    ask "Model id (as the endpoint names it; ours: claude-haiku-5.5, claude-sonnet-5.5, claude-opus-5.5, standard = Qwen (API))" "$mdflt"
    MODEL=$REPLY
    [[ $MODEL =~ ^[A-Za-z0-9._:/@-]{1,200}$ ]] || die "that model id has characters a model id does not have"
    printf 'API key for %s (input hidden, never stored): ' "$BASE_URL" >&2
    IFS= read -rs MDDR_K <&9 || MDDR_K=
    say ""
    [ -n "$MDDR_K" ] || die "no key given"
    { printf 'ENDPOINT=%q\nPROVIDER=%q\nBASE_URL=%q\nMODEL=%q\n' "$ENDPOINT" "$PROVIDER" "$BASE_URL" "$MODEL"; } > "$ACCESS_FILE"
}
check_access() {
    say "mddr: checking access with one small request to $BASE_URL (model $MODEL)"
    local res
    if res=$(printf '%s\n' "$MDDR_K" | "$DOCKER" run -i "${BASE[@]}" $(uid_flags) "$IMAGE" access \
            --provider "$PROVIDER" --base-url "$BASE_URL" --model "$MODEL"); then
        say "mddr: $res"
    else
        say "mddr: $res"
        die "the access check failed; nothing was started"
    fi
}
cmd_access() { ensure_image; ask_access; check_access; }

# ---- presets, cost and cap ----------------------------------------------------------------------------------------------
resolve_preset() {
    local lines
    lines=$("$DOCKER" run "${BASE[@]}" $(uid_flags) --network none "$IMAGE" resolve --endpoint "$ENDPOINT" --model "$MODEL")
    PRESET= REFERENCE= ROUTE= PRICE_IN= PRICE_OUT= CAP_PILOT= CAP_TEST= REFUSE_FIELDS= MAX_TOKENS_CAP=
    eval "$lines"
    if [ -z "$PRICE_IN" ] || [ -z "$PRICE_OUT" ]; then
        say "mddr: no listed price for $MODEL at this endpoint; enter the endpoint's price (USD per million tokens; 0 for your own server)"
        ask "Price per million prompt tokens" ""; PRICE_IN=$REPLY
        ask "Price per million completion tokens" ""; PRICE_OUT=$REPLY
    fi
    [[ $PRICE_IN =~ ^[0-9]+(\.[0-9]+)?$ && $PRICE_OUT =~ ^[0-9]+(\.[0-9]+)?$ ]] || die "prices must be numbers"
}
n_arms() { local IFS=,; set -- $ARMS; echo $#; }
default_cap() {   # kind -> our cap for this model, scaled by arms/2
    local base=$CAP_PILOT
    [ "$1" = test ] && base=$CAP_TEST
    awk -v b="$base" -v n="$(n_arms)" 'BEGIN { c = b * n / 2; if (c < b) c = b; printf "%.2f", c }'
}
confirm_cost() {   # kind runs
    local kind=$1 runs=$2 est
    est=$("$DOCKER" run "${BASE[@]}" $(uid_flags) --network none "$IMAGE" estimate --reference "$REFERENCE" \
          --kind "$kind" --arms "$ARMS" --runs "$runs" --price-in "$PRICE_IN" --price-out "$PRICE_OUT")
    EST_USD= EST_MIN= EST_BASIS=
    eval "$est"
    local dc
    dc=$(default_cap "$kind")
    say ""
    say "mddr: $kind: $runs runs (arms $ARMS) with $MODEL via $ENDPOINT"
    say "      projected: about \$$EST_USD and $EST_MIN min, one run at a time (from $EST_BASIS)"
    if [ -z "$CAP" ]; then
        if [ -n "$YES" ]; then CAP=$dc; else ask "Dollar cap for this batch (our cap for this model: \$$dc)" "$dc"; CAP=$REPLY; fi
    fi
    [[ $CAP =~ ^[0-9]+(\.[0-9]+)?$ ]] || die "the cap must be a number of dollars"
    say "      cap: \$$CAP (the forwarder refuses every request once the batch's spend reaches it; the batch then stops)"
    if [ -z "$YES" ]; then
        ask "Start? (y/N)" "N"
        case $REPLY in y|Y|yes|YES) ;; *) die "not started" ;; esac
    fi
}

# ---- one batch: forwarder + runner, then the scorer --------------------------------------------------------------------
NET= FW= FW_PID=
cleanup() {
    [ -n "$FW" ] && "$DOCKER" rm -f "$FW" >/dev/null 2>&1 || true
    [ -n "$FW_PID" ] && wait "$FW_PID" 2>/dev/null || true
    [ -n "$NET" ] && "$DOCKER" network rm "$NET" >/dev/null 2>&1 || true
    NET= FW= FW_PID=
}
trap cleanup EXIT
trap 'cleanup; exit 130' INT TERM HUP

new_token() { od -An -N24 -tx1 /dev/urandom | tr -d ' \n'; }

batch_dir() {   # kind -> path (new, or --resume)
    if [ -n "$RESUME" ]; then
        [ -d "$RESUME/_driver" ] || die "$RESUME is not a batch folder"
        (cd "$RESUME" && pwd); return
    fi
    local tag base d n=1
    tag=$(printf '%s' "$MODEL" | tr -c 'A-Za-z0-9.-' '_')
    base="$OUT/${1}_${tag}_${CODE}_$(date +%Y-%m-%d)"
    d=$base
    while [ -e "$d" ]; do n=$((n + 1)); d="${base}_$n"; done
    echo "$d"
}

start_forwarder() {   # bd fake(0|1)
    local bd=$1 fake=$2 id
    id=$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n')
    NET=mddr-int-$id FW=mddr-fw-$id
    "$DOCKER" network create --internal "$NET" >/dev/null
    mkdir -p "$bd/_forwarder"
    local sub=forward args=(--provider "$PROVIDER" --upstream "$BASE_URL")
    if [ "$fake" = 1 ]; then
        sub=fake-forward args=()
    fi
    [[ $BASE_URL == http://* ]] && [ "$fake" = 0 ] && args+=(--allow-http)
    "$DOCKER" create -i "${BASE[@]}" $(uid_flags) --name "$FW" --network bridge \
        -v "$bd/_forwarder:/fwlog" "$IMAGE" "$sub" ${args[@]+"${args[@]}"} --model "$MODEL" \
        --max-tokens-cap "$MAX_TOKENS_CAP" --refuse-fields "$REFUSE_FIELDS" --price-in "$PRICE_IN" \
        --price-out "$PRICE_OUT" --cap-usd "$CAP" --log /fwlog/forward.log >/dev/null
    "$DOCKER" network connect --alias mddr-fw "$NET" "$FW"
    printf '%s\n%s\n' "$MDDR_K" "$TOKEN" | "$DOCKER" start -ai "$FW" > "$bd/_forwarder/forwarder.out" 2>&1 &
    FW_PID=$!
    local i
    for i in $(seq 60); do
        grep -q 'listening on' "$bd/_forwarder/forwarder.out" 2>/dev/null && return 0
        kill -0 "$FW_PID" 2>/dev/null || break
        sleep 1
    done
    say "mddr: the forwarder did not start:"; sed 's/^/    /' "$bd/_forwarder/forwarder.out" >&2 || true
    return 1
}

run_batch() {   # kind fake(0|1) [task arm seed]
    local kind=$1 fake=$2 bd
    bd=$(batch_dir "$kind")
    mkdir -p "$bd/_driver"
    if [ -z "$RESUME" ]; then
        { printf 'KIND=%q\nCODE=%q\nARMS=%q\nENDPOINT=%q\nPROVIDER=%q\nBASE_URL=%q\nMODEL=%q\nCAP=%q\n' \
            "$kind" "$CODE" "$ARMS" "$ENDPOINT" "$PROVIDER" "$BASE_URL" "$MODEL" "$CAP"; } > "$bd/_driver/repro.env"
    fi
    say "mddr: batch folder $bd"
    "$DOCKER" run "${BASE[@]}" $(uid_flags) --network none -v "$bd:/out" "$IMAGE" model --provider "$PROVIDER" \
        --model "$MODEL" --preset "$PRESET" --price-in "$PRICE_IN" --price-out "$PRICE_OUT" --fw http://mddr-fw:30050 \
        --endpoint "$ENDPOINT" --upstream "$BASE_URL" --out /out/_driver/model.json >&2
    TOKEN=$(new_token)
    start_forwarder "$bd" "$fake" || die "no forwarder; nothing was run"
    local dargs=(--batch-dir /out --kind "$kind" --arms "$ARMS" --model-json /out/_driver/model.json --fw http://mddr-fw:30050)
    [ "$kind" = task ] && dargs+=(--task "$3" --seed "${5:-0}")
    local rc=0
    printf '%s\n' "$TOKEN" | "$DOCKER" run -i "${BASE[@]}" $(uid_flags) --network "$NET" \
        -v "$bd:/out" "$IMAGE" run "${dargs[@]}" || rc=$?
    TOKEN=
    cleanup
    say "mddr: the runs ended (driver exit $rc); scoring in a container with no network"
    score_batch "$bd"
    LAST_BATCH=$bd
    return 0
}
score_batch() {
    local bd=$1
    "$DOCKER" run "${BASE[@]}" $(uid_flags) --network none -v "$bd:/out" \
        -v "$ROOT/suite/private:/opt/mddr/project/suite/private:ro" \
        -v "$ROOT/harness/toy/private:/opt/mddr/project/harness/toy/private:ro" \
        "$IMAGE" score --batch-dir /out || say "mddr: scoring reported a problem (see the output above)"
}
need_private() {
    [ -d "$ROOT/suite/private" ] && [ -d "$ROOT/harness/toy/private" ] || \
        die "suite/private or harness/toy/private is missing: scoring needs the private task data"
}

# ---- levels ---------------------------------------------------------------------------------------------------------
paid_level() {   # kind runs [task arm seed]
    need_private
    ensure_image
    if [ -n "$RESUME" ]; then
        # shellcheck disable=SC1090
        . "$RESUME/_driver/repro.env"
        say "mddr: resuming $RESUME ($KIND, $MODEL, arms $ARMS)"
        ask_access_resume
    else
        ask_access
    fi
    check_access
    resolve_preset
    confirm_cost "$1" "$2"
    # run_batch takes (kind fake task arm seed): 0 = the real model through the forwarder. Passing "$@" here gave it the
    # run count as the fake flag, so a one-run batch (task t05 D1) went to the fake model and an http:// upstream lost
    # --allow-http (2026-12-07, found on the first self-hosted run).
    run_batch "$1" 0 "${@:3}"
    compare_batch "$LAST_BATCH"
}
ask_access_resume() {
    printf 'API key for %s (input hidden, never stored): ' "$BASE_URL" >&2
    IFS= read -rs MDDR_K <&9 || MDDR_K=
    say ""
    [ -n "$MDDR_K" ] || die "no key given"
}
count_runs() {   # kind -> number of runs
    local n
    n=$(n_arms)
    case $1 in
        toy) echo "$n" ;;
        task) echo "$n" ;;
        devpilot) echo $((14 * n)) ;;
        test) echo $((84 * n)) ;;
    esac
}
compare_batch() {
    local bd=$1 extra=()
    [ -n "$CHECK_DIR" ] && extra=(--check-dir /check) && local cmount=(-v "$(cd "$CHECK_DIR" && pwd):/check:ro")
    "$DOCKER" run "${BASE[@]}" $(uid_flags) --network none -v "$bd:/out" ${cmount[@]+"${cmount[@]}"} "$IMAGE" compare \
        --batch-dir /out --route "${ENDPOINT:-course}" ${extra[@]+"${extra[@]}"}
    say "mddr: written $bd/SUMMARY.md and $bd/compare.md"
}

cmd_check() {
    need_private
    ensure_image
    local cd="$OUT/check_$(date +%Y-%m-%d_%H%M%S)"
    mkdir -p "$cd"
    say "mddr: check, part 1: LAMMPS and three suite tasks, no network (about 10 minutes)"
    local rc1=0
    "$DOCKER" run "${BASE[@]}" $(uid_flags) --network none -v "$cd:/out" \
        -v "$ROOT/suite/private:/opt/mddr/project/suite/private:ro" "$IMAGE" check /out "${POS[@]+"${POS[@]}"}" || rc1=$?
    say "mddr: check, part 2: the toy task through the forwarder, the runner and the scorer, on the harness's fake model (\$0)"
    ENDPOINT=fake PROVIDER=openai BASE_URL=http://127.0.0.1:30051/v1 MODEL=fake-model PRESET=other PRICE_IN=0 PRICE_OUT=0
    CAP=1 REFUSE_FIELDS= MAX_TOKENS_CAP=32768 MDDR_K=not-a-key
    OUT=$cd
    run_batch toy 1     # every arm of --arms (default all four) on the fake model
    MDDR_K=
    local s="$LAST_BATCH/summary.json"
    "$DOCKER" run "${BASE[@]}" $(uid_flags) --network none -v "$LAST_BATCH:/out" -v "$cd:/check" "$IMAGE" shell -c \
        'python - <<EOF
import json, os, sys
s = json.load(open("/out/summary.json")) if os.path.exists("/out/summary.json") else {"batch": None, "runs": []}
runs = s["runs"]
ok = bool(runs) and all(r["counted"] and r["exit_status"] == "completed" for r in runs)
print("check: fake-model toy: %d run(s), %s" % (len(runs), "all completed, scored and counted" if ok else "NOT all completed and counted"))
c = json.load(open("/check/check.json")) if __import__("os").path.exists("/check/check.json") else {}
c["fake_toy"] = {"pass": ok, "batch": s["batch"], "runs": [(r["run"], r["exit_status"], r["counted"]) for r in runs]}
c["pass"] = bool(c.get("pass")) and ok
json.dump(c, open("/check/check.json", "w"), indent=2)
print("check: %s" % ("ALL PASS" if c["pass"] else "FAILED"))
sys.exit(0 if c["pass"] else 1)
EOF' || rc1=1
    say "mddr: check folder $cd (check.json; pass it to compare with --check)"
    [ $rc1 = 0 ] || return 1
}

menu() {
    say "MD Doctor reproduction kit"
    say "  1) check   no API: LAMMPS on this machine, three suite tasks, the harness on a fake model (~10 min, \$0)"
    say "  2) toy     the toy task under every arm, with your model (~3-5 min, cents)"
    say "  3) task    one task, one arm, one seed (~1-2 min)"
    say "  4) pilot   14 dev tasks x every arm, seed 0 (56 runs, ~40-50 min)"
    say "  5) test    28 test tasks x every arm x 3 seeds (336 runs, ~4-5 h)"
    say "  6) compare a finished batch with ours"
    say "  7) build   build the image only"
    ask "Choose" "1"
    case $REPLY in
        1) CMD=check ;; 2) CMD=toy ;; 3) CMD=task; ask "Task id (t01-t42)" "t40"; POS=("$REPLY"); ask "Arm" "D1"; POS+=("$REPLY") ;;
        4) CMD=pilot ;; 5) CMD=test ;; 6) CMD=compare; ask "Batch folder" ""; POS=("$REPLY") ;; 7) CMD=build ;;
        *) die "choose 1-7" ;;
    esac
}

[ "$CMD" = menu ] && menu
case $CMD in
    build) cmd_build ;;
    access) cmd_access ;;
    check) cmd_check ;;
    toy) paid_level toy "$(count_runs toy)" ;;
    task)
        [ ${#POS[@]} -ge 2 ] || die "usage: mddr.sh task <task id> <arm>[,<arm>...] [seed]"
        [[ ${POS[0]} =~ ^t[0-9]{2}$ ]] || die "a task id is t01 to t42"
        ARMS=${POS[1]}   # one arm, or several (D1,D2): one batch, one key prompt, the runs in turn
        [[ $ARMS =~ ^(B0|B1|D1|D2)(,(B0|B1|D1|D2))*$ ]] || die "the arm is one of B0 B1 D1 D2, or a comma list of them"
        paid_level task "$(count_runs task)" "${POS[0]}" "$ARMS" "${POS[2]:-0}" ;;
    pilot) paid_level devpilot "$(count_runs devpilot)" ;;
    test) paid_level test "$(count_runs test)" ;;
    compare)
        [ ${#POS[@]} -ge 1 ] || die "usage: mddr.sh compare <batch folder> [--check <check folder>]"
        ensure_image
        bd=$(cd "${POS[0]}" && pwd)
        [ -f "$bd/_driver/repro.env" ] && . "$bd/_driver/repro.env"
        compare_batch "$bd" ;;
    *) die "unknown command $CMD (build, access, check, toy, task, pilot, test, compare)" ;;
esac
