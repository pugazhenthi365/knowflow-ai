"""Fixed-window rate limits stored in PostgreSQL, so every API instance shares the counts.

One atomic ``INSERT ... ON CONFLICT DO UPDATE`` per check: it starts a new window when the
old one has expired, otherwise increments, and returns the resulting count and window start.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from knowflow_api.core.errors import AppError


@dataclass(frozen=True)
class Limit:
    name: str
    max_requests: int
    window: timedelta


# Applied before any password verification or email lookup.
LOGIN_PER_IP = Limit("login:ip", 30, timedelta(minutes=15))
LOGIN_PER_EMAIL = Limit("login:email", 10, timedelta(minutes=15))
REGISTER_PER_IP = Limit("register:ip", 10, timedelta(hours=1))
RESET_PER_IP = Limit("reset:ip", 10, timedelta(hours=1))
RESET_PER_EMAIL = Limit("reset:email", 3, timedelta(hours=1))
VERIFY_RESEND_PER_USER = Limit("verify-resend:user", 3, timedelta(hours=1))
INVITE_PER_WORKSPACE = Limit("invite:workspace", 50, timedelta(hours=1))
PASSWORD_CHANGE_PER_USER = Limit("password-change:user", 10, timedelta(hours=1))
UPLOAD_PER_USER = Limit("upload:user", 200, timedelta(hours=1))
SEARCH_PER_USER = Limit("search:user", 120, timedelta(minutes=10))
DEMO_PER_USER = Limit("demo:user", 5, timedelta(hours=1))


def chat_per_user(max_requests: int) -> Limit:
    return Limit("chat:user", max_requests, timedelta(hours=1))


_HIT = text(
    """
    INSERT INTO rate_limit_buckets (key, window_start, count)
    VALUES (:key, :now, 1)
    ON CONFLICT (key) DO UPDATE SET
        window_start = CASE WHEN rate_limit_buckets.window_start <= :expired_before
                            THEN :now ELSE rate_limit_buckets.window_start END,
        count = CASE WHEN rate_limit_buckets.window_start <= :expired_before
                     THEN 1 ELSE rate_limit_buckets.count + 1 END
    RETURNING count, window_start
    """
)


def hit(db: Session, limit: Limit, subject: str | None, now: datetime | None = None) -> None:
    """Count one attempt; raise 429 RATE_LIMITED (with Retry-After) when over the limit.

    The counter row is committed by the caller's transaction. Callers on paths that later
    fail validation still count the attempt, which is what makes brute force expensive.
    """
    if not subject:
        return
    now = now or datetime.now(UTC)
    count, window_start = db.execute(
        _HIT, {"key": f"{limit.name}:{subject}"[:200], "now": now, "expired_before": now - limit.window}
    ).one()
    if count > limit.max_requests:
        retry_after = max(1, math.ceil((window_start + limit.window - now).total_seconds()))
        # Persist the increment even though the request is rejected.
        db.commit()
        raise RateLimited(retry_after)


def reset(db: Session, limit: Limit, subject: str) -> None:
    db.execute(
        text("DELETE FROM rate_limit_buckets WHERE key = :key"), {"key": f"{limit.name}:{subject}"[:200]}
    )


def purge_expired(db: Session, older_than: timedelta = timedelta(days=1)) -> int:
    result = db.execute(
        text("DELETE FROM rate_limit_buckets WHERE window_start < :cutoff"),
        {"cutoff": datetime.now(UTC) - older_than},
    )
    return int(getattr(result, "rowcount", 0) or 0)


class RateLimited(AppError):
    def __init__(self, retry_after: int) -> None:
        super().__init__(429, "RATE_LIMITED", "Too many attempts. Please wait and try again.")
        self.retry_after = retry_after
