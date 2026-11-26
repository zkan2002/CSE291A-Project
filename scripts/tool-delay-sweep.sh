#!/usr/bin/env bash
# The tool-delay sweep on the pod, gated on equivalence with machine B. Run inside tmux from
# the repo root, with machine B's Phase 1 sweep directory on the pod (copy it up first):
#
#   bash scripts/tool-delay-sweep.sh /workspace/results/phase1-dev-b /workspace/results/tool-delay
#
# 1. Checks that both configs' base equals machine B's (configs/phase1-dev-b.toml): the 1 s
#    point and the equivalence check both rest on it.
# 2. Stage C (configs/tool-delay-stage-c.toml) into OUT/stage-c, then agentserve.equivalence
#    against machine B; stops unless EQUIVALENT (output in OUT/stage-c/equivalence.txt).
#    SAME_MACHINE_AS_B=1 skips this, only for machine B itself.
# 3. The delay sweep (configs/tool-delay-sweep.toml) into OUT/delays.
# 4. The delay report in OUT/report, from OUT/delays plus exactly the 20 machine-B runs that
#    match the delay grids at 1 s (the grids without their tool_delay axis). The Stage C runs
#    are never in it, so no configuration counts a seed twice.
#
# Each sweep step uses scripts/sweep-until-done.sh (retries failed runs, PASSES / PAUSE_S).
# Rerunning resumes; Stage C's complete runs are skipped and the check is repeated.
set -uo pipefail

MACHINE_B="${1:?usage: tool-delay-sweep.sh MACHINE_B_SWEEP_DIR OUT}"
OUT="${2:?usage: tool-delay-sweep.sh MACHINE_B_SWEEP_DIR OUT}"
STAGE_C_CONFIG=configs/tool-delay-stage-c.toml
DELAY_CONFIG=configs/tool-delay-sweep.toml
STAGE_C_NAME=task_level_fifo-n4-b16384-r0.1-resident
export PATH="$HOME/.local/bin:$PATH"
UV="${UV:-uv}"
HERE="$(cd "$(dirname "$0")" && pwd)"
trap 'echo "interrupted"; exit 130' INT TERM

[ -d "$MACHINE_B/runs" ] || { echo "no runs/ under $MACHINE_B: copy machine B's sweep directory up first"; exit 1; }

echo "== 1. configs share machine B's base"
$UV run python -c "
import sys, tomllib
b = tomllib.load(open('configs/phase1-dev-b.toml', 'rb'))['base']
bad = [p for p in sys.argv[1:] if tomllib.load(open(p, 'rb'))['base'] != b]
sys.exit(f'base differs from configs/phase1-dev-b.toml: {bad}' if bad else 0)" \
    "$STAGE_C_CONFIG" "$DELAY_CONFIG" || exit 1

if [ "${SAME_MACHINE_AS_B:-0}" = 1 ]; then
    echo "== 2. skipped: SAME_MACHINE_AS_B=1 (this is machine B)"
else
    echo "== 2. Stage C: equivalence with machine B"
    bash "$HERE/sweep-until-done.sh" "$STAGE_C_CONFIG" "$OUT/stage-c" || { echo "Stage C incomplete"; exit 1; }
    $UV run python -m agentserve.equivalence "$MACHINE_B/runs" "$OUT/stage-c/runs" \
        --config "$STAGE_C_NAME" | tee "$OUT/stage-c/equivalence.txt"
    if [ "${PIPESTATUS[0]}" -ne 0 ]; then
        echo "NOT EQUIVALENT to machine B: the 1 s runs cannot be pooled. Stopping before the delay" \
             "sweep; re-anchor the 1 s point on this pod (add tool_delay = [1.0] to the grids) or" \
             "use machine B."
        exit 1
    fi
fi

echo "== 3. delay sweep"
bash "$HERE/sweep-until-done.sh" "$DELAY_CONFIG" "$OUT/delays"
sweep_status=$?

echo "== 4. delay report with the matched 1 s runs from machine B"
mapfile -t matched < <($UV run python -c "
import sys
from agentserve.sweep import expand, load_sweep
sweep = load_sweep(sys.argv[1])
for grid in sweep['grid']:
    grid.pop('tool_delay', None)
for run in expand(sweep):
    print(run.name)" "$DELAY_CONFIG" | tr -d '\r')
[ "${#matched[@]}" -eq 20 ] || { echo "expected 20 matched 1 s runs, got ${#matched[@]}"; exit 1; }
dirs=()
for name in "${matched[@]}"; do
    [ -d "$MACHINE_B/runs/$name" ] || { echo "machine B lacks $name"; exit 1; }
    dirs+=("$MACHINE_B/runs/$name")
done
$UV run agentserve report "$OUT/delays" "${dirs[@]}" --out "$OUT/report" || { echo "the delay report failed"; exit 1; }
exit "$sweep_status"
