#!/usr/bin/env bash
# Production start command of the API: apply migrations, then serve.
set -euo pipefail
cd "$(dirname "$0")/../apps/api"
uv run --no-sync alembic upgrade head
exec uv run --no-sync uvicorn knowflow_api.main:create_app --factory --host 0.0.0.0 --port "${PORT:-8000}"
