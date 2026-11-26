#!/usr/bin/env bash
# Copy a sweep's results from the pod to this machine on a schedule, so a pod that dies with
# its container disk (no network volume) loses at most one interval of complete runs. Run it
# on the desktop (Git Bash works: it needs only ssh and tar) and leave it running:
#
#   bash scripts/pull-results.sh 'root@HOST -p PORT -i ~/.ssh/id_ed25519' \
#       /workspace/results/tool-delay results/tool-delay [INTERVAL_MIN]
#
# Each pull copies only the complete run directories not already here (a complete run is
# never changed again), plus sweep.json, sweep.jsonl and the unloaded cache, which are
# replaced. Unfinished runs (*.partial) are never copied. A pull goes through a staging
# directory and lands only once the whole transfer succeeded, so a dropped connection never
# leaves a half-copied run that looks complete. INTERVAL_MIN defaults to 30; 0 pulls once
# and exits non-zero if that pull failed.
set -uo pipefail

POD="${1:?usage: pull-results.sh 'USER@HOST [ssh options]' REMOTE_OUT LOCAL_OUT [INTERVAL_MIN]}"
REMOTE="${2:?usage: pull-results.sh POD REMOTE_OUT LOCAL_OUT [INTERVAL_MIN]}"
LOCAL="${3:?usage: pull-results.sh POD REMOTE_OUT LOCAL_OUT [INTERVAL_MIN]}"
INTERVAL_MIN="${4:-30}"
SSH="${SSH:-ssh -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=30}"

remote() { $SSH $POD "$1"; }  # POD unquoted on purpose: it carries ssh options

pull_once() {
    local names missing=() staging="$LOCAL/.pull-staging"
    names=$(remote "ls -1 '$REMOTE/runs' 2> /dev/null") || { echo "cannot list $REMOTE/runs"; return 1; }
    mkdir -p "$LOCAL/runs"
    for name in $names; do
        case "$name" in *.partial) continue ;; esac
        [ -d "$LOCAL/runs/$name" ] || missing+=("runs/$name")
    done
    rm -rf "$staging" && mkdir -p "$staging"
    if ! remote "cd '$REMOTE' && tar -cz --exclude='*.tmp' sweep.json sweep.jsonl unloaded-cache ${missing[*]:-}" \
            | tar -xz -C "$staging"; then
        echo "transfer failed; nothing changed here, retrying next pull"
        rm -rf "$staging"
        return 1
    fi
    for path in "${missing[@]}"; do mv "$staging/$path" "$LOCAL/runs/"; done
    for path in sweep.json sweep.jsonl unloaded-cache; do
        [ -e "$staging/$path" ] || continue
        rm -rf "${LOCAL:?}/$path" && mv "$staging/$path" "$LOCAL/$path"
    done
    rm -rf "$staging"
    echo "$(date +%T) pulled ${#missing[@]} new run(s); $(ls -1 "$LOCAL/runs" | wc -l) complete here"
}

if [ "$INTERVAL_MIN" = 0 ]; then
    pull_once  # one pull: its status is the script's
    exit
fi
while true; do
    pull_once  # a failed pull is retried at the next interval
    sleep $((INTERVAL_MIN * 60))
done
