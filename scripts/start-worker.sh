#!/usr/bin/env bash
# Production start command of the worker. It refuses to start until the migrations are applied,
# so it waits for the API's deployment to finish them.
set -euo pipefail
cd "$(dirname "$0")/../apps/worker"
for _ in $(seq 1 30); do
  if (cd ../api && uv run --no-sync alembic current 2>/dev/null | grep -q "(head)"); then
    exec uv run --no-sync python -m knowflow_worker
  fi
  sleep 5
done
echo "The database migrations were not applied in time" >&2
exit 1
