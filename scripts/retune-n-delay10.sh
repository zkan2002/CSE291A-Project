#!/usr/bin/env bash
# Re-tune each FIFO baseline's best fixed N at a 10 s median tool delay (#17, Phase 2 D8) on the
# pod, gated on equivalence with machine B. Run inside tmux from the repo root, with machine B's
# Phase 1 sweep directory (at least its Stage C runs) on the pod:
#
#   bash scripts/retune-n-delay10.sh /workspace/results/phase1-dev-b /workspace/results/retune-n-d10
#
# 1. Checks that both configs' base equals machine B's (configs/phase1-dev-b.toml).
# 2. Stage C (configs/tool-delay-stage-c.toml) into OUT/stage-c, then agentserve.equivalence
#    against machine B; stops unless EQUIVALENT (OUT/stage-c/equivalence.txt). Task SLOs come
#    from this pod's own unloaded measurements: OUT starts with no unloaded-cache/ from elsewhere.
# 3. The re-tune sweep (configs/phase2-retune-n-delay10.toml, 100 runs) into OUT/sweep, with its
#    report in OUT/sweep/report.
# 4. best_n at 10 s: OUT/best-n.txt (every N with goodput +/- 95% CI, failure causes, late share,
#    CI overlaps, boundary flag) and OUT/best-n-grids.toml (each baseline at its 10 s best N at
#    rates 0.025, 0.05 and 0.1, with tool_delay = [10.0]: #16's 10 s grids).
# 5. Checks: Stage C EQUIVALENT, 5 + 100 sweep runs complete, the report and best_n outputs
#    present (OUT/checks.txt).
# 6. Archives OUT to BACKUPS (default /workspace/backups, on the network volume) as
#    retune-n-d10-<pod>-<UTC time>.tar.gz with a .sha256 and a per-file SHA-256 manifest, then reads
#    the archive back, checks its SHA-256 and extracts it to scratch to check every file. It
#    archives even if an earlier step failed, so whatever exists is preserved.
# 7. With TERMINATE_POD=1, and only if every step and check passed: terminates this pod through
#    the RunPod API (the network volume, holding results and archive, is kept). Otherwise the pod
#    is left running for inspection.
#
# Sweep steps use scripts/sweep-until-done.sh (retries failed runs; PASSES / PAUSE_S). Rerunning
# resumes: complete sweep runs are skipped, the checks and archive are redone.
set -uo pipefail

MACHINE_B="${1:?usage: retune-n-delay10.sh MACHINE_B_SWEEP_DIR OUT}"
OUT="${2:?usage: retune-n-delay10.sh MACHINE_B_SWEEP_DIR OUT}"
BACKUPS="${BACKUPS:-/workspace/backups}"
SCRATCH="${SCRATCH:-/root/retune-n-d10-verify}"   # container disk: scratch only, never the backup
STAGE_C_CONFIG=configs/tool-delay-stage-c.toml
SWEEP_CONFIG=configs/phase2-retune-n-delay10.toml
STAGE_C_NAME=task_level_fifo-n4-b16384-r0.1-resident
export PATH="$HOME/.local/bin:$PATH"
UV="${UV:-uv}"
HERE="$(cd "$(dirname "$0")" && pwd)"
trap 'echo "interrupted"; exit 130' INT TERM

log() { echo "$(date -u +%FT%TZ) $*"; }
pod_env() { tr '\0' '\n' < /proc/1/environ 2>/dev/null | sed -n "s/^$1=//p"; }
ok=1
fail() { log "FAIL $*"; echo "FAIL $*" >> "$OUT/checks.txt"; ok=0; }
pass() { log "PASS $*"; echo "PASS $*" >> "$OUT/checks.txt"; }

[ -d "$MACHINE_B/runs" ] || { echo "no runs/ under $MACHINE_B: copy machine B's sweep directory up first"; exit 1; }
mkdir -p "$OUT"
: > "$OUT/checks.txt"

log "== 1. configs share machine B's base"
$UV run python -c "
import sys, tomllib
b = tomllib.load(open('configs/phase1-dev-b.toml', 'rb'))['base']
bad = [p for p in sys.argv[1:] if tomllib.load(open(p, 'rb'))['base'] != b]
sys.exit(f'base differs from configs/phase1-dev-b.toml: {bad}' if bad else 0)" \
    "$STAGE_C_CONFIG" "$SWEEP_CONFIG" || exit 1

log "== 2. Stage C: equivalence with machine B"
if bash "$HERE/sweep-until-done.sh" "$STAGE_C_CONFIG" "$OUT/stage-c"; then
    $UV run python -m agentserve.equivalence "$MACHINE_B/runs" "$OUT/stage-c/runs" \
        --config "$STAGE_C_NAME" | tee "$OUT/stage-c/equivalence.txt"
    equivalence=${PIPESTATUS[0]}
else
    equivalence=1
    echo "Stage C incomplete" | tee "$OUT/stage-c/equivalence.txt"
fi

if [ "$equivalence" -eq 0 ]; then
    log "== 3. re-tune sweep"
    bash "$HERE/sweep-until-done.sh" "$SWEEP_CONFIG" "$OUT/sweep"
    sweep_status=$?
    log "sweep exit: $sweep_status"

    log "== 4. best N at 10 s"
    if [ -f "$OUT/sweep/report/configurations.csv" ]; then
        $UV run python -m agentserve.best_n "$OUT/sweep/report/configurations.csv" --tool-delay 10 \
            --rates 0.025 0.05 0.1 > "$OUT/best-n-grids.toml" 2> "$OUT/best-n.txt"
        best_n_status=$?
        cat "$OUT/best-n.txt"
    else
        best_n_status=1
    fi
else
    log "NOT EQUIVALENT to machine B (or Stage C incomplete): stopping before the re-tune sweep"
    sweep_status=skipped
    best_n_status=skipped
fi

log "== 5. checks"
complete() {  # complete CONFIG DIR -> "<complete> <expected>"
    $UV run python -c "
import sys
from pathlib import Path
from agentserve.sweep import load_sweep, run_status
status = run_status(load_sweep(Path(sys.argv[1])), Path(sys.argv[2]))
print(sum(done for _, done in status), len(status))" "$1" "$2" | tr -d '\r'
}
grep -qx "verdict: EQUIVALENT" "$OUT/stage-c/equivalence.txt" 2>/dev/null \
    && pass "Stage C verdict EQUIVALENT ($OUT/stage-c/equivalence.txt)" \
    || fail "Stage C verdict not EQUIVALENT ($OUT/stage-c/equivalence.txt)"
read -r done expected <<< "$(complete "$STAGE_C_CONFIG" "$OUT/stage-c")"
[ "$done" = 5 ] && [ "$expected" = 5 ] && pass "stage-c: $done of $expected sweep runs complete" \
    || fail "stage-c: ${done:-?} of ${expected:-?} sweep runs complete (expected 5)"
if [ -d "$OUT/sweep" ]; then
    read -r done expected <<< "$(complete "$SWEEP_CONFIG" "$OUT/sweep")"
else
    done=0 expected=100
fi
[ "$done" = 100 ] && [ "$expected" = 100 ] && pass "sweep: $done of $expected sweep runs complete" \
    || fail "sweep: ${done:-?} of ${expected:-?} sweep runs complete (expected 100)"
[ "$sweep_status" = 0 ] && pass "sweep-until-done exit 0" || fail "sweep-until-done exit $sweep_status"
for f in runs.csv configurations.csv classes.csv metrics.md; do
    [ -s "$OUT/sweep/report/$f" ] && pass "report has $f" || fail "report lacks $f"
done
[ "$best_n_status" = 0 ] && [ -s "$OUT/best-n-grids.toml" ] && grep -q "best N:" "$OUT/best-n.txt" \
    && pass "best_n at 10 s: $OUT/best-n.txt, $OUT/best-n-grids.toml" \
    || fail "best_n at 10 s (exit $best_n_status)"
if [ -d "$OUT/sweep/runs" ]; then
    partial=$(find "$OUT/sweep/runs" -maxdepth 1 -name "*.partial" | wc -l)
    log "failed or interrupted attempts kept as .partial: $partial (listed in $OUT/sweep/sweep.jsonl)"
fi

log "== 6. archive"
pod="$(pod_env RUNPOD_POD_ID)"
name="retune-n-d10-${pod:-nopod}-$(date -u +%Y%m%dT%H%M%SZ)"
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
    sleep 60
done
rm -rf "$SCRATCH"
[ "$archive_ok" = 1 ] && pass "backup VERIFIED $BACKUPS/$name.tar.gz sha256 $src_sha" \
    || fail "backup not verified ($BACKUPS/$name.tar.gz)"
cp "$OUT/checks.txt" "$BACKUPS/$name.checks.txt"

log "== 7. pod"
if [ "$ok" = 1 ] && [ "${TERMINATE_POD:-0}" = 1 ] && [ -n "$pod" ]; then
    log "every check passed: terminating pod $pod (the network volume is kept)"
    curl -s -m 60 https://api.runpod.io/graphql -H "Content-Type: application/json" \
        -H "Authorization: Bearer $(pod_env RUNPOD_API_KEY)" \
        -d "{\"query\":\"mutation { podTerminate(input:{podId:\\\"$pod\\\"}) }\"}"
    echo
elif [ "$ok" = 1 ]; then
    log "every check passed; pod left running (TERMINATE_POD is not 1)"
else
    log "some checks failed (see $OUT/checks.txt): pod left running for inspection"
fi
[ "$ok" = 1 ]
