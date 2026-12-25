from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from knowflow_api.db.migrations import alembic_config, head_revision
from knowflow_api.jobs import queue
from knowflow_worker.config import WorkerSettings
from knowflow_worker.main import Worker, WorkerNotReady, main
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/knowflow_test"
)
SECRET = "worker-test-secret-0123456789-abcdefghijklmnop"


def _settings(**overrides: object) -> WorkerSettings:
    values: dict[str, object] = {
        "environment": "test",
        "database_url": TEST_DATABASE_URL,
        "log_format": "json",
        "worker_poll_interval_seconds": 0.05,
        "worker_heartbeat_seconds": 10,
        "secret_key": SECRET,
        "mail_outbox_dir": "/tmp/knowflow-worker-test-outbox",
    }
    values.update(overrides)
    return WorkerSettings(**values)  # type: ignore[arg-type]


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    settings = _settings()
    assert "test" in (settings.database_host.rsplit("/", 1)[-1])
    eng = create_engine(settings.database_url.get_secret_value())
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    command.upgrade(alembic_config(settings), "head")
    yield eng
    eng.dispose()


@pytest.fixture(autouse=True)
def _clean_jobs(engine: Engine) -> Iterator[None]:
    yield
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE jobs, users CASCADE"))


def test_ready_on_a_migrated_database(engine: Engine) -> None:
    Worker(_settings(), engine).check_ready()


def test_not_ready_when_the_database_is_unreachable() -> None:
    settings = _settings(database_url="postgresql://postgres:postgres@127.0.0.1:1/knowflow_test")
    unreachable = create_engine(settings.database_url.get_secret_value(), connect_args={"connect_timeout": 1})
    with pytest.raises(WorkerNotReady, match="database unreachable"):
        Worker(settings, unreachable).check_ready()


def test_not_ready_when_migrations_are_behind(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = 'older'"))
    try:
        with pytest.raises(WorkerNotReady, match="migrations"):
            Worker(_settings(), engine).check_ready()
    finally:
        with engine.begin() as conn:
            conn.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": head_revision()})


def test_heartbeat_reports_queued_jobs_and_respects_its_interval(
    engine: Engine, capfd: pytest.CaptureFixture[str]
) -> None:
    from knowflow_api.core.logging import configure_logging

    configure_logging("INFO", "json")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO jobs (kind) VALUES ('a'), ('b')"))
        conn.execute(text("INSERT INTO jobs (kind, status) VALUES ('c', 'succeeded')"))
    now = [100.0]
    worker = Worker(_settings(worker_heartbeat_seconds=30), engine, clock=lambda: now[0])

    capfd.readouterr()
    worker.heartbeat_if_due()  # first call: heartbeat
    now[0] += 10
    worker.heartbeat_if_due()  # too early: nothing
    now[0] += 25
    worker.heartbeat_if_due()  # 35 s after the first: heartbeat
    beats = [json.loads(line) for line in capfd.readouterr().out.splitlines() if "Worker heartbeat" in line]
    assert len(beats) == 2
    assert beats[0]["queued_jobs"] == 2
    assert beats[0]["worker_id"] == worker.id


def test_run_returns_promptly_when_stopped(engine: Engine) -> None:
    stop = threading.Event()
    worker = Worker(_settings(), engine)
    thread = threading.Thread(target=worker.run, args=(stop,))
    thread.start()
    time.sleep(0.2)
    stop.set()
    thread.join(timeout=2)
    assert not thread.is_alive()


def test_invalid_configuration_exits_with_code_2(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert main() == 2
    assert "DATABASE_URL" in capsys.readouterr().err


def test_process_starts_and_shuts_down_cleanly_on_sigterm(engine: Engine, tmp_path: Path) -> None:
    env = {
        **os.environ,
        "DATABASE_URL": TEST_DATABASE_URL,
        "ENVIRONMENT": "test",
        "LOG_FORMAT": "json",
        "WORKER_POLL_INTERVAL_SECONDS": "0.1",
        "SECRET_KEY": SECRET,
        "MAIL_OUTBOX_DIR": str(tmp_path / "outbox"),
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "knowflow_worker"],
        cwd=tmp_path,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        deadline = time.monotonic() + 15
        seen: list[str] = []
        while time.monotonic() < deadline:
            line = proc.stdout.readline() if proc.stdout else ""
            seen.append(line)
            if "Worker started" in line:
                break
        assert any("Worker started" in line for line in seen), "".join(seen)
        proc.send_signal(signal.SIGTERM)
        out, _ = proc.communicate(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 0
    assert "Worker stopped" in out
    assert "postgres:postgres" not in "".join(seen) + out  # credentials never logged


# ------------------------------------------------------------------ job processing
def _enqueue(engine: Engine, kind: str, payload: dict[str, object], max_attempts: int = 5) -> None:
    with Session(engine) as db:
        queue.enqueue(db, kind, payload, max_attempts=max_attempts)
        db.commit()


def _jobs(engine: Engine) -> list[tuple[object, ...]]:
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text("SELECT status, attempts, payload FROM jobs"))]


def test_email_jobs_are_delivered_and_their_payload_cleared(engine: Engine, tmp_path: Path) -> None:
    outbox = tmp_path / "outbox"
    _enqueue(
        engine,
        "email.send",
        {"to": "ada@example.com", "subject": "Hi", "text": "link?token=abc", "html": "<p>link</p>"},
    )
    worker = Worker(_settings(mail_outbox_dir=str(outbox)), engine)
    assert worker.process_batch() == 1
    [delivered] = list(outbox.glob("*.json"))
    message = json.loads(delivered.read_text())
    assert message == {
        "to": "ada@example.com",
        "subject": "Hi",
        "text": "link?token=abc",
        "html": "<p>link</p>",
    }
    assert _jobs(engine) == [("succeeded", 1, {})]


def test_failing_handlers_are_retried_then_marked_dead(engine: Engine) -> None:
    _enqueue(engine, "email.send", {"to": "x"}, max_attempts=2)

    def broken(_payload: dict[str, object]) -> None:
        raise ConnectionError("SMTP server unavailable")

    worker = Worker(_settings(), engine, handlers={"email.send": broken})
    worker.process_batch()
    assert _jobs(engine)[0][:2] == ("queued", 1)
    with engine.begin() as conn:
        conn.execute(text("UPDATE jobs SET run_at = now()"))
    worker.process_batch()
    with engine.connect() as conn:
        row = conn.execute(text("SELECT status, attempts, payload, last_error FROM jobs")).one()
    assert tuple(row) == ("dead", 2, {}, "ConnectionError: SMTP server unavailable")


def test_unknown_job_kinds_die_without_retries(engine: Engine) -> None:
    _enqueue(engine, "mystery.kind", {})
    Worker(_settings(), engine, handlers={}).process_batch()
    assert _jobs(engine)[0][:2] == ("dead", 1)


def test_registration_email_end_to_end(engine: Engine, tmp_path: Path) -> None:
    """API queues the verification email; the worker delivers it with a working link."""
    from fastapi.testclient import TestClient
    from knowflow_api.core.config import Settings
    from knowflow_api.main import create_app

    outbox = tmp_path / "outbox"
    api_settings = Settings(
        environment="test",
        database_url=TEST_DATABASE_URL,
        secret_key=SECRET,  # type: ignore[arg-type]
        cors_origins="http://localhost:5173",
        mail_outbox_dir=str(outbox),
    )
    with TestClient(create_app(api_settings, engine=engine)) as http:
        http.get("/api/auth/csrf")
        headers = {"X-CSRF-Token": http.cookies["kf_csrf"], "Origin": "http://localhost:5173"}
        res = http.post(
            "/api/auth/register",
            json={"email": "ada@example.com", "password": "Correct-Horse-42", "display_name": "Ada"},
            headers=headers,
        )
        assert res.status_code == 202
        Worker(_settings(mail_outbox_dir=str(outbox)), engine).process_batch()
        [file] = list(outbox.glob("*.json"))
        text_body = json.loads(file.read_text())["text"]
        token = text_body.split("verify-email?token=")[1].split()[0]
        assert http.post("/api/auth/verify-email", json={"token": token}, headers=headers).status_code == 200


def test_an_uploaded_document_is_indexed_by_the_worker(
    engine: Engine, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The API stores the file and queues a job; the worker process makes the text searchable."""
    from fastapi.testclient import TestClient
    from knowflow_api.core.config import Settings
    from knowflow_api.main import create_app
    from knowflow_api.models import User
    from knowflow_api.security.passwords import Passwords

    shared: dict[str, object] = {"ai_provider": "mock", "storage_dir": str(tmp_path / "files")}
    api = Settings(
        environment="test",
        database_url=TEST_DATABASE_URL,
        secret_key=SECRET,  # type: ignore[arg-type]
        cors_origins="http://localhost:5173",
        **shared,  # type: ignore[arg-type]
    )
    with Session(engine) as db:
        db.add(
            User(
                email="ada@example.com",
                display_name="Ada",
                password_hash=Passwords(fast=True).hash("Correct-Horse-42"),
            )
        )
        db.commit()
    with TestClient(create_app(api, engine=engine)) as http:
        http.get("/api/auth/csrf")

        def headers() -> dict[str, str]:
            return {"X-CSRF-Token": http.cookies["kf_csrf"], "Origin": "http://localhost:5173"}

        http.post(
            "/api/auth/login",
            json={"email": "ada@example.com", "password": "Correct-Horse-42"},
            headers=headers(),
        )
        workspace = http.post("/api/workspaces", json={"name": "Lab"}, headers=headers()).json()["id"]
        base = f"/api/workspaces/{workspace}"
        collection = http.post(f"{base}/collections", json={"name": "C"}, headers=headers()).json()["id"]
        uploaded = http.post(
            f"{base}/collections/{collection}/documents",
            files={"file": ("a.md", b"# Leave\n\nEmployees receive 27 days of annual leave.")},
            headers={**headers(), "X-Request-ID": "upload-request-1"},
        )
        assert uploaded.status_code == 202
        caplog.set_level("INFO")
        Worker(_settings(**shared), engine).process_batch()
        document = http.get(f"{base}/documents/{uploaded.json()['id']}").json()
        assert (document["status"], document["chunk_count"]) == ("indexed", 1)
        found = http.post(f"{base}/search", json={"query": "annual leave"}, headers=headers()).json()
        assert "27 days" in found["results"][0]["text"]
    with engine.connect() as conn:
        # The worker's log lines and metrics carry the ID of the request that caused the job.
        recorded = conn.execute(text("SELECT request_id FROM ai_calls WHERE operation = 'embed_documents'"))
        assert recorded.scalar_one() == "upload-request-1"
