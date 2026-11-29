#!/usr/bin/env bash
# GPU strict-footprint diagnostic (docs/research/gpu-strict-diagnostic-plan.md): queued behind #17
# on the same pod (machine C), run exactly once, archived, then #17's pod-shutdown setting honoured.
# Run inside tmux from the diagnostic's own clone (never #17's checkout), so it survives disconnects:
#
#   tmux new-session -d -s diag "bash scripts/gpu-strict-diagnostic.sh queue 2>&1 | tee -a /workspace/diag-gpu/job.log"
#   bash scripts/gpu-strict-diagnostic.sh status      # one line: QUEUED / BLOCKED / RUNNING / ...
#   bash scripts/gpu-strict-diagnostic.sh resume      # after a crash of the job itself: resumes OUT
#
# queue:
# 1. Preflight: this pod and volume, a clean pre-registered checkout, the handoff shim in place.
# 2. Waits (polling every POLL_S) until #17's launcher (scripts/retune-n-delay10.sh) has exited.
#    Then requires: #17's checks.txt with no FAIL and PASS for Stage C EQUIVALENT, 5/5 Stage C runs,
#    100/100 sweep runs, sweep-until-done exit 0 and its backup VERIFIED; and re-verifies that
#    archive here (SHA-256 against its .sha256, then extracted and checked file by file against its
#    manifest). Then requires the GPU released: no llama-server, no GPU compute process, port free.
#    Any failure: BLOCKED (reason in STATE/status), keeps polling, never launches.
# 3. Launch, exactly once: STATE/started is created atomically (mkdir); OUT must not exist. Dry run
#    must list exactly 10 pending sweep runs. The sweep runs through sweep-until-done.sh (failed runs
#    retried, every attempt kept in sweep.jsonl and as .partial). Progress and an ETA, updated
#    from the first completed pair, go to STATE/progress.txt.
# 4. Simulator counterpart (CPU only, after the GPU runs), #18's scorer, the frozen analysis.
# 5. Checks into OUT/checks.txt; archive OUT + job state to BACKUPS, read back, verified.
# 6. Handoff: waits up to PULL_GRACE_S for the desktop to pull the archive (STATE/pulled.ok holding
#    its SHA-256). Then, only if #17 asked to terminate the pod (HANDOFF/deferred-shutdown.txt,
#    written by the curl shim when #17's own checks passed with TERMINATE_POD=1) and every
#    diagnostic check passed and the archive is verified: removes the shim and terminates the pod
#    (/usr/bin/curl, RunPod API). Otherwise the pod is left running, as #17 itself would.
set -uo pipefail

POD_ID=0roz45z91n6tux
VOLUME_ID=9ujewm26uh
R17_OUT="${R17_OUT:-/workspace/results/retune-n-d10}"   # overridable only to test the gate (check17)
# anchored to the launcher's own command line: tmux keeps the launch command in its server's argv
R17_PATTERN="${R17_PATTERN:-^(/usr/bin/|/bin/)?bash scripts/retune-n-delay10.sh}"   # overridable only to test the gate (check17)
BACKUPS=/workspace/backups
HANDOFF=/workspace/handoff
STATE=/workspace/diag-gpu
OUT=/workspace/results/gpu-strict-diag/run1
CONFIG=configs/gpu-strict-diagnostic.toml
SIM_CONFIG=configs/gpu-strict-diagnostic-sim.toml
SCRATCH=/root/diag-gpu-verify
POLL_S="${POLL_S:-300}"
PULL_GRACE_S="${PULL_GRACE_S:-3600}"
SHIM=/root/.local/bin/curl
export AGENTSERVE_ARTIFACTS=/workspace/artifacts-cu128
export PATH="$HOME/.local/bin:$PATH"
UV="${UV:-uv}"
MODE="${1:-queue}"
trap 'log "interrupted"; status "INTERRUPTED (resume with: bash scripts/gpu-strict-diagnostic.sh resume)"; exit 130' INT TERM

log() { echo "$(date -u +%FT%TZ) $*"; }
status() { mkdir -p "$STATE"; echo "$(date -u +%FT%TZ) $*" > "$STATE/status.tmp" && mv "$STATE/status.tmp" "$STATE/status"; log "STATUS $*"; }
pod_env() { tr '\0' '\n' < /proc/1/environ 2>/dev/null | sed -n "s/^$1=//p"; }
ok=1
fail() { log "FAIL $*"; echo "FAIL $*" >> "$OUT/checks.txt"; ok=0; }
pass() { log "PASS $*"; echo "PASS $*" >> "$OUT/checks.txt"; }

if [ "$MODE" = status ]; then cat "$STATE/status" 2>/dev/null || echo "no status"; cat "$STATE/progress.txt" 2>/dev/null; exit 0; fi
[ "$MODE" = queue ] || [ "$MODE" = resume ] || [ "$MODE" = check17 ] || { echo "usage: $0 queue|resume|status|check17"; exit 2; }
SCRATCH="$SCRATCH-$MODE"   # check17 never shares scratch with a running job

if [ "$MODE" != check17 ]; then  # check17 is read-only: no lock, no status, no preflight
mkdir -p "$STATE"
exec 9> /root/diag-gpu-queue.lock
flock -n 9 || { echo "another instance of this job is running"; exit 1; }

# ------------------------------------------------------------------ 1. preflight
[ "$(pod_env RUNPOD_POD_ID)" = "$POD_ID" ] || { status "FATAL: not pod $POD_ID"; exit 2; }
[ "$(pod_env RUNPOD_VOLUME_ID)" = "$VOLUME_ID" ] || { status "FATAL: not volume $VOLUME_ID"; exit 2; }
mount | grep -q " /workspace type fuse" || { status "FATAL: /workspace is not the network volume"; exit 2; }
[ "$(pwd)" != /workspace/CSE291A-Project ] || { status "FATAL: run from the diagnostic's own clone, not #17's checkout"; exit 2; }
git diff --quiet HEAD -- src configs scripts tests || { status "FATAL: uncommitted changes in the diagnostic checkout"; exit 2; }
git merge-base --is-ancestor "$(cat "$STATE/prereg-commit" 2>/dev/null || echo missing)" HEAD 2>/dev/null \
    || { status "FATAL: HEAD does not contain the pre-registration commit in $STATE/prereg-commit"; exit 2; }
log "preflight ok: pod $POD_ID, volume $VOLUME_ID, commit $(git rev-parse HEAD), mode $MODE"
fi

r17_ready() {  # sets R17_REASON; 0 only when #17 finished successfully and its archive re-verifies
    R17_REASON=""
    if pgrep -f "$R17_PATTERN" > /dev/null; then R17_REASON="#17 still running"; return 1; fi
    local c="$R17_OUT/checks.txt"
    [ -s "$c" ] || { R17_REASON="#17 exited without $c"; return 2; }
    grep -q "^FAIL" "$c" && { R17_REASON="#17 checks failed: $(grep '^FAIL' "$c" | head -3 | tr '\n' ';')"; return 2; }
    local need
    for need in "^PASS Stage C verdict EQUIVALENT" "^PASS stage-c: 5 of 5 sweep runs complete" \
                "^PASS sweep: 100 of 100 sweep runs complete" "^PASS sweep-until-done exit 0" "^PASS backup VERIFIED"; do
        grep -q "$need" "$c" || { R17_REASON="#17 checks lack '$need'"; return 2; }
    done
    R17_ARCHIVE=$(sed -n 's/^PASS backup VERIFIED \([^ ]*\) sha256 .*/\1/p' "$c" | tail -1)
    R17_SHA=$(sed -n 's/^PASS backup VERIFIED [^ ]* sha256 \([0-9a-f]*\).*/\1/p' "$c" | tail -1)
    case "$(basename "$R17_ARCHIVE")" in "retune-n-d10-$POD_ID-"*) ;; *) R17_REASON="#17 archive $R17_ARCHIVE is not from pod $POD_ID"; return 2;; esac
    [ "$(sha256sum "$R17_ARCHIVE" | cut -d' ' -f1)" = "$R17_SHA" ] || { R17_REASON="#17 archive sha256 mismatch"; return 2; }
    (cd "$(dirname "$R17_ARCHIVE")" && sha256sum --quiet -c "$(basename "$R17_ARCHIVE").sha256") \
        || { R17_REASON="#17 archive .sha256 does not check"; return 2; }
    rm -rf "$SCRATCH" && mkdir -p "$SCRATCH"
    if ! tar -C "$SCRATCH" -xzf "$R17_ARCHIVE" \
        || ! (cd "$SCRATCH" && sha256sum --quiet -c "${R17_ARCHIVE%.tar.gz}.manifest.sha256"); then
        rm -rf "$SCRATCH"; R17_REASON="#17 archive does not extract to its manifest"; return 2
    fi
    rm -rf "$SCRATCH"
    return 0
}

gpu_released() {
    GPU_REASON=""
    pgrep -x llama-server > /dev/null && { GPU_REASON="a llama-server is running"; return 1; }
    [ -z "$(nvidia-smi --query-compute-apps=pid --format=csv,noheader 2>/dev/null | tr -d ' \n')" ] \
        || { GPU_REASON="a GPU compute process is running"; return 1; }
    local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1 | tr -d ' ')
    [ "${used:-99999}" -lt 1000 ] || { GPU_REASON="GPU memory in use: ${used} MiB"; return 1; }
    (exec 3<>/dev/tcp/127.0.0.1/8094) 2>/dev/null && { GPU_REASON="port 8094 answers"; return 1; }
    return 0
}

if [ "$MODE" = check17 ]; then
    r17_ready; rc=$?
    echo "#17 gate: rc=$rc (0 ready, 1 running, 2 blocked) ${R17_REASON:-ready: archive $R17_ARCHIVE sha256 $R17_SHA}"
    gpu_released && echo "GPU: released" || echo "GPU: not released ($GPU_REASON)"
    exit "$rc"
fi

# ------------------------------------------------------------------ 2. wait for #17
if [ "$MODE" = queue ]; then
    [ -e "$STATE/started" ] && { status "REFUSED: already started once ($(cat "$STATE/started/info.txt" 2>/dev/null | head -1)); use resume"; exit 1; }
    last_beat=0
    while :; do
        r17_ready; rc=$?
        if [ $rc -eq 0 ]; then
            if gpu_released; then break; fi
            status "QUEUED: #17 done and verified; waiting for the GPU ($GPU_REASON)"
        elif [ $rc -eq 1 ]; then
            if [ $(( $(date +%s) - last_beat )) -ge 1800 ]; then
                status "QUEUED: $R17_REASON ($(tail -1 /workspace/retune-n-d10.log 2>/dev/null | cut -c1-80)); handoff shim $( [ -x "$SHIM" ] && echo armed || echo MISSING)"
                last_beat=$(date +%s)
            fi
        else
            status "BLOCKED: $R17_REASON (not launching; still polling in case #17 is rerun)"
        fi
        sleep "$POLL_S"
    done
    # ------------------------------------------------------------------ 3. launch, exactly once
    mkdir "$STATE/started" 2>/dev/null || { status "REFUSED: $STATE/started appeared concurrently"; exit 1; }
    [ -e "$OUT" ] && { status "REFUSED: $OUT exists (fresh output directory required)"; exit 1; }
    mkdir -p "$OUT/meta"
    {
        echo "started_utc=$(date -u +%FT%TZ) pod=$POD_ID commit=$(git rev-parse HEAD)"
        echo "r17_archive=$R17_ARCHIVE r17_sha256=$R17_SHA"
        echo "gpu=$(nvidia-smi --query-gpu=name,driver_version,memory.used --format=csv,noheader)"
    } > "$STATE/started/info.txt"
    cp "$STATE/started/info.txt" "$OUT/meta/launch.txt"
    cp "$R17_OUT/checks.txt" "$OUT/meta/r17-checks.txt"
    cp "$R17_OUT/stage-c/equivalence.txt" "$OUT/meta/r17-stage-c-equivalence.txt"
    cp "$HANDOFF/deferred-shutdown.txt" "$OUT/meta/r17-deferred-shutdown.txt" 2>/dev/null \
        || echo "none: #17 did not request pod termination" > "$OUT/meta/r17-deferred-shutdown.txt"
    git rev-parse HEAD > "$OUT/commit.txt"
    cp "$STATE/prereg-commit" "$OUT/meta/prereg-commit.txt"
else
    [ -d "$STATE/started" ] && [ -d "$OUT" ] || { status "REFUSED: resume needs an earlier start ($STATE/started, $OUT)"; exit 1; }
    gpu_released || { status "REFUSED: GPU not released ($GPU_REASON)"; exit 1; }
    log "resuming into $OUT (complete runs are kept, failed attempts stay in sweep.jsonl)"
    echo "resumed_utc=$(date -u +%FT%TZ) commit=$(git rev-parse HEAD)" >> "$OUT/meta/launch.txt"
fi
: > "$OUT/checks.txt"

pending=$($UV run agentserve sweep "$CONFIG" --out "$OUT/sweep" --dry-run | grep -c "^pending")
complete_before=$($UV run agentserve sweep "$CONFIG" --out "$OUT/sweep" --dry-run | grep -c "^complete")
[ $(( pending + complete_before )) -eq 10 ] || { status "FATAL: dry run lists $pending pending + $complete_before complete, not 10"; exit 1; }
log "dry run: $pending pending, $complete_before complete, 10 in all"

progress() {  # background: completed runs, elapsed, ETA from completed pairs
    local t0 n
    t0=$(date +%s)
    while :; do
        n=$(find "$OUT/sweep/runs" -mindepth 1 -maxdepth 1 -type d ! -name "*.partial" 2>/dev/null | wc -l)
        local el=$(( $(date +%s) - t0 )) eta="after the first pair"
        local done_now=$(( n - complete_before ))
        [ "$done_now" -ge 2 ] && eta="$(( el * (10 - n) / done_now / 60 )) min left (from $done_now runs this launch, $(( el / done_now / 60 )) min/run incl. unloaded)"
        echo "$(date -u +%FT%TZ) $n of 10 complete; elapsed $(( el / 60 )) min this launch; ETA $eta" > "$STATE/progress.txt"
        [ "$n" -ge 10 ] && break
        sleep 60
    done
}
status "RUNNING: GPU diagnostic sweep into $OUT/sweep"
progress & PROGRESS_PID=$!

PASSES=4 PAUSE_S=60 bash scripts/sweep-until-done.sh "$CONFIG" "$OUT/sweep"
sweep_status=$?
kill "$PROGRESS_PID" 2>/dev/null
log "sweep exit: $sweep_status"
[ "$sweep_status" -ge 128 ] && { status "INTERRUPTED: sweep exit $sweep_status (resume with: bash scripts/gpu-strict-diagnostic.sh resume)"; exit "$sweep_status"; }

# ------------------------------------------------------------------ 4. simulator counterpart and analysis
status "ANALYSING"
$UV run agentserve sweep "$SIM_CONFIG" --out "$OUT/sim" > "$OUT/sim.log" 2>&1; sim_status=$?
$UV run python scripts/phase2_pilot_score.py "$OUT/sweep" > "$OUT/score-gpu.txt" 2>&1; score_status=$?
$UV run python scripts/gpu_strict_diagnostic.py "$OUT/sweep" "$OUT/sim" > "$OUT/analysis.txt" 2>&1; analysis_status=$?
cat "$OUT/analysis.txt"

# ------------------------------------------------------------------ 5. checks and archive
complete() {
    $UV run python -c "
import sys
from pathlib import Path
from agentserve.sweep import load_sweep, run_status
s = run_status(load_sweep(Path(sys.argv[1])), Path(sys.argv[2]))
print(sum(d for _, d in s), len(s))" "$1" "$2" | tr -d '\r'
}
read -r d e <<< "$(complete "$CONFIG" "$OUT/sweep")"
[ "$d" = 10 ] && [ "$e" = 10 ] && pass "GPU sweep: $d of $e runs complete" || fail "GPU sweep: ${d:-?} of ${e:-?} runs complete"
[ "$sweep_status" = 0 ] && pass "sweep-until-done exit 0" || fail "sweep-until-done exit $sweep_status"
read -r d e <<< "$(complete "$SIM_CONFIG" "$OUT/sim")"
[ "$d" = 10 ] && [ "$sim_status" = 0 ] && pass "simulator counterpart: $d of $e runs complete" || fail "simulator counterpart: ${d:-?} of ${e:-?} (exit $sim_status)"
[ "$score_status" = 0 ] && pass "#18 scorer on the GPU sweep" || fail "#18 scorer exit $score_status"
[ "$analysis_status" = 0 ] && pass "frozen analysis (analysis.txt)" || fail "frozen analysis exit $analysis_status"
$UV run python -c "
import json, sys
from pathlib import Path
bad = [p.name for p in Path(sys.argv[1]).glob('runs/*') if p.is_dir() and not p.name.endswith('.partial')
       and json.loads((p / 'config.json').read_text())['run'].get('split', 'dev') != 'dev']
sys.exit(f'non-dev runs: {bad}' if bad else 0)" "$OUT/sweep" && pass "every run split = dev" || fail "a run is not split = dev"
partial=$(find "$OUT/sweep/runs" -maxdepth 1 -name "*.partial" 2>/dev/null | wc -l)
log "failed or interrupted attempts kept as .partial: $partial (all attempts in $OUT/sweep/sweep.jsonl)"

status "ARCHIVING"
name="gpu-strict-diag-$POD_ID-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$BACKUPS"
cp "$STATE/job.log" "$OUT/meta/job.log" 2>/dev/null
cp "$STATE/progress.txt" "$OUT/meta/progress.txt" 2>/dev/null
cp "$HANDOFF/curl-shim.sh" "$OUT/meta/curl-shim.sh" 2>/dev/null
archive_ok=0
for attempt in 1 2 3; do
    (cd "$(dirname "$OUT")" && find "$(basename "$OUT")" -type f -print0 | sort -z | xargs -0 sha256sum) \
        > "$BACKUPS/$name.manifest.sha256" || continue
    src_sha=$(tar -C "$(dirname "$OUT")" -czf - "$(basename "$OUT")" | tee "$BACKUPS/$name.tar.gz" | sha256sum | cut -d' ' -f1) || continue
    read_sha=$(sha256sum "$BACKUPS/$name.tar.gz" | cut -d' ' -f1)
    rm -rf "$SCRATCH" && mkdir -p "$SCRATCH"
    if [ "$src_sha" = "$read_sha" ] && tar -C "$SCRATCH" -xzf "$BACKUPS/$name.tar.gz" \
        && (cd "$SCRATCH" && sha256sum --quiet -c "$BACKUPS/$name.manifest.sha256"); then
        echo "$src_sha  $name.tar.gz" > "$BACKUPS/$name.tar.gz.sha256"
        archive_ok=1
        break
    fi
    log "archive attempt $attempt failed verification; retrying"
    sleep 60
done
rm -rf "$SCRATCH"
[ "$archive_ok" = 1 ] && pass "backup VERIFIED $BACKUPS/$name.tar.gz sha256 $src_sha" || fail "backup not verified ($BACKUPS/$name.tar.gz)"
cp "$OUT/checks.txt" "$BACKUPS/$name.checks.txt"
echo "$BACKUPS/$name.tar.gz ${src_sha:-}" > "$STATE/archive.txt"
sync

# ------------------------------------------------------------------ 6. handoff
if [ "$archive_ok" = 1 ]; then
    status "ARCHIVED: $name.tar.gz sha256 $src_sha; waiting up to $(( PULL_GRACE_S / 60 )) min for the desktop pull"
    waited=0
    until grep -qx "$src_sha" "$STATE/pulled.ok" 2>/dev/null || [ "$waited" -ge "$PULL_GRACE_S" ]; do sleep 30; waited=$(( waited + 30 )); done
    grep -qx "$src_sha" "$STATE/pulled.ok" 2>/dev/null && log "desktop pull acknowledged" || log "no desktop pull within the grace period; the archive stays on volume $VOLUME_ID"
fi
if [ -s "$HANDOFF/deferred-shutdown.txt" ] && grep -q "$POD_ID" "$HANDOFF/deferred-shutdown.txt" \
    && [ "$ok" = 1 ] && [ "$archive_ok" = 1 ]; then
    status "DONE: every check passed, archive verified; honouring #17's TERMINATE_POD=1: terminating pod $POD_ID"
    rm -f "$SHIM"
    for i in 1 2 3; do
        r=$(/usr/bin/curl -s -m 60 https://api.runpod.io/graphql -H "Content-Type: application/json" \
            -H "Authorization: Bearer $(pod_env RUNPOD_API_KEY)" \
            -d "{\"query\":\"mutation { podTerminate(input:{podId:\\\"$POD_ID\\\"}) }\"}")
        log "terminate attempt $i: $r"
        echo "$r" | grep -q '"errors"' || exit 0
        sleep 60
    done
    status "DONE but TERMINATION FAILED: pod left running"
elif [ "$ok" = 1 ] && [ "$archive_ok" = 1 ]; then
    rm -f "$SHIM"
    status "DONE: every check passed, archive verified; #17 did not request termination, pod left running"
else
    status "DONE WITH FAILURES: see $OUT/checks.txt; pod left running for inspection (shim kept)"
fi
[ "$ok" = 1 ]
