"""Readiness checks: database reachable, pgvector installed, schema at the latest migration."""

from __future__ import annotations

import logging

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from knowflow_api.db.migrations import head_revision
from knowflow_api.schemas.health import CheckResult, ReadinessChecks, ReadinessResponse

logger = logging.getLogger("knowflow.health")

_UNKNOWN = CheckResult(status="error", detail="not checked: database unreachable")


class HealthService:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def readiness(self) -> ReadinessResponse:
        try:
            with self._engine.connect() as conn:
                conn.execute(text("SELECT 1"))
                database = CheckResult(status="ok")

                version = conn.execute(
                    text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                ).scalar_one_or_none()
                pgvector = (
                    CheckResult(status="ok", detail=f"version {version}")
                    if version
                    else CheckResult(status="error", detail="extension 'vector' is not installed")
                )

                migrations = self._migration_check(conn)
        except SQLAlchemyError as exc:
            # The message may contain host names; log the type only and keep the response generic.
            logger.warning("Readiness: database unreachable", extra={"error_type": type(exc).__name__})
            database = CheckResult(status="error", detail="database unreachable")
            pgvector = migrations = _UNKNOWN

        checks = ReadinessChecks(database=database, pgvector=pgvector, migrations=migrations)
        healthy = all(check.status == "ok" for check in (database, pgvector, migrations))
        return ReadinessResponse(status="ok" if healthy else "degraded", checks=checks)

    @staticmethod
    def _migration_check(conn: Connection) -> CheckResult:
        expected = head_revision()
        has_table = conn.execute(
            text("SELECT to_regclass('public.alembic_version') IS NOT NULL")
        ).scalar_one()
        current = None
        if has_table:
            current = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
        if current is None:
            return CheckResult(status="error", detail="no migrations applied")
        if current != expected:
            return CheckResult(status="error", detail=f"at {current}, expected {expected}")
        return CheckResult(status="ok", detail=f"at {current}")
