#!/usr/bin/env bash
# Phase 2 TTL-retained pilot (docs/research/phase2-ttl-pilot-plan.md).
#   bash scripts/phase2-ttl-pilot.sh OUT_DIR
# The #18 runner (phase2-strict-pilot.sh) with a third arm, D footprint_ttl_fifo, beside
# A request_level_fifo and B footprint_fifo, on 30 fresh dev seeds (36-65):
# 1. pressure gate: request-level FIFO alone (configs/phase2-ttl-pressure-check.toml); stop
#    (exit 2) unless it loses agent tasks to pool_exhausted at both rates; its lines into gate.txt;
# 2. the three-arm sweep (configs/phase2-ttl-pilot.toml), 180 sweep runs;
# 3. two sensitivity copies, never used for selection: default simulator timing (D5) and a 10 s
#    median tool delay (D6), 180 sweep runs each;
# 4. the fixed scorer over every run and attempt: D4's strict step applied to D vs A over the 30
#    seed averages (SELECT: footprint_ttl_fifo | INCONCLUSIVE), D vs B reported (P4.2), and the
#    sign checks, into score.txt, plus one full per-seed score file per sensitivity sweep.
# OUT_DIR must not exist: every invocation is a fresh, complete measurement.
set -euo pipefail
OUT=${1:?usage: phase2-ttl-pilot.sh OUT_DIR}
if [ -e "$OUT" ]; then echo "refusing: $OUT exists (use a new directory)" >&2; exit 1; fi
UV="python -m uv run"
SEEDS=30
mkdir -p "$OUT"
git rev-parse HEAD > "$OUT/commit.txt"
git diff --quiet HEAD -- src configs scripts || echo "WARNING: uncommitted changes under src/configs/scripts" | tee "$OUT/dirty.txt"

$UV agentserve sweep configs/phase2-ttl-pressure-check.toml --out "$OUT/pressure"
# the gate lines go to stdout and to gate.txt; under pipefail a failed gate still stops the run
$UV python scripts/phase2_pilot_score.py "$OUT/pressure" --gate | tee "$OUT/gate.txt"

status=0
$UV agentserve sweep configs/phase2-ttl-pilot.toml --out "$OUT/pilot" || status=$?
$UV agentserve sweep configs/phase2-ttl-pilot-default-timing.toml --out "$OUT/pilot-default-timing" || status=$?
$UV agentserve sweep configs/phase2-ttl-pilot-delay10.toml --out "$OUT/pilot-delay10" || status=$?
$UV python scripts/phase2_pilot_score.py "$OUT/pilot" --select-ttl --seeds "$SEEDS" \
    --sensitivity "default-timing=$OUT/pilot-default-timing" \
    --sensitivity "delay-10s=$OUT/pilot-delay10" | tee "$OUT/score.txt" || status=$?
$UV python scripts/phase2_pilot_score.py "$OUT/pilot-default-timing" > "$OUT/score-default-timing.txt" || status=$?
$UV python scripts/phase2_pilot_score.py "$OUT/pilot-delay10" > "$OUT/score-delay10.txt" || status=$?
$UV agentserve report "$OUT/pilot" --out "$OUT/pilot/report" > /dev/null || status=$?
exit $status
