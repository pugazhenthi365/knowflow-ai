"""Error envelope, request IDs, security headers, CORS and docs exposure."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from knowflow_api.core.errors import AppError
from knowflow_api.main import create_app
from pydantic import BaseModel
from sqlalchemy import Engine

from tests.conftest import PRODUCTION, make_settings


class _Signup(BaseModel):
    email: str
    password: str
    age: int


def _add_probe_routes(app: FastAPI) -> None:
    @app.post("/api/_probe/validate")
    def validate(body: _Signup) -> dict[str, str]:
        return {"ok": "yes"}

    @app.get("/api/_probe/conflict")
    def conflict() -> None:
        raise AppError(409, "WORKSPACE_EXISTS", "A workspace with that name already exists.")

    @app.get("/api/_probe/crash")
    def crash() -> None:
        raise RuntimeError("database password is hunter2")


@pytest.fixture
def probe_client(app: FastAPI) -> TestClient:
    _add_probe_routes(app)
    client = TestClient(app, raise_server_exceptions=False)
    client.get("/api/auth/csrf")
    client.headers["X-CSRF-Token"] = client.cookies["kf_csrf"]
    return client


def _assert_envelope(res_json: dict[str, object], code: str) -> dict[str, object]:
    assert set(res_json) == {"error"}
    error = res_json["error"]
    assert isinstance(error, dict)
    assert error["code"] == code
    assert isinstance(error["message"], str) and error["message"]
    assert isinstance(error["request_id"], str)
    return error


def test_not_found_uses_the_envelope_and_echoes_the_request_id(client: TestClient) -> None:
    res = client.get("/api/does-not-exist")
    assert res.status_code == 404
    error = _assert_envelope(res.json(), "NOT_FOUND")
    assert error["request_id"] == res.headers["X-Request-ID"]


def test_method_not_allowed(probe_client: TestClient) -> None:
    res = probe_client.delete("/api/health")  # with a valid CSRF token, so routing decides
    assert res.status_code == 405
    _assert_envelope(res.json(), "METHOD_NOT_ALLOWED")


def test_validation_errors_list_fields_without_echoing_values(probe_client: TestClient) -> None:
    res = probe_client.post(
        "/api/_probe/validate", json={"email": "a@b.co", "password": "TopSecret-123", "age": "old"}
    )
    assert res.status_code == 422
    error = _assert_envelope(res.json(), "VALIDATION_ERROR")
    assert error["details"] == [
        {
            "field": "age",
            "location": "body",
            "message": "Input should be a valid integer, unable to parse string as an integer",
        }
    ]
    assert "TopSecret-123" not in res.text and "old" not in res.text


def test_app_errors_keep_their_code_and_status(probe_client: TestClient) -> None:
    res = probe_client.get("/api/_probe/conflict")
    assert res.status_code == 409
    error = _assert_envelope(res.json(), "WORKSPACE_EXISTS")
    assert error["message"] == "A workspace with that name already exists."


def test_unhandled_errors_are_generic_and_logged(
    probe_client: TestClient, capfd: pytest.CaptureFixture[str]
) -> None:
    res = probe_client.get("/api/_probe/crash", headers={"Origin": "http://localhost:5173"})
    assert res.status_code == 500
    error = _assert_envelope(res.json(), "INTERNAL_ERROR")
    # The 500 still carries the request ID, security headers and CORS headers.
    assert error["request_id"] == res.headers["X-Request-ID"]
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
    assert "hunter2" not in res.text
    logged = capfd.readouterr().out
    assert "Unhandled error" in logged and "RuntimeError" in logged
    assert str(error["request_id"]) in logged


@pytest.mark.parametrize("incoming", ["req-12345678", "a" * 128, "trace.ID_0001-x"])
def test_safe_incoming_request_ids_are_reused(client: TestClient, incoming: str) -> None:
    assert client.get("/api/health", headers={"X-Request-ID": incoming}).headers["X-Request-ID"] == incoming


@pytest.mark.parametrize(
    "incoming",
    [b"short", b"has space 123", b"<script>alert(1)</script>", b"a" * 129, "x\u00e9y12345".encode("latin-1")],
)
def test_unsafe_incoming_request_ids_are_replaced(client: TestClient, incoming: bytes) -> None:
    returned = client.get("/api/health", headers={"X-Request-ID": incoming}).headers["X-Request-ID"]
    assert returned.encode("latin-1") != incoming and len(returned) == 32


def test_each_request_gets_a_distinct_id(client: TestClient) -> None:
    ids = {client.get("/api/health").headers["X-Request-ID"] for _ in range(5)}
    assert len(ids) == 5


@pytest.mark.parametrize("path", ["/api/health", "/api/does-not-exist"])
def test_security_headers_on_success_and_error(client: TestClient, path: str) -> None:
    headers = client.get(path).headers
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Content-Security-Policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert headers["Cache-Control"] == "no-store"
    assert "Strict-Transport-Security" not in headers  # only in production


def test_production_adds_hsts_and_hides_docs(engine: Engine) -> None:
    settings = make_settings(**PRODUCTION)
    with TestClient(create_app(settings, engine=engine)) as client:
        res = client.get("/api/health")
        assert res.headers["Strict-Transport-Security"].startswith("max-age=63072000")
        assert client.get("/api/docs").status_code == 404
        assert client.get("/api/openapi.json").status_code == 404


def test_docs_are_available_outside_production(client: TestClient) -> None:
    assert client.get("/api/docs").status_code == 200
    assert client.get("/api/openapi.json").json()["info"]["title"] == "KnowFlow AI API"


def test_cors_allows_configured_origin_with_credentials(client: TestClient) -> None:
    res = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert res.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
    assert res.headers["Access-Control-Allow-Credentials"] == "true"
    assert "X-Request-ID" in res.headers["Access-Control-Expose-Headers"]


def test_cors_preflight(client: TestClient) -> None:
    res = client.options(
        "/api/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert res.status_code == 200
    assert "POST" in res.headers["Access-Control-Allow-Methods"]


def test_cors_ignores_unknown_origins(client: TestClient) -> None:
    res = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert res.status_code == 200
    assert "Access-Control-Allow-Origin" not in res.headers
    preflight = client.options(
        "/api/health", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"}
    )
    assert preflight.status_code == 400
    assert "Access-Control-Allow-Origin" not in preflight.headers
