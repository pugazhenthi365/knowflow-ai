"""Audit events for security and membership actions."""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tests.support import PASSWORD, Api, add_member, create_workspace, signup, token_from_latest_email


@pytest.fixture(autouse=True)
def _clean(client: TestClient) -> Iterator[None]:
    yield


def _events(engine: Engine) -> list[dict[str, object]]:
    with engine.connect() as conn:
        rows = (
            conn.execute(
                text(
                    "SELECT action, actor_user_id::text AS actor, workspace_id::text AS ws, target_type, "
                    "details, ip_address, request_id FROM audit_events ORDER BY created_at"
                )
            )
            .mappings()
            .all()
        )
    return [dict(r) for r in rows]


def test_security_and_membership_actions_are_audited(app: FastAPI, engine: Engine) -> None:
    owner = signup(app, engine, "owner@example.com")
    member = signup(app, engine, "member@example.com")
    Api(app).login("owner@example.com", "Wrong-password-123")
    Api(app).login("ghost@example.com", "Wrong-password-123")
    ws = create_workspace(owner, "Acme")
    owner.api.patch(f"/api/workspaces/{ws}", {"name": "Acme Labs"})
    add_member(owner, ws, member)
    owner.api.patch(f"/api/workspaces/{ws}/members/{member.id}", {"role": "admin"})
    owner.api.delete(f"/api/workspaces/{ws}/members/{member.id}")
    inv = owner.api.post(f"/api/workspaces/{ws}/invitations", {"email": "x@example.com"}).json()
    owner.api.delete(f"/api/workspaces/{ws}/invitations/{inv['id']}")
    Api(app).post("/api/auth/password-reset/request", {"email": "member@example.com"})
    token = token_from_latest_email(engine, "member@example.com", "/reset-password")
    Api(app).post("/api/auth/password-reset/confirm", {"token": token, "new_password": "Another-pass-123"})
    owner.api.post("/api/auth/logout-all")

    actions = [e["action"] for e in _events(engine)]
    for expected in [
        "auth.registered",
        "auth.email_verified",
        "auth.login_succeeded",
        "auth.login_failed",
        "workspace.created",
        "workspace.updated",
        "invitation.created",
        "invitation.accepted",
        "member.role_changed",
        "member.removed",
        "invitation.revoked",
        "auth.password_reset_requested",
        "auth.password_reset_completed",
        "auth.logout_all",
    ]:
        assert expected in actions, expected

    role_change = next(e for e in _events(engine) if e["action"] == "member.role_changed")
    assert role_change["actor"] == owner.id and role_change["ws"] == ws
    assert role_change["details"] == {"old_role": "member", "new_role": "admin"}
    assert role_change["ip_address"] == "testclient" and role_change["request_id"]

    failures = [e for e in _events(engine) if e["action"] == "auth.login_failed"]
    assert sorted(f["details"]["reason"] for f in failures) == ["unknown_email", "wrong_password"]  # type: ignore[index]


def test_audit_details_never_contain_secrets(app: FastAPI, engine: Engine) -> None:
    owner = signup(app, engine, "owner@example.com")
    Api(app).post("/api/auth/password-reset/request", {"email": "owner@example.com"})
    token = token_from_latest_email(engine, "owner@example.com", "/reset-password")
    Api(app).post("/api/auth/password-reset/confirm", {"token": token, "new_password": "Another-pass-123"})
    dump = json.dumps(_events(engine), default=str)
    for secret in (PASSWORD, "Another-pass-123", token, owner.api.http.cookies.get("kf_session") or "x" * 40):
        assert secret not in dump


def test_deleting_a_workspace_keeps_its_audit_history(app: FastAPI, engine: Engine) -> None:
    owner = signup(app, engine, "owner@example.com")
    ws = create_workspace(owner, "Acme")
    owner.api.delete(f"/api/workspaces/{ws}")
    deleted = next(e for e in _events(engine) if e["action"] == "workspace.deleted")
    assert deleted["ws"] is None and deleted["details"] == {"name": "Acme", "slug": "acme"}
