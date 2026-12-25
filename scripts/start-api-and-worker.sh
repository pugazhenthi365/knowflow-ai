#!/usr/bin/env bash
# For a single free instance: the API and the worker as two processes in one service.
# If either stops, the script stops both, so the platform restarts the service.
set -euo pipefail
scripts="$(cd "$(dirname "$0")" && pwd)"
"$scripts/start-api.sh" &
"$scripts/start-worker.sh" &
trap 'kill $(jobs -p) 2>/dev/null || true; wait' EXIT
trap 'exit 0' TERM INT
wait -n || true
exit 1
