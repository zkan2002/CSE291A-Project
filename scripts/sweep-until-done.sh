#!/usr/bin/env bash
# Run a sweep on the pod until every sweep run is complete, unattended, then build its report.
# Run it inside tmux from the repo root:
#
#   bash scripts/sweep-until-done.sh CONFIG OUT
#
# What survives a crash (see "Crashes and checkpoints" in docs/sweeps.md):
# - A complete sweep run is a finished run directory and is never rerun.
# - A run that fails (a llama-server that crashes or exits early, a server that won't start)
#   is recorded in sweep.jsonl and retried on the next pass; the run in progress is the only
#   work lost, because a run is one measurement on fresh servers and is not resumed part-way.
# - Unloaded completion times are cached per agent task as each is measured.
#
# Leftover servers: the sweep refuses to start a run while a server answers on its port.
# Before the first pass this script refuses to start if one already answers (it may belong to
# another sweep). Between passes it stops only llama-servers this script's own sweep started
# (identified by an environment tag they inherit), never another sweep's.
#
# If the pod itself restarts, tmux goes with it: rerun this command and it resumes.
#
# PASSES (default 4) bounds the passes so a run that fails every time cannot loop forever;
# PAUSE_S (default 60) is the wait between passes. Exits 0 only if every sweep run is
# complete and the report was built.
set -uo pipefail

CONFIG="${1:?usage: sweep-until-done.sh CONFIG OUT}"
OUT="${2:?usage: sweep-until-done.sh CONFIG OUT}"
PASSES="${PASSES:-4}"
PAUSE_S="${PAUSE_S:-60}"
export PATH="$HOME/.local/bin:$PATH"
UV="${UV:-uv}"
trap 'echo "interrupted"; exit 130' INT TERM

export AGENTSERVE_SWEEP_TAG="sweep-until-done-$$-$(date +%s)"

SERVER=$($UV run python -c "
import sys, tomllib
server = tomllib.load(open(sys.argv[1], 'rb')).get('base', {}).get('server')
print(f\"{server.get('host', '127.0.0.1')}:{server.get('port', 8080)}\" if server else '')" "$CONFIG") \
    || { echo "cannot read $CONFIG"; exit 1; }

server_answers() {
    $UV run python -c "
import sys, httpx
try:
    httpx.get(f'http://{sys.argv[1]}/health', timeout=2.0)
except httpx.HTTPError:
    sys.exit(1)" "$SERVER"
}

stop_own_servers() {
    # llama-servers started by this script's sweep carry its tag in their environment
    local pid stopped=()
    for pid in $(pgrep -x llama-server); do
        if tr '\0' '\n' < "/proc/$pid/environ" 2> /dev/null | grep -qxF "AGENTSERVE_SWEEP_TAG=$AGENTSERVE_SWEEP_TAG"; then
            kill "$pid" 2> /dev/null && stopped+=("$pid")
        fi
    done
    [ "${#stopped[@]}" -eq 0 ] && return 0
    echo "stopped llama-server(s) left by a crashed run: ${stopped[*]}"
    sleep 5
    kill -9 "${stopped[@]}" 2> /dev/null || true
}

if [ -n "$SERVER" ] && server_answers; then
    echo "a server already answers at $SERVER: another sweep may be using this port." \
         "Stop it (or wait for that sweep) and rerun; this script only stops servers it started."
    exit 1
fi

status=1
for pass in $(seq 1 "$PASSES"); do
    echo "== pass $pass of $PASSES ($(date -u +%FT%TZ))"
    [ "$pass" -gt 1 ] && [ -n "$SERVER" ] && stop_own_servers
    $UV run agentserve sweep "$CONFIG" --out "$OUT"
    status=$?
    [ "$status" -eq 0 ] && break
    [ "$status" -ge 128 ] && exit "$status"  # killed or interrupted: stop, don't retry
    [ "$pass" -lt "$PASSES" ] && { echo "some sweep runs failed; next pass in ${PAUSE_S}s"; sleep "$PAUSE_S"; }
done

if [ "$status" -ne 0 ]; then
    echo "still incomplete after $PASSES passes; failures are in $OUT/sweep.jsonl:"
    $UV run agentserve sweep "$CONFIG" --out "$OUT" --dry-run | grep pending
fi
if ! $UV run agentserve report "$OUT" --out "$OUT/report"; then
    echo "the report failed"
    [ "$status" -eq 0 ] && status=1
fi
exit "$status"
