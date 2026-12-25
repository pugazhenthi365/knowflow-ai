"""Registration, login, cookies and the session lifecycle."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from knowflow_api.main import create_app
from knowflow_api.security.passwords import Passwords
from sqlalchemy import Engine, text

from tests.conftest import PRODUCTION, make_settings
from tests.support import PASSWORD, Api, emails_to, signup


@pytest.fixture(autouse=True)
def _clean(client: TestClient) -> Iterator[None]:
    yield  # the client fixture truncates all tables afterwards


def _session_cookie(res_headers: list[str]) -> str:
    return next(h for h in res_headers if h.startswith("kf_session="))


# ----------------------------------------------------------------- registration
def test_register_creates_an_unverified_account_and_queues_a_verification_email(
    app: FastAPI, engine: Engine
) -> None:
    api = Api(app)
    res = api.register("ada@example.com", name="Ada")
    assert res.status_code == 202
    assert "verification link" in res.json()["message"]
    with engine.connect() as conn:
        row = conn.execute(text("SELECT display_name, email_verified_at, password_hash FROM users")).one()
    assert row.display_name == "Ada" and row.email_verified_at is None
    assert row.password_hash.startswith("$argon2id$") and PASSWORD not in row.password_hash
    [email] = emails_to(engine, "ada@example.com")
    assert email["subject"] == "Verify your email for KnowFlow AI"
    assert "http://localhost:5173/verify-email?token=" in email["text"]


def test_register_with_an_existing_email_looks_identical_and_notifies_the_owner(
    app: FastAPI, engine: Engine
) -> None:
    first = Api(app).register("ada@example.com")
    second = Api(app).register("ADA@Example.com", password="Another-password-9")
    assert (first.status_code, first.json()) == (second.status_code, second.json())
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM users")).scalar_one() == 1
    subjects = [e["subject"] for e in emails_to(engine, "ada@example.com")]
    assert subjects == ["Verify your email for KnowFlow AI", "You already have a KnowFlow AI account"]


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"email": "not-an-email", "password": PASSWORD, "display_name": "A"}, "email"),
        ({"email": "a@example.com", "password": "short", "display_name": "A"}, "password"),
        ({"email": "a@example.com", "password": "x" * 129, "display_name": "A"}, "password"),
        ({"email": "a@example.com", "password": PASSWORD, "display_name": "   "}, "display_name"),
        ({"email": "a@example.com", "password": PASSWORD, "display_name": "A", "is_admin": True}, "is_admin"),
    ],
)
def test_register_validation(app: FastAPI, body: dict[str, object], field: str) -> None:
    res = Api(app).post("/api/auth/register", body)
    assert res.status_code == 422
    assert [d["field"] for d in res.json()["error"]["details"]] == [field]


# ----------------------------------------------------------------- login
def test_login_sets_a_secure_session_cookie_and_returns_the_session(app: FastAPI, engine: Engine) -> None:
    api = Api(app)
    api.register("ada@example.com", name="Ada")
    res = api.login("Ada@Example.com")
    assert res.status_code == 200
    body = res.json()
    assert body["user"]["email"] == "ada@example.com" and body["user"]["email_verified"] is False
    assert body["workspaces"] == []
    cookie = _session_cookie(res.headers.get_list("set-cookie"))
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie
    assert "Secure" not in cookie  # plain http in development
    assert api.get("/api/auth/session").json()["user"]["email"] == "ada@example.com"
    with engine.connect() as conn:
        stored = conn.execute(text("SELECT token_hash FROM sessions")).scalar_one()
    raw = api.http.cookies["kf_session"]
    assert stored != raw and len(stored) == 64  # only the SHA-256 hash is stored


def test_production_cookies_are_secure_and_host_prefixed(engine: Engine) -> None:
    app = create_app(make_settings(**PRODUCTION), engine=engine)
    with TestClient(app, base_url="https://app.example.com") as http:
        http.get("/api/auth/csrf")
        token = http.cookies["__Host-kf_csrf"]
        http.post(
            "/api/auth/register",
            json={"email": "p@example.com", "password": PASSWORD, "display_name": "P"},
            headers={"X-CSRF-Token": token, "Origin": "https://app.example.com"},
        )
        res = http.post(
            "/api/auth/login",
            json={"email": "p@example.com", "password": PASSWORD},
            headers={"X-CSRF-Token": token, "Origin": "https://app.example.com"},
        )
    assert res.status_code == 200, res.text
    cookies = res.headers.get_list("set-cookie")
    session = next(c for c in cookies if c.startswith("__Host-kf_session="))
    assert "Secure" in session and "HttpOnly" in session and "SameSite=lax" in session
    csrf = next(c for c in cookies if c.startswith("__Host-kf_csrf="))
    assert "Secure" in csrf and "HttpOnly" not in csrf and "SameSite=strict" in csrf


@pytest.mark.parametrize("email", ["ada@example.com", "nobody@example.com"])
def test_failed_logins_are_indistinguishable(app: FastAPI, email: str) -> None:
    api = Api(app)
    api.register("ada@example.com")
    res = api.login(email, "Wrong-password-123")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert res.json()["error"]["message"] == "Invalid email or password."
    assert "kf_session" not in api.http.cookies


def test_inactive_users_cannot_log_in(app: FastAPI, engine: Engine) -> None:
    api = Api(app)
    api.register("ada@example.com")
    with engine.begin() as conn:
        conn.execute(text("UPDATE users SET is_active = false"))
    assert api.login("ada@example.com").json()["error"]["code"] == "INVALID_CREDENTIALS"


def test_protected_endpoints_require_a_session(app: FastAPI) -> None:
    api = Api(app)
    for res in (
        api.get("/api/auth/session"),
        api.get("/api/workspaces"),
        api.get("/api/invitations"),
        api.post("/api/workspaces", {"name": "X"}),
    ):
        assert res.status_code == 401
        assert res.json()["error"]["code"] == "UNAUTHENTICATED"


def test_login_rate_limit_per_email(app: FastAPI) -> None:
    api = Api(app)
    api.register("ada@example.com")
    for _ in range(10):
        assert api.login("ada@example.com", "Wrong-password-123").status_code == 401
    blocked = api.login("ada@example.com")  # even the right password is refused while limited
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"
    assert 1 <= int(blocked.headers["Retry-After"]) <= 900


def test_successful_login_resets_the_email_counter(app: FastAPI) -> None:
    api = Api(app)
    api.register("ada@example.com")
    for _ in range(9):
        api.login("ada@example.com", "Wrong-password-123")
    assert api.login("ada@example.com").status_code == 200
    for _ in range(9):
        assert api.login("ada@example.com", "Wrong-password-123").status_code == 401


def test_login_rate_limit_per_ip_across_many_emails(app: FastAPI) -> None:
    api = Api(app)
    codes = [api.login(f"user{i}@example.com", "Wrong-password-123").status_code for i in range(31)]
    assert codes[:30] == [401] * 30 and codes[30] == 429


def test_registration_rate_limit_per_ip(app: FastAPI, engine: Engine) -> None:
    api = Api(app)
    codes = [api.register(f"new{i}@example.com").status_code for i in range(11)]
    assert codes[:10] == [202] * 10
    assert codes[10] == 429
    blocked = api.register("one-more@example.com")
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"
    assert int(blocked.headers["Retry-After"]) > 0
    # Rejected attempts do not create accounts or send email.
    assert emails_to(engine, "new10@example.com") == []
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM users")).scalar_one() == 10


def test_rate_limit_window_expires(app: FastAPI, engine: Engine) -> None:
    api = Api(app)
    api.register("ada@example.com")
    for _ in range(11):
        api.login("ada@example.com", "Wrong-password-123")
    assert api.login("ada@example.com").status_code == 429
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE rate_limit_buckets SET window_start = window_start - interval '16 minutes'")
        )
    assert api.login("ada@example.com").status_code == 200


def test_outdated_password_hashes_are_upgraded_on_login(app: FastAPI, engine: Engine) -> None:
    api = Api(app)
    api.register("ada@example.com")
    old = Passwords(fast=False).hash(PASSWORD)  # different parameters than the test hasher
    with engine.begin() as conn:
        conn.execute(text("UPDATE users SET password_hash = :h"), {"h": old})
    assert api.login("ada@example.com").status_code == 200
    with engine.connect() as conn:
        assert conn.execute(text("SELECT password_hash FROM users")).scalar_one() != old


# ----------------------------------------------------------------- session lifecycle
def test_logout_revokes_the_session_server_side(app: FastAPI, engine: Engine) -> None:
    user = signup(app, engine, "ada@example.com")
    stolen = user.api.http.cookies["kf_session"]
    assert user.api.post("/api/auth/logout").status_code == 204
    assert "kf_session" not in user.api.http.cookies
    # Replaying the old cookie value does not work: the session is revoked in the database.
    replay = Api(app)
    replay.replace_cookie("kf_session", stolen)
    assert replay.get("/api/auth/session").status_code == 401


def test_logout_all_ends_every_session(app: FastAPI, engine: Engine) -> None:
    laptop = signup(app, engine, "ada@example.com")
    phone = Api(app)
    assert phone.login("ada@example.com").status_code == 200
    assert laptop.api.post("/api/auth/logout-all").status_code == 204
    assert phone.get("/api/auth/session").status_code == 401
    assert laptop.api.get("/api/auth/session").status_code == 401


def test_idle_sessions_expire(app: FastAPI, engine: Engine) -> None:
    user = signup(app, engine, "ada@example.com")
    with engine.begin() as conn:
        conn.execute(text("UPDATE sessions SET last_seen_at = now() - interval '8 days'"))
    assert user.api.get("/api/auth/session").status_code == 401


def test_active_sessions_slide_and_absolute_expiry_still_applies(app: FastAPI, engine: Engine) -> None:
    user = signup(app, engine, "ada@example.com")
    with engine.begin() as conn:
        conn.execute(text("UPDATE sessions SET last_seen_at = now() - interval '6 days'"))
    assert user.api.get("/api/auth/session").status_code == 200
    with engine.connect() as conn:
        assert conn.execute(
            text("SELECT last_seen_at > now() - interval '1 minute' FROM sessions")
        ).scalar_one()
    with engine.begin() as conn:
        conn.execute(text("UPDATE sessions SET expires_at = now() - interval '1 second'"))
    assert user.api.get("/api/auth/session").status_code == 401


def test_tampered_session_cookie_is_rejected(app: FastAPI, engine: Engine) -> None:
    user = signup(app, engine, "ada@example.com")
    user.api.replace_cookie("kf_session", user.api.http.cookies["kf_session"][:-2] + "xx")
    assert user.api.get("/api/auth/session").status_code == 401


def test_deactivating_a_user_ends_their_sessions(app: FastAPI, engine: Engine) -> None:
    user = signup(app, engine, "ada@example.com")
    with engine.begin() as conn:
        conn.execute(text("UPDATE users SET is_active = false"))
    assert user.api.get("/api/auth/session").status_code == 401
