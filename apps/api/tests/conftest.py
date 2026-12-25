"""Shared fixtures.

Tests run against a real PostgreSQL + pgvector database (TEST_DATABASE_URL). The schema is
rebuilt from the Alembic migrations once per session, so every run also proves the
migrations work on a clean database. The database name must contain "test" because the
fixtures drop everything in it.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from alembic import command
from fastapi import FastAPI
from fastapi.testclient import TestClient
from knowflow_api.core.config import Settings
from knowflow_api.db.migrations import alembic_config
from knowflow_api.main import create_app
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/knowflow_test"
)
APP_TABLES = (
    "ai_calls, evaluation_runs, stored_files, feedback, messages, conversations, document_chunks, "
    "documents, collection_memberships, document_collections, "
    "workspace_invitations, workspace_memberships, sessions, auth_tokens, jobs, "
    "audit_events, rate_limit_buckets, workspaces, users"
)
TEST_SECRET_KEY = "test-secret-key-0123456789-abcdefghijklmnopqrstuvwxyz"


PRODUCTION: dict[str, object] = {
    "environment": "production",
    "cors_origins": "https://app.example.com",
    "web_app_url": "https://app.example.com",
    "email_backend": "smtp",
    "smtp_host": "smtp.example.com",
    "ai_provider": "gemini",
}


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "environment": "test",
        "database_url": TEST_DATABASE_URL,
        "cors_origins": "http://localhost:5173",
        "log_format": "json",
        "log_level": "INFO",
        "secret_key": TEST_SECRET_KEY,
        "web_app_url": "http://localhost:5173",
        "email_backend": "outbox",
        "mail_outbox_dir": "/tmp/knowflow-test-outbox",
        "storage_dir": "/tmp/knowflow-test-storage",
        "ai_provider": "mock",
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


@pytest.fixture(scope="session")
def settings() -> Settings:
    s = make_settings()
    name = make_url(s.database_url.get_secret_value()).database or ""
    if "test" not in name:
        pytest.exit(f"Refusing to run: database '{name}' is not a test database", returncode=2)
    return s


@pytest.fixture(scope="session")
def engine(settings: Settings) -> Iterator[Engine]:
    eng = create_engine(settings.database_url.get_secret_value())
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    command.upgrade(alembic_config(settings), "head")
    yield eng
    eng.dispose()


@pytest.fixture
def app(settings: Settings, engine: Engine) -> FastAPI:
    return create_app(settings, engine=engine)


@pytest.fixture
def client(app: FastAPI, engine: Engine) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
    _truncate(engine)


def _truncate(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {APP_TABLES} CASCADE"))


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    """A session on the migrated schema; all application tables are emptied afterwards."""
    session = Session(engine)
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        _truncate(engine)
