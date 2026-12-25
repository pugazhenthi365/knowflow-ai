"""Cross-workspace isolation: a user can never read or change another workspace, whatever IDs they send."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tests.support import User, add_member, create_workspace, signup


@pytest.fixture(autouse=True)
def _clean(client: TestClient) -> Iterator[None]:
    yield


@pytest.fixture
def two_tenants(app: FastAPI, engine: Engine) -> dict[str, object]:
    acme_owner = signup(app, engine, "owner@acme.example.com")
    globex_owner = signup(app, engine, "owner@globex.example.com")
    globex_member = signup(app, engine, "member@globex.example.com")
    acme = create_workspace(acme_owner, "Acme")
    globex = create_workspace(globex_owner, "Globex")
    add_member(globex_owner, globex, globex_member)
    invitation = globex_owner.api.post(
        f"/api/workspaces/{globex}/invitations", {"email": "x@example.com"}
    ).json()
    return {
        "acme": acme,
        "globex": globex,
        "attacker": acme_owner,
        "victim_owner": globex_owner,
        "victim_member": globex_member,
        "invitation": invitation["id"],
    }


def test_every_workspace_endpoint_hides_other_workspaces(two_tenants: dict[str, object]) -> None:
    attacker: User = two_tenants["attacker"]  # type: ignore[assignment]
    victim: User = two_tenants["victim_member"]  # type: ignore[assignment]
    globex = two_tenants["globex"]
    inv = two_tenants["invitation"]
    probes = [
        attacker.api.get(f"/api/workspaces/{globex}"),
        attacker.api.patch(f"/api/workspaces/{globex}", {"name": "Pwned"}),
        attacker.api.delete(f"/api/workspaces/{globex}"),
        attacker.api.get(f"/api/workspaces/{globex}/members"),
        attacker.api.patch(f"/api/workspaces/{globex}/members/{victim.id}", {"role": "admin"}),
        attacker.api.delete(f"/api/workspaces/{globex}/members/{victim.id}"),
        attacker.api.get(f"/api/workspaces/{globex}/invitations"),
        attacker.api.post(f"/api/workspaces/{globex}/invitations", {"email": "attacker2@example.com"}),
        attacker.api.delete(f"/api/workspaces/{globex}/invitations/{inv}"),
    ]
    for res in probes:
        assert res.status_code == 404, (res.request.method, res.request.url, res.text)
        assert res.json()["error"]["code"] == "WORKSPACE_NOT_FOUND"


def test_a_missing_workspace_and_a_foreign_one_look_the_same(two_tenants: dict[str, object]) -> None:
    attacker: User = two_tenants["attacker"]  # type: ignore[assignment]
    foreign = attacker.api.get(f"/api/workspaces/{two_tenants['globex']}")
    missing = attacker.api.get("/api/workspaces/00000000-0000-0000-0000-000000000000")
    assert (foreign.status_code, foreign.json()["error"]["code"]) == (
        missing.status_code,
        missing.json()["error"]["code"],
    )


def test_nothing_changed_in_the_victim_workspace(two_tenants: dict[str, object], engine: Engine) -> None:
    test_every_workspace_endpoint_hides_other_workspaces(two_tenants)
    with engine.connect() as conn:
        name = conn.execute(
            text("SELECT name FROM workspaces WHERE id = :id"), {"id": two_tenants["globex"]}
        ).scalar_one()
        roles = (
            conn.execute(
                text("SELECT role FROM workspace_memberships WHERE workspace_id = :id ORDER BY role"),
                {"id": two_tenants["globex"]},
            )
            .scalars()
            .all()
        )
        targeted = conn.execute(
            text("SELECT status FROM workspace_invitations WHERE id = :id"), {"id": two_tenants["invitation"]}
        ).scalar_one()
        attacker_invites = conn.execute(
            text("SELECT count(*) FROM workspace_invitations WHERE email = 'attacker2@example.com'")
        ).scalar_one()
    assert name == "Globex" and roles == ["member", "owner"]
    assert targeted == "pending" and attacker_invites == 0


def test_a_member_id_from_another_workspace_cannot_be_targeted(two_tenants: dict[str, object]) -> None:
    """Admin of Acme names a Globex user id inside the Acme URL: still not found."""
    attacker: User = two_tenants["attacker"]  # type: ignore[assignment]
    victim: User = two_tenants["victim_member"]  # type: ignore[assignment]
    res = attacker.api.delete(f"/api/workspaces/{two_tenants['acme']}/members/{victim.id}")
    assert res.status_code == 404 and res.json()["error"]["code"] == "MEMBER_NOT_FOUND"


def test_an_invitation_id_from_another_workspace_cannot_be_revoked(two_tenants: dict[str, object]) -> None:
    attacker: User = two_tenants["attacker"]  # type: ignore[assignment]
    res = attacker.api.delete(
        f"/api/workspaces/{two_tenants['acme']}/invitations/{two_tenants['invitation']}"
    )
    assert res.status_code == 404 and res.json()["error"]["code"] == "INVITATION_NOT_FOUND"


def test_removed_members_lose_access_immediately(two_tenants: dict[str, object]) -> None:
    owner: User = two_tenants["victim_owner"]  # type: ignore[assignment]
    member: User = two_tenants["victim_member"]  # type: ignore[assignment]
    assert member.api.get(f"/api/workspaces/{two_tenants['globex']}").status_code == 200
    owner.api.delete(f"/api/workspaces/{two_tenants['globex']}/members/{member.id}")
    assert member.api.get(f"/api/workspaces/{two_tenants['globex']}").status_code == 404
    assert member.api.get("/api/workspaces").json() == []


def test_malformed_workspace_ids_are_validation_errors(two_tenants: dict[str, object]) -> None:
    attacker: User = two_tenants["attacker"]  # type: ignore[assignment]
    res = attacker.api.get("/api/workspaces/not-a-uuid")
    assert res.status_code == 422
