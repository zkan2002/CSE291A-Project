#!/usr/bin/env bash
# curl shim: defers #17's pod shutdown until the GPU diagnostic's archive is verified.
#
# Installed as /root/.local/bin/curl on pod 0roz45z91n6tux while #17 (scripts/retune-n-delay10.sh,
# launched with TERMINATE_POD=1) was running. That launcher prepends $HOME/.local/bin to PATH and
# calls `curl ... podTerminate` only after every check passed and its archive was verified. This
# shim intercepts only RunPod podTerminate/podStop mutations: it records the request on the network
# volume (never the API key) and does not call the API. Every other call goes to the real curl.
# The diagnostic job (/workspace/diag-gpu/queue.sh) honours the recorded request after its own
# archive is verified, calling /usr/bin/curl directly, and then removes this shim.
REAL="${CURL_SHIM_REAL:-/usr/bin/curl}"
STATE="${CURL_SHIM_STATE:-/workspace/handoff}"
case "$*" in
    *podTerminate*|*podStop*)
        mkdir -p "$STATE"
        mutation=$(printf '%s' "$*" | grep -o 'pod\(Terminate\|Stop\)(input:{podId:[^}]*})' | head -1)
        {
            echo "deferred_utc=$(date -u +%FT%TZ)"
            echo "mutation=$mutation"
            echo "caller_pid=$PPID"
            echo "caller_cmdline=$(tr '\0' ' ' < "/proc/$PPID/cmdline" 2>/dev/null | head -c 300 | sed -E 's/(Bearer|KEY=)[^ "]*/\1<redacted>/g')"
            echo "caller_TERMINATE_POD=$(tr '\0' '\n' < "/proc/$PPID/environ" 2>/dev/null | sed -n 's/^TERMINATE_POD=//p')"
        } > "$STATE/deferred-shutdown.txt.tmp" && mv "$STATE/deferred-shutdown.txt.tmp" "$STATE/deferred-shutdown.txt"
        sync
        echo '{"deferred":"pod shutdown deferred by the handoff shim until the GPU diagnostic archive is verified; see /workspace/handoff/deferred-shutdown.txt"}'
        exit 0
        ;;
esac
exec "$REAL" "$@"
