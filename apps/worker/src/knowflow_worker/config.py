from __future__ import annotations

from knowflow_api.core.config import Settings
from pydantic import Field


class WorkerSettings(Settings):
    """API settings (database, logging, environment) plus worker-specific timing."""

    worker_poll_interval_seconds: float = Field(default=2.0, gt=0, le=60)
    worker_heartbeat_seconds: float = Field(default=60.0, ge=1, le=3600)
    worker_batch_size: int = Field(default=10, ge=1, le=100)
