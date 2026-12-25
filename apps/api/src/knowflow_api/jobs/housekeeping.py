"""Periodic clean-up run by the worker (every five minutes)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.orm import Session

from knowflow_api.jobs import queue
from knowflow_api.jobs.documents import reconcile_documents
from knowflow_api.models import AiCall, AuthToken, UserSession
from knowflow_api.security import rate_limit

AI_CALL_RETENTION = timedelta(days=90)


def run_housekeeping(db: Session) -> dict[str, int]:
    now = datetime.now(UTC)
    stale = queue.release_stale(db)
    purged_jobs = queue.purge_finished(db)
    sessions = db.execute(
        delete(UserSession).where(
            (UserSession.expires_at < now - timedelta(days=1))
            | (UserSession.revoked_at < now - timedelta(days=1))
        )
    )
    tokens = db.execute(delete(AuthToken).where(AuthToken.expires_at < now - timedelta(days=1)))
    buckets = rate_limit.purge_expired(db)
    ai_calls = db.execute(delete(AiCall).where(AiCall.created_at < now - AI_CALL_RETENTION))
    requeued, abandoned = reconcile_documents(db)
    db.commit()
    return {
        "stale_jobs_released": stale,
        "jobs_purged": purged_jobs,
        "sessions_deleted": int(getattr(sessions, "rowcount", 0) or 0),
        "auth_tokens_deleted": int(getattr(tokens, "rowcount", 0) or 0),
        "rate_limit_buckets_deleted": buckets,
        "ai_calls_deleted": int(getattr(ai_calls, "rowcount", 0) or 0),
        "documents_requeued": requeued,
        "documents_abandoned": abandoned,
    }
