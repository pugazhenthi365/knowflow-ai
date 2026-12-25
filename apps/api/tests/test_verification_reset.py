"""Email verification and password reset."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tests.support import PASSWORD, Api, emails_to, signup, token_from_latest_email

NEW_PASSWORD = "Brand-new-password-77"


@pytest.fixture(autouse=True)
def _clean(client: TestClient) -> Iterator[None]:
    yield


# ----------------------------------------------------------------- verification
def test_verification_link_verifies_once(app: FastAPI, engine: Engine) -> None:
    api = Api(app)
    api.register("ada@example.com")
    token = token_from_latest_email(engine, "ada@example.com", "/verify-email")
    assert api.post("/api/auth/verify-email", {"token": token}).status_code == 200
    api.login("ada@example.com")
    assert api.get("/api/auth/session").json()["user"]["email_verified"] is True
    again = api.post("/api/auth/verify-email", {"token": token})
    assert again.status_code == 400 and again.json()["error"]["code"] == "INVALID_TOKEN"


def test_expired_and_unknown_verification_tokens_are_rejected(app: FastAPI, engine: Engine) -> None:
    api = Api(app)
    api.register("ada@example.com")
    token = token_from_latest_email(engine, "ada@example.com", "/verify-email")
    with engine.begin() as conn:
        conn.execute(text("UPDATE auth_tokens SET expires_at = now() - interval '1 second'"))
    assert api.post("/api/auth/verify-email", {"token": token}).json()["error"]["code"] == "INVALID_TOKEN"
    assert api.post("/api/auth/verify-email", {"token": "x" * 43}).json()["error"]["code"] == "INVALID_TOKEN"


def test_tokens_are_stored_hashed(app: FastAPI, engine: Engine) -> None:
    Api(app).register("ada@example.com")
    token = token_from_latest_email(engine, "ada@example.com", "/verify-email")
    with engine.connect() as conn:
        stored = conn.execute(text("SELECT token_hash FROM auth_tokens")).scalar_one()
    assert stored != token and len(stored) == 64


def test_resend_replaces_the_previous_link(app: FastAPI, engine: Engine) -> None:
    user = signup(app, engine, "ada@example.com", verified=False)
    first = token_from_latest_email(engine, "ada@example.com", "/verify-email")
    assert user.api.post("/api/auth/verify-email/resend").status_code == 202
    second = token_from_latest_email(engine, "ada@example.com", "/verify-email")
    assert first != second
    assert (
        user.api.post("/api/auth/verify-email", {"token": first}).json()["error"]["code"] == "INVALID_TOKEN"
    )
    assert user.api.post("/api/auth/verify-email", {"token": second}).status_code == 200
    already = user.api.post("/api/auth/verify-email/resend")
    assert already.status_code == 409 and already.json()["error"]["code"] == "ALREADY_VERIFIED"


def test_resend_is_rate_limited(app: FastAPI, engine: Engine) -> None:
    user = signup(app, engine, "ada@example.com", verified=False)
    codes = [user.api.post("/api/auth/verify-email/resend").status_code for _ in range(4)]
    assert codes == [202, 202, 202, 429]


# ----------------------------------------------------------------- password reset
def test_reset_request_does_not_reveal_whether_the_email_exists(app: FastAPI, engine: Engine) -> None:
    Api(app).register("ada@example.com")
    known = Api(app).post("/api/auth/password-reset/request", {"email": "ada@example.com"})
    unknown = Api(app).post("/api/auth/password-reset/request", {"email": "nobody@example.com"})
    assert (
        (known.status_code, known.json())
        == (unknown.status_code, unknown.json())
        == (202, {"message": "If an account exists for this email, we have sent a password reset link."})
    )
    assert [e["subject"] for e in emails_to(engine, "ada@example.com")][
        -1
    ] == "Reset your KnowFlow AI password"
    assert emails_to(engine, "nobody@example.com") == []


def test_full_password_reset_flow_revokes_all_sessions(app: FastAPI, engine: Engine) -> None:
    user = signup(app, engine, "ada@example.com")
    other_device = Api(app)
    other_device.login("ada@example.com")

    anon = Api(app)
    anon.post("/api/auth/password-reset/request", {"email": "ada@example.com"})
    token = token_from_latest_email(engine, "ada@example.com", "/reset-password")
    res = anon.post("/api/auth/password-reset/confirm", {"token": token, "new_password": NEW_PASSWORD})
    assert res.status_code == 200

    assert user.api.get("/api/auth/session").status_code == 401
    assert other_device.get("/api/auth/session").status_code == 401
    assert Api(app).login("ada@example.com", PASSWORD).status_code == 401
    assert Api(app).login("ada@example.com", NEW_PASSWORD).status_code == 200
    reuse = anon.post(
        "/api/auth/password-reset/confirm", {"token": token, "new_password": "Yet-another-pass-1"}
    )
    assert reuse.json()["error"]["code"] == "INVALID_TOKEN"


def test_only_the_newest_reset_link_works(app: FastAPI, engine: Engine) -> None:
    Api(app).register("ada@example.com")
    api = Api(app)
    api.post("/api/auth/password-reset/request", {"email": "ada@example.com"})
    old = token_from_latest_email(engine, "ada@example.com", "/reset-password")
    api.post("/api/auth/password-reset/request", {"email": "ada@example.com"})
    new = token_from_latest_email(engine, "ada@example.com", "/reset-password")
    assert (
        api.post("/api/auth/password-reset/confirm", {"token": old, "new_password": NEW_PASSWORD}).status_code
        == 400
    )
    assert (
        api.post("/api/auth/password-reset/confirm", {"token": new, "new_password": NEW_PASSWORD}).status_code
        == 200
    )


def test_expired_reset_link_is_rejected(app: FastAPI, engine: Engine) -> None:
    Api(app).register("ada@example.com")
    api = Api(app)
    api.post("/api/auth/password-reset/request", {"email": "ada@example.com"})
    token = token_from_latest_email(engine, "ada@example.com", "/reset-password")
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE auth_tokens SET expires_at = now() - interval '1 second' "
                "WHERE purpose = 'reset_password'"
            )
        )
    res = api.post("/api/auth/password-reset/confirm", {"token": token, "new_password": NEW_PASSWORD})
    assert res.json()["error"]["code"] == "INVALID_TOKEN"


def test_verification_token_cannot_be_used_to_reset_a_password(app: FastAPI, engine: Engine) -> None:
    api = Api(app)
    api.register("ada@example.com")
    token = token_from_latest_email(engine, "ada@example.com", "/verify-email")
    res = api.post("/api/auth/password-reset/confirm", {"token": token, "new_password": NEW_PASSWORD})
    assert res.json()["error"]["code"] == "INVALID_TOKEN"


def test_reset_also_verifies_the_email(app: FastAPI, engine: Engine) -> None:
    Api(app).register("ada@example.com")
    api = Api(app)
    api.post("/api/auth/password-reset/request", {"email": "ada@example.com"})
    token = token_from_latest_email(engine, "ada@example.com", "/reset-password")
    api.post("/api/auth/password-reset/confirm", {"token": token, "new_password": NEW_PASSWORD})
    api.login("ada@example.com", NEW_PASSWORD)
    assert api.get("/api/auth/session").json()["user"]["email_verified"] is True


def test_reset_requests_are_rate_limited_per_email(app: FastAPI) -> None:
    api = Api(app)
    codes = [
        api.post("/api/auth/password-reset/request", {"email": "ada@example.com"}).status_code
        for _ in range(4)
    ]
    assert codes == [202, 202, 202, 429]


def test_new_password_must_meet_the_policy(app: FastAPI, engine: Engine) -> None:
    Api(app).register("ada@example.com")
    api = Api(app)
    api.post("/api/auth/password-reset/request", {"email": "ada@example.com"})
    token = token_from_latest_email(engine, "ada@example.com", "/reset-password")
    res = api.post("/api/auth/password-reset/confirm", {"token": token, "new_password": "short"})
    assert res.status_code == 422
