"""Invitation lifecycle: invite, resend, list, accept, reject, revoke, expire."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tests.support import Api, User, create_workspace, emails_to, signup, token_from_latest_email


@pytest.fixture(autouse=True)
def _clean(client: TestClient) -> Iterator[None]:
    yield


@pytest.fixture
def owner(app: FastAPI, engine: Engine) -> User:
    return signup(app, engine, "owner@example.com", name="Olivia Owner")


@pytest.fixture
def ws(owner: User) -> str:
    return create_workspace(owner, "Acme Research")


def _invite(user: User, ws: str, email: str, role: str = "member") -> dict[str, object]:
    res = user.api.post(f"/api/workspaces/{ws}/invitations", {"email": email, "role": role})
    assert res.status_code == 201, res.text
    return dict(res.json())


def test_invite_emails_the_address_and_lists_as_pending(owner: User, ws: str, engine: Engine) -> None:
    inv = _invite(owner, ws, "New.Person@Example.com", "admin")
    assert inv["email"] == "new.person@example.com" and inv["role"] == "admin" and inv["status"] == "pending"
    [email] = emails_to(engine, "new.person@example.com")
    assert email["subject"] == "You're invited to Acme Research on KnowFlow AI"
    assert (
        "Olivia Owner invited you" in email["text"] and "http://localhost:5173/invitations" in email["text"]
    )
    pending = owner.api.get(f"/api/workspaces/{ws}/invitations").json()
    assert [(i["email"], i["invited_by"]) for i in pending] == [("new.person@example.com", "Olivia Owner")]


def test_full_lifecycle_for_someone_without_an_account(
    owner: User, ws: str, app: FastAPI, engine: Engine
) -> None:
    _invite(owner, ws, "newbie@example.com")
    newbie = signup(app, engine, "newbie@example.com")
    mine = newbie.api.get("/api/invitations").json()
    assert mine["email_verified"] is True
    [inv] = mine["invitations"]
    assert inv["workspace"]["name"] == "Acme Research" and inv["invited_by"] == "Olivia Owner"

    res = newbie.api.post(f"/api/invitations/{inv['id']}/accept")
    assert res.status_code == 200
    assert res.json() == {"id": ws, "name": "Acme Research", "slug": "acme-research", "role": "member"}
    assert newbie.api.get(f"/api/workspaces/{ws}").status_code == 200
    assert newbie.api.get("/api/invitations").json()["invitations"] == []
    assert owner.api.get(f"/api/workspaces/{ws}/invitations").json() == []


def test_unverified_users_cannot_see_or_accept_invitations(
    owner: User, ws: str, app: FastAPI, engine: Engine
) -> None:
    inv = _invite(owner, ws, "newbie@example.com")
    newbie = signup(app, engine, "newbie@example.com", verified=False)
    assert newbie.api.get("/api/invitations").json() == {"email_verified": False, "invitations": []}
    res = newbie.api.post(f"/api/invitations/{inv['id']}/accept")
    assert res.status_code == 403 and res.json()["error"]["code"] == "EMAIL_NOT_VERIFIED"
    token = token_from_latest_email(engine, "newbie@example.com", "/verify-email")
    newbie.api.post("/api/auth/verify-email", {"token": token})
    assert newbie.api.post(f"/api/invitations/{inv['id']}/accept").status_code == 200


def test_someone_else_cannot_accept_an_invitation(owner: User, ws: str, app: FastAPI, engine: Engine) -> None:
    inv = _invite(owner, ws, "intended@example.com")
    thief = signup(app, engine, "thief@example.com")
    for action in ("accept", "reject"):
        res = thief.api.post(f"/api/invitations/{inv['id']}/{action}")
        assert res.status_code == 404 and res.json()["error"]["code"] == "INVITATION_NOT_FOUND"
    assert thief.api.get(f"/api/workspaces/{ws}").status_code == 404


def test_reject(owner: User, ws: str, app: FastAPI, engine: Engine) -> None:
    inv = _invite(owner, ws, "newbie@example.com")
    newbie = signup(app, engine, "newbie@example.com")
    assert newbie.api.post(f"/api/invitations/{inv['id']}/reject").status_code == 204
    assert newbie.api.get(f"/api/workspaces/{ws}").status_code == 404
    again = newbie.api.post(f"/api/invitations/{inv['id']}/accept")
    assert again.status_code == 404  # an answered invitation cannot be used
    with engine.connect() as conn:
        assert conn.execute(text("SELECT status FROM workspace_invitations")).scalar_one() == "rejected"


def test_revoke(owner: User, ws: str, app: FastAPI, engine: Engine) -> None:
    inv = _invite(owner, ws, "newbie@example.com")
    assert owner.api.delete(f"/api/workspaces/{ws}/invitations/{inv['id']}").status_code == 204
    newbie = signup(app, engine, "newbie@example.com")
    assert newbie.api.get("/api/invitations").json()["invitations"] == []
    assert newbie.api.post(f"/api/invitations/{inv['id']}/accept").status_code == 404
    assert owner.api.delete(f"/api/workspaces/{ws}/invitations/{inv['id']}").status_code == 404


def test_expired_invitations_cannot_be_accepted(owner: User, ws: str, app: FastAPI, engine: Engine) -> None:
    inv = _invite(owner, ws, "newbie@example.com")
    newbie = signup(app, engine, "newbie@example.com")
    with engine.begin() as conn:
        conn.execute(text("UPDATE workspace_invitations SET expires_at = now() - interval '1 second'"))
    assert newbie.api.get("/api/invitations").json()["invitations"] == []
    res = newbie.api.post(f"/api/invitations/{inv['id']}/accept")
    assert res.status_code == 410 and res.json()["error"]["code"] == "INVITATION_EXPIRED"


def test_reinviting_refreshes_the_pending_invitation(owner: User, ws: str, engine: Engine) -> None:
    first = _invite(owner, ws, "newbie@example.com", "member")
    second = _invite(owner, ws, "newbie@example.com", "admin")
    assert first["id"] == second["id"] and second["role"] == "admin"
    assert len(emails_to(engine, "newbie@example.com")) == 2
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM workspace_invitations")).scalar_one() == 1


def test_cannot_invite_an_existing_member(owner: User, ws: str) -> None:
    res = owner.api.post(f"/api/workspaces/{ws}/invitations", {"email": "owner@example.com"})
    assert res.status_code == 409 and res.json()["error"]["code"] == "ALREADY_MEMBER"


def test_owner_role_cannot_be_invited(owner: User, ws: str) -> None:
    res = owner.api.post(f"/api/workspaces/{ws}/invitations", {"email": "x@example.com", "role": "owner"})
    assert res.status_code == 422


def test_members_cannot_invite_or_see_invitations(owner: User, ws: str, app: FastAPI, engine: Engine) -> None:
    inv = _invite(owner, ws, "member@example.com")
    member = signup(app, engine, "member@example.com")
    member.api.post(f"/api/invitations/{inv['id']}/accept")
    assert member.api.post(f"/api/workspaces/{ws}/invitations", {"email": "y@example.com"}).status_code == 403
    assert member.api.get(f"/api/workspaces/{ws}/invitations").status_code == 403
    assert member.api.delete(f"/api/workspaces/{ws}/invitations/{inv['id']}").status_code == 403


def test_admins_can_invite(owner: User, ws: str, app: FastAPI, engine: Engine) -> None:
    inv = _invite(owner, ws, "admin@example.com", "admin")
    admin = signup(app, engine, "admin@example.com")
    admin.api.post(f"/api/invitations/{inv['id']}/accept")
    assert (
        admin.api.post(
            f"/api/workspaces/{ws}/invitations", {"email": "z@example.com", "role": "admin"}
        ).status_code
        == 201
    )


def test_accepting_twice_does_not_change_an_existing_membership(
    owner: User, ws: str, app: FastAPI, engine: Engine
) -> None:
    first = _invite(owner, ws, "newbie@example.com", "admin")
    newbie = signup(app, engine, "newbie@example.com")
    newbie.api.post(f"/api/invitations/{first['id']}/accept")
    # A stale second invitation created directly in the database (e.g. before acceptance raced)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO workspace_invitations (workspace_id, email, role, expires_at) "
                "VALUES (:ws, 'newbie@example.com', 'member', now() + interval '1 day')"
            ),
            {"ws": ws},
        )
        second_id = conn.execute(
            text("SELECT id FROM workspace_invitations WHERE status = 'pending'")
        ).scalar_one()
    res = newbie.api.post(f"/api/invitations/{second_id}/accept")
    assert res.status_code == 200 and res.json()["role"] == "admin"


def test_invitation_rate_limit_per_workspace(owner: User, ws: str) -> None:
    codes = [
        owner.api.post(f"/api/workspaces/{ws}/invitations", {"email": f"p{i}@example.com"}).status_code
        for i in range(51)
    ]
    assert codes[:50] == [201] * 50 and codes[50] == 429


def test_my_invitations_requires_login(app: FastAPI) -> None:
    assert Api(app).get("/api/invitations").status_code == 401
