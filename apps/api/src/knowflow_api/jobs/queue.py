"""PostgreSQL-backed job queue.

* ``enqueue`` adds a job inside the caller's transaction (transactional outbox): the job
  exists if and only if the business change committed.
* ``claim`` locks due jobs with ``FOR UPDATE SKIP LOCKED`` so concurrent workers never take
  the same job, and marks them running in the same statement.
* ``complete`` / ``fail`` record the outcome. Failures retry with exponential back-off
  (30 s, 2 min, 8 min, ... capped at 1 h) until ``max_attempts``, then the job is ``dead``.
  Payloads are cleared on both terminal states, because email payloads contain one-time links.
* ``release_stale`` returns jobs whose worker died mid-run to the queue, or marks them dead when
  their attempts are used up (a job that keeps killing its worker must not run forever).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from knowflow_api.core.request_context import get_request_id
from knowflow_api.models import Job, JobStatus


@dataclass(frozen=True)
class ClaimedJob:
    id: uuid.UUID
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int
    request_id: str | None = None

    @property
    def is_last_attempt(self) -> bool:
        return self.attempts >= self.max_attempts


class PermanentJobError(Exception):
    """Raised by handlers when retrying cannot help. The job goes straight to ``dead``."""


class RetryLater(Exception):
    """Raised by handlers for a temporary problem, optionally with the wait the provider asked for."""

    def __init__(self, message: str, delay_seconds: float | None = None) -> None:
        super().__init__(message)
        self.delay_seconds = delay_seconds


def enqueue(
    db: Session,
    kind: str,
    payload: dict[str, Any],
    *,
    workspace_id: uuid.UUID | None = None,
    max_attempts: int = 5,
) -> Job:
    job = Job(
        kind=kind,
        payload=payload,
        workspace_id=workspace_id,
        max_attempts=max_attempts,
        request_id=get_request_id(),
    )
    db.add(job)
    db.flush()
    return job


_CLAIM = text(
    """
    UPDATE jobs SET status = 'running', attempts = attempts + 1, locked_at = now(),
                    locked_by = :worker, updated_at = now()
    WHERE id IN (
        SELECT id FROM jobs
        WHERE status = 'queued' AND run_at <= now()
        ORDER BY run_at, created_at
        LIMIT :limit
        FOR UPDATE SKIP LOCKED
    )
    RETURNING id, kind, payload, attempts, max_attempts, request_id, run_at, created_at
    """
)


def claim(db: Session, worker_id: str, limit: int = 10) -> list[ClaimedJob]:
    rows = db.execute(_CLAIM, {"worker": worker_id[:128], "limit": limit}).all()
    db.commit()
    rows = sorted(rows, key=lambda r: (r.run_at, r.created_at))  # RETURNING order is unspecified
    return [ClaimedJob(r.id, r.kind, dict(r.payload), r.attempts, r.max_attempts, r.request_id) for r in rows]


def complete(db: Session, job_id: uuid.UUID) -> None:
    db.execute(
        text(
            "UPDATE jobs SET status = 'succeeded', payload = '{}'::jsonb, finished_at = now(), "
            "locked_at = NULL, locked_by = NULL, last_error = NULL, updated_at = now() WHERE id = :id"
        ),
        {"id": job_id},
    )
    db.commit()


def retry_delay(attempts: int) -> timedelta:
    return timedelta(seconds=min(30 * 4 ** max(attempts - 1, 0), 3600))


def fail(
    db: Session, job: ClaimedJob, error: str, *, permanent: bool = False, delay_seconds: float | None = None
) -> JobStatus:
    """Record a failure. ``permanent`` (e.g. an unknown job kind) skips the remaining retries."""
    message = error[:2000]
    if permanent or job.attempts >= job.max_attempts:
        db.execute(
            text(
                "UPDATE jobs SET status = 'dead', payload = '{}'::jsonb, finished_at = now(), "
                "last_error = :err, locked_at = NULL, locked_by = NULL, updated_at = now() WHERE id = :id"
            ),
            {"id": job.id, "err": message},
        )
        status = JobStatus.DEAD
    else:
        delay = retry_delay(job.attempts)
        if delay_seconds is not None:  # never sooner than the provider allows, never beyond an hour
            delay = min(max(delay, timedelta(seconds=delay_seconds)), timedelta(hours=1))
        db.execute(
            text(
                "UPDATE jobs SET status = 'queued', run_at = :run_at, last_error = :err, "
                "locked_at = NULL, locked_by = NULL, updated_at = now() WHERE id = :id"
            ),
            {"id": job.id, "err": message, "run_at": datetime.now(UTC) + delay},
        )
        status = JobStatus.QUEUED
    db.commit()
    return status


def release_stale(db: Session, older_than: timedelta = timedelta(minutes=10)) -> int:
    result = db.execute(
        text(
            "UPDATE jobs SET status = CASE WHEN attempts >= max_attempts THEN 'dead' ELSE 'queued' END, "
            "payload = CASE WHEN attempts >= max_attempts THEN '{}'::jsonb ELSE payload END, "
            "finished_at = CASE WHEN attempts >= max_attempts THEN now() END, "
            "last_error = 'worker stopped while running this job', "
            "locked_at = NULL, locked_by = NULL, updated_at = now() "
            "WHERE status = 'running' AND locked_at < :cutoff"
        ),
        {"cutoff": datetime.now(UTC) - older_than},
    )
    db.commit()
    return int(getattr(result, "rowcount", 0) or 0)


def purge_finished(db: Session, older_than: timedelta = timedelta(days=14)) -> int:
    result = db.execute(
        text("DELETE FROM jobs WHERE status = 'succeeded' AND finished_at < :cutoff"),
        {"cutoff": datetime.now(UTC) - older_than},
    )
    db.commit()
    return int(getattr(result, "rowcount", 0) or 0)
