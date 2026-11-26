#!/usr/bin/env bash
# Phase 2 simulator pilot (docs/research/phase2-pilot-plan.md).
#   bash scripts/phase2-sim-pilot.sh OUT_DIR
# 1. pressure gate: request-level FIFO alone (configs/phase2-sim-pressure-check.toml); stop
#    (exit 2) unless it loses agent tasks to pool_exhausted at both rates;
# 2. the three-arm pilot sweep (configs/phase2-sim-pilot.toml), 30 sweep runs;
# 3. the same pilot at default simulator timing (configs/phase2-sim-pilot-default-timing.toml);
# 4. the fixed scorer over every run and attempt (ties, regressions, failures included), the
#    selection rule (SELECT: <arm> | INCONCLUSIVE) and the timing sign check, into score.txt.
# OUT_DIR must not exist: every invocation is a fresh, complete measurement.
set -euo pipefail
OUT=${1:?usage: phase2-sim-pilot.sh OUT_DIR}
if [ -e "$OUT" ]; then echo "refusing: $OUT exists (use a new directory)" >&2; exit 1; fi
UV="python -m uv run"
mkdir -p "$OUT"
git rev-parse HEAD > "$OUT/commit.txt"
git diff --quiet HEAD -- src configs scripts || echo "WARNING: uncommitted changes under src/configs/scripts" | tee "$OUT/dirty.txt"

$UV agentserve sweep configs/phase2-sim-pressure-check.toml --out "$OUT/pressure"
$UV python scripts/phase2_pilot_score.py "$OUT/pressure" --gate

status=0
$UV agentserve sweep configs/phase2-sim-pilot.toml --out "$OUT/pilot" || status=$?
# D5: the same 30 runs at default simulator timing, for the sign check only (never for selection)
$UV agentserve sweep configs/phase2-sim-pilot-default-timing.toml --out "$OUT/pilot-default-timing" || status=$?
$UV python scripts/phase2_pilot_score.py "$OUT/pilot" --select \
    --sensitivity "$OUT/pilot-default-timing" | tee "$OUT/score.txt" || status=$?
$UV python scripts/phase2_pilot_score.py "$OUT/pilot-default-timing" > "$OUT/score-default-timing.txt" || status=$?
$UV agentserve report "$OUT/pilot" --out "$OUT/pilot/report" > /dev/null || status=$?
# /autoresearch: configs/phase2-sim-arm.txt names the arm whose mean goodput is the logged metric
if [ -f configs/phase2-sim-arm.txt ]; then
  ARM=$(tr -d '[:space:]' < configs/phase2-sim-arm.txt)
  echo "ARM $ARM PRIMARY $($UV python scripts/phase2_pilot_score.py "$OUT/pilot" --print-primary "$ARM")"
fi
exit $status
