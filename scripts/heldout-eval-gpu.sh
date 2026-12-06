#!/usr/bin/env bash
# Held-out GPU evaluation (docs/research/heldout-eval-plan.md) on one RunPod RTX 2000 Ada pod.
# Run inside tmux from the repo root, at the pre-registration commit or later, with machine B's
# Phase 1 Stage C runs on the pod:
#
#   tmux new-session -d -s eval "bash scripts/heldout-eval-gpu.sh /workspace/phase1-dev-b /workspace/results/heldout-eval 2>&1 | tee -a /workspace/heldout-eval.log"
#
# 1. Stage C (configs/tool-delay-stage-c.toml) into OUT/stage-c, then agentserve.equivalence
#    against machine B; stops unless EQUIVALENT. Task SLOs come from this pod's own unloaded
#    measurements.
# 2. The 10 s grid (configs/heldout-gpu/d10-s1..5.toml) into OUT/d10, then the 1 s grid
#    (configs/heldout-gpu/d1-s1..5.toml) into OUT/d1, one seed triple (A, T, S) at a time.
#    Before each triple the BUDGET GUARD stops the evaluation (never mid-triple) if the file
#    OUT/STOP exists, or if the account balance (RunPod API, the pod's own key) is below
#    COST_PER_HR x the triple's estimated hours x 1.3 + RESERVE_USD. A balance that cannot be
#    read leaves only the STOP file (the desktop watches the balance too).
# 3. agentserve report for each grid; OUT/checks.txt (Stage C verdict, complete triples per grid,
#    which triples the guard skipped).
# 4. Archives OUT to BACKUPS as heldout-eval-<pod>-<UTC>.tar.gz with .sha256 and a per-file
#    manifest, reads it back and verifies it. The pod is never terminated here: the desktop pulls
#    the archive, verifies it and then terminates the pod.
set -uo pipefail

MACHINE_B="${1:?usage: heldout-eval-gpu.sh MACHINE_B_SWEEP_DIR OUT}"
OUT="${2:?usage: heldout-eval-gpu.sh MACHINE_B_SWEEP_DIR OUT}"
BACKUPS="${BACKUPS:-/workspace/backups}"
SCRATCH="${SCRATCH:-/root/heldout-eval-verify}"
COST_PER_HR="${COST_PER_HR:-0.24}"
RESERVE_USD="${RESERVE_USD:-0.40}"
STAGE_C_CONFIG=configs/tool-delay-stage-c.toml
STAGE_C_NAME=task_level_fifo-n4-b16384-r0.1-resident
export PATH="$HOME/.local/bin:$PATH"
export AGENTSERVE_ARTIFACTS="${AGENTSERVE_ARTIFACTS:-/workspace/artifacts}"
UV="${UV:-uv}"
HERE="$(cd "$(dirname "$0")" && pwd)"
trap 'echo "interrupted"; exit 130' INT TERM

log() { echo "$(date -u +%FT%TZ) $*"; }
pod_env() { tr '\0' '\n' < /proc/1/environ 2>/dev/null | sed -n "s/^$1=//p"; }
ok=1
fail() { log "FAIL $*"; echo "FAIL $*" >> "$OUT/checks.txt"; ok=0; }
pass() { log "PASS $*"; echo "PASS $*" >> "$OUT/checks.txt"; }
note() { log "NOTE $*"; echo "NOTE $*" >> "$OUT/checks.txt"; }

[ -d "$MACHINE_B/runs" ] || { echo "no runs/ under $MACHINE_B: copy machine B's sweep directory up first"; exit 1; }
git diff --quiet HEAD -- src configs scripts tests || { echo "uncommitted changes in src/configs/scripts/tests"; exit 1; }
mkdir -p "$OUT"
: > "$OUT/checks.txt"
git rev-parse HEAD > "$OUT/commit.txt"

balance() {  # prints the account balance in USD, or nothing
    curl -s -m 30 https://api.runpod.io/graphql -H "Content-Type: application/json" \
        -H "Authorization: Bearer $(pod_env RUNPOD_API_KEY)" \
        -d '{"query":"query { myself { clientBalance } }"}' 2>/dev/null \
        | sed -n 's/.*"clientBalance":\([0-9.]*\).*/\1/p'
}

guard() {  # guard HOURS -> 0 if the next triple may start
    [ -e "$OUT/STOP" ] && { log "STOP file present"; return 1; }
    local b need
    b="$(balance)"
    if [ -z "$b" ]; then log "balance unreadable; relying on the STOP file"; return 0; fi
    need=$(awk -v r="$COST_PER_HR" -v h="$1" -v m="$RESERVE_USD" 'BEGIN { printf "%.2f", r * h * 1.3 + m }')
    log "balance \$$b, next triple needs \$$need"
    awk -v b="$b" -v n="$need" 'BEGIN { exit !(b >= n) }'
}

log "== 1. Stage C: equivalence with machine B"
if bash "$HERE/sweep-until-done.sh" "$STAGE_C_CONFIG" "$OUT/stage-c"; then
    $UV run python -m agentserve.equivalence "$MACHINE_B/runs" "$OUT/stage-c/runs" \
        --config "$STAGE_C_NAME" | tee "$OUT/stage-c/equivalence.txt"
    equivalence=${PIPESTATUS[0]}
else
    equivalence=1
    echo "Stage C incomplete" | tee "$OUT/stage-c/equivalence.txt"
fi
grep -qx "verdict: EQUIVALENT" "$OUT/stage-c/equivalence.txt" 2>/dev/null \
    && pass "Stage C verdict EQUIVALENT ($OUT/stage-c/equivalence.txt)" \
    || fail "Stage C verdict not EQUIVALENT ($OUT/stage-c/equivalence.txt)"

stopped=0
if [ "$equivalence" -eq 0 ]; then
    for grid in d10:2.4 d1:1.1; do
        d="${grid%%:*}" hours="${grid##*:}"
        for s in 1 2 3 4 5; do
            if [ "$stopped" = 1 ] || ! guard "$hours"; then
                stopped=1
                note "budget guard: $d seed $s not run"
                continue
            fi
            log "== 2. $d seed $s"
            bash "$HERE/sweep-until-done.sh" "configs/heldout-gpu/$d-s$s.toml" "$OUT/$d" \
                || fail "$d seed $s: sweep-until-done exit $?"
        done
    done
else
    log "NOT EQUIVALENT to machine B (or Stage C incomplete): no evaluation run"
fi

log "== 3. reports and checks"
complete() {  # complete CONFIG DIR -> "<complete> <expected>"
    $UV run python -c "
import sys
from pathlib import Path
from agentserve.sweep import load_sweep, run_status
status = run_status(load_sweep(Path(sys.argv[1])), Path(sys.argv[2]))
print(sum(done for _, done in status), len(status))" "$1" "$2" | tr -d '\r'
}
for d in d10 d1; do
    [ -d "$OUT/$d/runs" ] || { note "$d: no runs"; continue; }
    $UV run agentserve report "$OUT/$d" --out "$OUT/$d/report" > "$OUT/$d/report.log" 2>&1 \
        || fail "$d: report failed (see $OUT/$d/report.log)"
    for s in 1 2 3 4 5; do
        read -r done expected <<< "$(complete "configs/heldout-gpu/$d-s$s.toml" "$OUT/$d")"
        [ "$done" = 3 ] && pass "$d seed $s: 3 of 3 runs complete" || note "$d seed $s: ${done:-?} of 3 runs complete"
    done
    partial=$(find "$OUT/$d/runs" -maxdepth 1 -name "*.partial" | wc -l)
    note "$d: failed or interrupted attempts kept as .partial: $partial"
done

log "== 4. archive"
pod="$(pod_env RUNPOD_POD_ID)"
name="heldout-eval-${pod:-nopod}-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$BACKUPS"
archive_ok=0
for attempt in 1 2 3; do
    (cd "$(dirname "$OUT")" && find "$(basename "$OUT")" -type f -print0 | sort -z \
        | xargs -0 sha256sum) > "$BACKUPS/$name.manifest.sha256" || continue
    src_sha=$(tar -C "$(dirname "$OUT")" -czf - "$(basename "$OUT")" \
        | tee "$BACKUPS/$name.tar.gz" | sha256sum | cut -d' ' -f1) || continue
    read_sha=$(sha256sum "$BACKUPS/$name.tar.gz" | cut -d' ' -f1)
    rm -rf "$SCRATCH" && mkdir -p "$SCRATCH"
    if [ "$src_sha" = "$read_sha" ] && tar -C "$SCRATCH" -xzf "$BACKUPS/$name.tar.gz" \
        && (cd "$SCRATCH" && sha256sum --quiet -c "$BACKUPS/$name.manifest.sha256"); then
        echo "$src_sha  $name.tar.gz" > "$BACKUPS/$name.tar.gz.sha256"
        archive_ok=1
        break
    fi
    log "archive attempt $attempt failed verification; retrying"
    sleep 30
done
rm -rf "$SCRATCH"
[ "$archive_ok" = 1 ] && pass "backup VERIFIED $BACKUPS/$name.tar.gz sha256 $src_sha" \
    || fail "backup not verified ($BACKUPS/$name.tar.gz)"
cp "$OUT/checks.txt" "$BACKUPS/$name.checks.txt"
echo "$name" > "$BACKUPS/LATEST"
log "DONE ok=$ok archive=$name"
[ "$ok" = 1 ]
