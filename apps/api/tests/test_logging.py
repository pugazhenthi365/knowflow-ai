from __future__ import annotations

import json
import logging

import pytest
from fastapi.testclient import TestClient
from knowflow_api.core.logging import REDACTED, ConsoleFormatter, JsonFormatter, RequestIdFilter
from knowflow_api.core.request_context import reset_request_id, set_request_id


def _record(msg: str, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord("knowflow.test", logging.INFO, __file__, 1, msg, None, None)
    for key, value in extra.items():
        setattr(record, key, value)
    RequestIdFilter().filter(record)
    return record


def test_json_lines_include_request_id_and_extra_fields() -> None:
    token = set_request_id("req-abcdef12")
    try:
        line = JsonFormatter().format(_record("uploaded", document_count=3))
    finally:
        reset_request_id(token)
    data = json.loads(line)
    assert data["message"] == "uploaded"
    assert data["level"] == "INFO"
    assert data["request_id"] == "req-abcdef12"
    assert data["document_count"] == 3


def test_sensitive_fields_are_redacted_at_any_depth() -> None:
    record = _record(
        "login",
        password="hunter2",
        api_key="AIza-secret",
        headers={"Authorization": "Bearer abc", "Cookie": "kf_session=xyz", "Accept": "json"},
        attempts=[{"session_token": "t1"}],
    )
    data = json.loads(JsonFormatter().format(record))
    assert data["password"] == REDACTED
    assert data["api_key"] == REDACTED
    assert data["headers"] == {"Authorization": REDACTED, "Cookie": REDACTED, "Accept": "json"}
    assert data["attempts"] == [{"session_token": REDACTED}]
    assert "hunter2" not in json.dumps(data) and "xyz" not in json.dumps(data)


def test_console_format_is_single_line_with_request_id() -> None:
    token = set_request_id("req-abcdef12")
    try:
        line = ConsoleFormatter().format(_record("hello", secret="x", count=2))
    finally:
        reset_request_id(token)
    assert "hello [rid=req-abcdef12]" in line
    assert f"secret={REDACTED}" in line and "count=2" in line
    assert "\n" not in line


def test_access_log_has_path_but_never_the_query_string(
    client: TestClient, capfd: pytest.CaptureFixture[str]
) -> None:
    capfd.readouterr()
    client.get("/api/health?token=super-secret-value", headers={"X-Request-ID": "req-logcheck1"})
    lines = [json.loads(line) for line in capfd.readouterr().out.splitlines() if line.startswith("{")]
    access = [line for line in lines if line["logger"] == "knowflow.access"]
    assert access, "expected an access log line"
    entry = access[-1]
    assert entry["path"] == "/api/health"
    assert entry["status"] == 200
    assert entry["request_id"] == "req-logcheck1"
    assert "super-secret-value" not in json.dumps(lines)
