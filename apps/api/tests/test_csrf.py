"""CSRF protection on cookie-authenticated, state-changing requests."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from knowflow_api.security.csrf import csrf_token_is_valid, issue_csrf_token
from sqlalchemy import Engine

from tests.conftest import TEST_SECRET_KEY
from tests.support import PASSWORD, Api, signup


@pytest.fixture(autouse=True)
def _clean(client: TestClient) -> Iterator[None]:
    yield


def _code(res: object) -> str:
    return res.json()["error"]["code"]  # type: ignore[attr-defined, no-any-return]


def test_token_signature_binds_to_the_session() -> None:
    token = issue_csrf_token(TEST_SECRET_KEY, "session-a")
    assert csrf_token_is_valid(TEST_SECRET_KEY, token, "session-a")
    assert not csrf_token_is_valid(TEST_SECRET_KEY, token, "session-b")
    assert not csrf_token_is_valid(TEST_SECRET_KEY, token, None)
    assert not csrf_token_is_valid("another-secret-0123456789-0123456789", token, "session-a")
    assert not csrf_token_is_valid(TEST_SECRET_KEY, "garbage", "session-a")


def test_state_changing_request_without_token_is_rejected(app: FastAPI, engine: Engine) -> None:
    user = signup(app, engine, "ada@example.com")
    res = user.api.http.post("/api/workspaces", json={"name": "Acme"})
    assert res.status_code == 403
    assert _code(res) == "CSRF_FAILED"
    assert res.headers["X-Request-ID"]  # still a normal envelope with request id


def test_header_must_match_the_cookie(app: FastAPI, engine: Engine) -> None:
    user = signup(app, engine, "ada@example.com")
    other = issue_csrf_token(
        TEST_SECRET_KEY, user.api.http.cookies["kf_session"]
    )  # valid signature, not the cookie
    res = user.api.post("/api/workspaces", {"name": "Acme"}, headers={"X-CSRF-Token": other})
    assert _code(res) == "CSRF_FAILED"


def test_token_from_another_session_is_rejected(app: FastAPI, engine: Engine) -> None:
    """An attacker who has their own valid token cannot use it with the victim's session."""
    victim = signup(app, engine, "victim@example.com")
    attacker = signup(app, engine, "attacker@example.com")
    attacker_token = attacker.api.csrf()
    victim.api.replace_cookie("kf_csrf", attacker_token)  # e.g. planted via a sibling subdomain
    res = victim.api.post("/api/workspaces", {"name": "Owned"}, headers={"X-CSRF-Token": attacker_token})
    assert _code(res) == "CSRF_FAILED"


def test_forged_unsigned_token_is_rejected(app: FastAPI, engine: Engine) -> None:
    user = signup(app, engine, "ada@example.com")
    user.api.replace_cookie("kf_csrf", "attacker.chosen")
    res = user.api.post("/api/workspaces", {"name": "Acme"}, headers={"X-CSRF-Token": "attacker.chosen"})
    assert _code(res) == "CSRF_FAILED"


def test_pre_login_token_stops_working_after_login(app: FastAPI) -> None:
    api = Api(app)
    anonymous_token = api.csrf()
    api.register("ada@example.com")
    assert api.login("ada@example.com").status_code == 200
    assert api.csrf() != anonymous_token  # rotated by the login response
    stale = api.post("/api/workspaces", {"name": "Acme"}, headers={"X-CSRF-Token": anonymous_token})
    assert _code(stale) == "CSRF_FAILED"
    assert api.post("/api/workspaces", {"name": "Acme"}).status_code == 201


def test_login_itself_requires_a_token(app: FastAPI) -> None:
    """Login CSRF: a hostile page must not be able to sign the victim into the attacker's account."""
    api = Api(app)
    api.register("ada@example.com")
    res = api.http.post("/api/auth/login", json={"email": "ada@example.com", "password": PASSWORD})
    assert _code(res) == "CSRF_FAILED"


def test_foreign_origin_is_rejected_even_with_a_valid_token(app: FastAPI, engine: Engine) -> None:
    user = signup(app, engine, "ada@example.com")
    res = user.api.post("/api/workspaces", {"name": "Acme"}, headers={"Origin": "https://evil.example"})
    assert res.status_code == 403 and _code(res) == "CSRF_FAILED"


def test_safe_methods_do_not_need_a_token(app: FastAPI, engine: Engine) -> None:
    user = signup(app, engine, "ada@example.com")
    assert user.api.http.get("/api/workspaces").status_code == 200


@pytest.mark.parametrize("method", ["PUT", "PATCH", "DELETE"])
def test_every_unsafe_method_is_checked(app: FastAPI, engine: Engine, method: str) -> None:
    user = signup(app, engine, "ada@example.com")
    res = user.api.http.request(method, "/api/workspaces/00000000-0000-0000-0000-000000000000")
    assert res.status_code == 403 and _code(res) == "CSRF_FAILED"
