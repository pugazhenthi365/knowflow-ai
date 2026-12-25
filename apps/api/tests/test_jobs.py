"""PostgreSQL job queue semantics."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from datetime import timedelta

import pytest
from knowflow_api.jobs import queue
from knowflow_api.jobs.housekeeping import run_housekeeping
from knowflow_api.models import JobStatus
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    session = Session(engine)
    yield session
    session.close()
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE jobs, sessions, auth_tokens, rate_limit_buckets, users CASCADE"))


def _status(engine: Engine) -> list[tuple[str, int, object]]:
    with engine.connect() as conn:
        return [
            tuple(r)
            for r in conn.execute(text("SELECT status, attempts, payload FROM jobs ORDER BY created_at"))
        ]


def test_enqueue_is_part_of_the_callers_transaction(db: Session, engine: Engine) -> None:
    queue.enqueue(db, "email.send", {"to": "a@example.com"})
    db.rollback()
    assert _status(engine) == []
    queue.enqueue(db, "email.send", {"to": "a@example.com"})
    db.commit()
    assert [s for s, _, _ in _status(engine)] == ["queued"]


def test_claim_marks_running_in_order_and_skips_future_jobs(db: Session, engine: Engine) -> None:
    for i in range(3):
        queue.enqueue(db, "k", {"n": i})
    db.commit()
    with engine.begin() as conn:
        conn.execute(text("UPDATE jobs SET run_at = now() + interval '1 hour' WHERE payload->>'n' = '2'"))
    claimed = queue.claim(db, "w1", limit=10)
    assert [j.payload["n"] for j in claimed] == [0, 1]
    assert all(j.attempts == 1 for j in claimed)
    assert sorted(s for s, _, _ in _status(engine)) == ["queued", "running", "running"]


def test_complete_clears_the_payload(db: Session, engine: Engine) -> None:
    queue.enqueue(db, "email.send", {"text": "https://app/reset?token=secret"})
    db.commit()
    [job] = queue.claim(db, "w1")
    queue.complete(db, job.id)
    assert _status(engine) == [("succeeded", 1, {})]


def test_failures_retry_with_backoff_then_die_and_clear_the_payload(db: Session, engine: Engine) -> None:
    queue.enqueue(db, "k", {"secret": "x"}, max_attempts=3)
    db.commit()
    for attempt in (1, 2):
        with engine.begin() as conn:
            conn.execute(text("UPDATE jobs SET run_at = now() - interval '1 second'"))
        [job] = queue.claim(db, "w1")
        assert job.attempts == attempt
        assert queue.fail(db, job, "SMTP down") is JobStatus.QUEUED
        with engine.connect() as conn:
            delay = conn.execute(text("SELECT extract(epoch FROM run_at - now()) FROM jobs")).scalar_one()
        assert (
            queue.retry_delay(attempt).total_seconds() - 5
            < float(delay)
            <= queue.retry_delay(attempt).total_seconds()
        )
    with engine.begin() as conn:
        conn.execute(text("UPDATE jobs SET run_at = now() - interval '1 second'"))
    [job] = queue.claim(db, "w1")
    assert queue.fail(db, job, "SMTP down") is JobStatus.DEAD
    with engine.connect() as conn:
        row = conn.execute(text("SELECT status, attempts, payload, last_error FROM jobs")).one()
    assert tuple(row) == ("dead", 3, {}, "SMTP down")


def test_retry_delays_grow_and_are_capped() -> None:
    assert [queue.retry_delay(n) for n in (1, 2, 3, 4, 10)] == [
        timedelta(seconds=30),
        timedelta(minutes=2),
        timedelta(minutes=8),
        timedelta(minutes=32),
        timedelta(hours=1),
    ]


def test_permanent_failure_skips_retries(db: Session, engine: Engine) -> None:
    queue.enqueue(db, "unknown", {})
    db.commit()
    [job] = queue.claim(db, "w1")
    assert queue.fail(db, job, "no handler", permanent=True) is JobStatus.DEAD


def test_concurrent_workers_never_claim_the_same_job(engine: Engine) -> None:
    with Session(engine) as setup:
        for i in range(60):
            queue.enqueue(setup, "k", {"n": i})
        setup.commit()
    claimed: list[int] = []
    lock = threading.Lock()

    def work(name: str) -> None:
        with Session(engine) as db:
            while jobs := queue.claim(db, name, limit=4):
                with lock:
                    claimed.extend(int(j.payload["n"]) for j in jobs)

    threads = [threading.Thread(target=work, args=(f"w{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(claimed) == list(range(60))  # every job exactly once
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE jobs"))


def test_housekeeping_releases_stale_jobs_and_purges_old_data(db: Session, engine: Engine) -> None:
    queue.enqueue(db, "k", {})
    queue.enqueue(db, "done", {})
    db.commit()
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE jobs SET status = 'running', locked_at = now() - interval '11 minutes' "
                "WHERE kind = 'k'"
            )
        )
        conn.execute(
            text(
                "UPDATE jobs SET status = 'succeeded', finished_at = now() - interval '15 days' "
                "WHERE kind = 'done'"
            )
        )
        conn.execute(
            text(
                "INSERT INTO rate_limit_buckets (key, window_start, count) "
                "VALUES ('old', now() - interval '2 days', 1)"
            )
        )
    stats = run_housekeeping(db)
    assert stats["stale_jobs_released"] == 1 and stats["jobs_purged"] == 1
    assert stats["rate_limit_buckets_deleted"] == 1
    assert [s for s, _, _ in _status(engine)] == ["queued"]
