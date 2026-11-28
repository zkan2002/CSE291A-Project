#!/usr/bin/env bash
# Phase 2 simulator pilot (docs/research/phase2-pilot-plan.md).
#   bash scripts/phase2-sim-pilot.sh OUT_DIR
# 1. pressure gate: request-level FIFO alone (configs/phase2-sim-pressure-check.toml); stop
#    (exit 2) unless it loses agent tasks to pool_exhausted at both rates; its lines into gate.txt;
# 2. the three-arm pilot sweep (configs/phase2-sim-pilot.toml), 30 sweep runs;
# 3. two sensitivity copies, never used for selection: default simulator timing (D5,
#    configs/phase2-sim-pilot-default-timing.toml) and a 10 s median tool delay (D6,
#    configs/phase2-sim-pilot-delay10.toml);
# 4. the fixed scorer over every run and attempt (ties, regressions, failures included), the
#    selection rule (SELECT: <arm> | INCONCLUSIVE) and both sign checks, into score.txt, plus one
#    full per-seed score file per sensitivity sweep.
# OUT_DIR must not exist: every invocation is a fresh, complete measurement.
set -euo pipefail
OUT=${1:?usage: phase2-sim-pilot.sh OUT_DIR}
if [ -e "$OUT" ]; then echo "refusing: $OUT exists (use a new directory)" >&2; exit 1; fi
UV="python -m uv run"
mkdir -p "$OUT"
git rev-parse HEAD > "$OUT/commit.txt"
git diff --quiet HEAD -- src configs scripts || echo "WARNING: uncommitted changes under src/configs/scripts" | tee "$OUT/dirty.txt"

$UV agentserve sweep configs/phase2-sim-pressure-check.toml --out "$OUT/pressure"
# the gate lines go to stdout and to gate.txt; under pipefail a failed gate still stops the run
$UV python scripts/phase2_pilot_score.py "$OUT/pressure" --gate | tee "$OUT/gate.txt"

status=0
$UV agentserve sweep configs/phase2-sim-pilot.toml --out "$OUT/pilot" || status=$?
# D5: the same 30 runs at default simulator timing, for the sign check only (never for selection)
$UV agentserve sweep configs/phase2-sim-pilot-default-timing.toml --out "$OUT/pilot-default-timing" || status=$?
# D6: the same 30 runs at a 10 s median tool delay (calibrated timing), for the sign check only
$UV agentserve sweep configs/phase2-sim-pilot-delay10.toml --out "$OUT/pilot-delay10" || status=$?
$UV python scripts/phase2_pilot_score.py "$OUT/pilot" --select \
    --sensitivity "default-timing=$OUT/pilot-default-timing" \
    --sensitivity "delay-10s=$OUT/pilot-delay10" | tee "$OUT/score.txt" || status=$?
$UV python scripts/phase2_pilot_score.py "$OUT/pilot-default-timing" > "$OUT/score-default-timing.txt" || status=$?
$UV python scripts/phase2_pilot_score.py "$OUT/pilot-delay10" > "$OUT/score-delay10.txt" || status=$?
$UV agentserve report "$OUT/pilot" --out "$OUT/pilot/report" > /dev/null || status=$?
# /autoresearch: configs/phase2-sim-arm.txt names the arm whose mean goodput is the logged metric
if [ -f configs/phase2-sim-arm.txt ]; then
  ARM=$(tr -d '[:space:]' < configs/phase2-sim-arm.txt)
  echo "ARM $ARM PRIMARY $($UV python scripts/phase2_pilot_score.py "$OUT/pilot" --print-primary "$ARM")"
fi
exit $status
