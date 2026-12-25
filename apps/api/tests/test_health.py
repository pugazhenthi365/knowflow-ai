from __future__ import annotations

from fastapi.testclient import TestClient
from knowflow_api.db.migrations import head_revision
from knowflow_api.main import create_app
from sqlalchemy import Engine, create_engine, text

from tests.conftest import make_settings


def test_liveness(client: TestClient) -> None:
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "service": "knowflow-api", "version": "1.0.0"}


def test_readiness_reports_database_pgvector_and_migrations(client: TestClient) -> None:
    res = client.get("/api/health/ready")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["pgvector"]["status"] == "ok"
    assert body["checks"]["pgvector"]["detail"].startswith("version ")
    assert body["checks"]["migrations"] == {"status": "ok", "detail": f"at {head_revision()}"}


def test_readiness_is_503_and_generic_when_database_is_unreachable() -> None:
    url = "postgresql://postgres:postgres@127.0.0.1:1/knowflow_test"
    settings = make_settings(database_url=url, db_connect_timeout_seconds=1)
    unreachable = create_engine(settings.database_url.get_secret_value(), connect_args={"connect_timeout": 1})
    with TestClient(create_app(settings, engine=unreachable)) as client:
        res = client.get("/api/health/ready")
    assert res.status_code == 503
    body = res.json()
    assert body["status"] == "degraded"
    assert body["checks"]["database"] == {"status": "error", "detail": "database unreachable"}
    assert body["checks"]["pgvector"]["status"] == "error"
    assert "127.0.0.1" not in res.text and "postgres:postgres" not in res.text


def test_readiness_detects_a_schema_that_is_not_at_the_latest_migration(
    client: TestClient, engine: Engine
) -> None:
    with engine.begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = 'older'"))
    try:
        res = client.get("/api/health/ready")
        assert res.status_code == 503
        assert res.json()["checks"]["migrations"] == {
            "status": "error",
            "detail": f"at older, expected {head_revision()}",
        }
    finally:
        with engine.begin() as conn:
            conn.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": head_revision()})
