#!/usr/bin/env bash
# Phase 2 strict-only re-screen (issue #18, docs/research/phase2-strict-pilot-plan.md).
#   bash scripts/phase2-strict-pilot.sh OUT_DIR
# The #15 runner (phase2-sim-pilot.sh) restricted to arms A request_level_fifo and B footprint_fifo,
# on 30 fresh dev seeds (6-35):
# 1. pressure gate: request-level FIFO alone (configs/phase2-strict-pressure-check.toml); stop
#    (exit 2) unless it loses agent tasks to pool_exhausted at both rates; its lines into gate.txt;
# 2. the two-arm sweep (configs/phase2-strict-pilot.toml), 120 sweep runs;
# 3. two sensitivity copies, never used for selection: default simulator timing (D5) and a 10 s
#    median tool delay (D6), 120 sweep runs each;
# 4. the fixed scorer over every run and attempt, D4's strict step alone over the 30 seed averages
#    (SELECT: footprint_fifo | INCONCLUSIVE) and both sign checks, into score.txt, plus one full
#    per-seed score file per sensitivity sweep.
# OUT_DIR must not exist: every invocation is a fresh, complete measurement.
set -euo pipefail
OUT=${1:?usage: phase2-strict-pilot.sh OUT_DIR}
if [ -e "$OUT" ]; then echo "refusing: $OUT exists (use a new directory)" >&2; exit 1; fi
UV="python -m uv run"
SEEDS=30
mkdir -p "$OUT"
git rev-parse HEAD > "$OUT/commit.txt"
git diff --quiet HEAD -- src configs scripts || echo "WARNING: uncommitted changes under src/configs/scripts" | tee "$OUT/dirty.txt"

$UV agentserve sweep configs/phase2-strict-pressure-check.toml --out "$OUT/pressure"
# the gate lines go to stdout and to gate.txt; under pipefail a failed gate still stops the run
$UV python scripts/phase2_pilot_score.py "$OUT/pressure" --gate | tee "$OUT/gate.txt"

status=0
$UV agentserve sweep configs/phase2-strict-pilot.toml --out "$OUT/pilot" || status=$?
$UV agentserve sweep configs/phase2-strict-pilot-default-timing.toml --out "$OUT/pilot-default-timing" || status=$?
$UV agentserve sweep configs/phase2-strict-pilot-delay10.toml --out "$OUT/pilot-delay10" || status=$?
$UV python scripts/phase2_pilot_score.py "$OUT/pilot" --select-strict --seeds "$SEEDS" \
    --sensitivity "default-timing=$OUT/pilot-default-timing" \
    --sensitivity "delay-10s=$OUT/pilot-delay10" | tee "$OUT/score.txt" || status=$?
$UV python scripts/phase2_pilot_score.py "$OUT/pilot-default-timing" > "$OUT/score-default-timing.txt" || status=$?
$UV python scripts/phase2_pilot_score.py "$OUT/pilot-delay10" > "$OUT/score-delay10.txt" || status=$?
$UV agentserve report "$OUT/pilot" --out "$OUT/pilot/report" > /dev/null || status=$?
exit $status
