"""Workspace management and role-based access (owner > admin > member)."""

from __future__ import annotations

import threading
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
def team(app: FastAPI, engine: Engine) -> dict[str, object]:
    """A workspace with an owner, an admin and two members."""
    owner = signup(app, engine, "owner@example.com", name="Olivia Owner")
    admin = signup(app, engine, "admin@example.com", name="Adam Admin")
    member = signup(app, engine, "member@example.com", name="Mia Member")
    member2 = signup(app, engine, "member2@example.com", name="Max Member")
    ws = create_workspace(owner, "Acme Research")
    add_member(owner, ws, admin, "admin")
    add_member(owner, ws, member)
    add_member(owner, ws, member2)
    return {"ws": ws, "owner": owner, "admin": admin, "member": member, "member2": member2}


def _role(user: User, ws: str, target: User) -> str:
    members = user.api.get(f"/api/workspaces/{ws}/members").json()
    return next(m["role"] for m in members if m["user_id"] == target.id)


# ----------------------------------------------------------------- create / list / switch
def test_creator_becomes_owner_and_slug_is_derived(app: FastAPI, engine: Engine) -> None:
    owner = signup(app, engine, "owner@example.com")
    res = owner.api.post("/api/workspaces", {"name": "Acme Research & Development"})
    assert res.status_code == 201
    body = res.json()
    assert (
        body["slug"] == "acme-research-development" and body["role"] == "owner" and body["member_count"] == 1
    )


def test_duplicate_names_get_unique_slugs_and_explicit_slug_conflicts(app: FastAPI, engine: Engine) -> None:
    owner = signup(app, engine, "owner@example.com")
    a = owner.api.post("/api/workspaces", {"name": "Acme"}).json()
    b = owner.api.post("/api/workspaces", {"name": "Acme"}).json()
    assert a["slug"] == "acme" and b["slug"].startswith("acme-") and a["slug"] != b["slug"]
    taken = owner.api.post("/api/workspaces", {"name": "Other", "slug": "acme"})
    assert taken.status_code == 409 and taken.json()["error"]["code"] == "SLUG_TAKEN"


def test_a_user_can_belong_to_several_workspaces_with_different_roles(
    team: dict[str, object], app: FastAPI, engine: Engine
) -> None:
    member: User = team["member"]  # type: ignore[assignment]
    own = create_workspace(member, "Mia's Lab")
    workspaces = {w["id"]: w["role"] for w in member.api.get("/api/workspaces").json()}
    assert workspaces == {team["ws"]: "member", own: "owner"}
    session = member.api.get("/api/auth/session").json()
    assert {w["id"] for w in session["workspaces"]} == {team["ws"], own}  # used by the switcher


def test_workspace_list_only_contains_own_workspaces(
    team: dict[str, object], app: FastAPI, engine: Engine
) -> None:
    outsider = signup(app, engine, "outsider@example.com")
    create_workspace(outsider, "Outsider Inc")
    names = [w["name"] for w in outsider.api.get("/api/workspaces").json()]
    assert names == ["Outsider Inc"]


# ----------------------------------------------------------------- rename / delete
@pytest.mark.parametrize(("who", "status"), [("owner", 200), ("admin", 200), ("member", 403)])
def test_rename_requires_admin(team: dict[str, object], who: str, status: int) -> None:
    user: User = team[who]  # type: ignore[assignment]
    res = user.api.patch(f"/api/workspaces/{team['ws']}", {"name": "Renamed"})
    assert res.status_code == status
    if status == 403:
        assert res.json()["error"]["code"] == "FORBIDDEN"


@pytest.mark.parametrize(("who", "status"), [("admin", 403), ("member", 403), ("owner", 204)])
def test_only_owners_can_delete(team: dict[str, object], engine: Engine, who: str, status: int) -> None:
    user: User = team[who]  # type: ignore[assignment]
    assert user.api.delete(f"/api/workspaces/{team['ws']}").status_code == status
    with engine.connect() as conn:
        remaining = conn.execute(text("SELECT count(*) FROM workspaces")).scalar_one()
        memberships = conn.execute(text("SELECT count(*) FROM workspace_memberships")).scalar_one()
    assert (remaining, memberships) == ((0, 0) if status == 204 else (1, 4))


# ----------------------------------------------------------------- roles
def test_every_member_can_see_the_member_list(team: dict[str, object]) -> None:
    member: User = team["member"]  # type: ignore[assignment]
    members = member.api.get(f"/api/workspaces/{team['ws']}/members").json()
    assert {m["email"]: m["role"] for m in members} == {
        "owner@example.com": "owner",
        "admin@example.com": "admin",
        "member@example.com": "member",
        "member2@example.com": "member",
    }


@pytest.mark.parametrize(
    ("actor", "target", "new_role", "status"),
    [
        ("owner", "member", "admin", 204),
        ("owner", "admin", "member", 204),
        ("owner", "member", "owner", 204),
        ("admin", "member", "admin", 204),
        ("admin", "member2", "member", 204),  # no-op
        ("admin", "member", "owner", 403),  # only owners grant owner
        ("admin", "owner", "member", 403),  # only owners change an owner
        ("member", "member2", "admin", 403),
        ("member", "member", "admin", 403),  # no self-promotion
    ],
)
def test_role_change_rules(
    team: dict[str, object], actor: str, target: str, new_role: str, status: int
) -> None:
    a: User = team[actor]  # type: ignore[assignment]
    t: User = team[target]  # type: ignore[assignment]
    before = _role(a, str(team["ws"]), t)
    res = a.api.patch(f"/api/workspaces/{team['ws']}/members/{t.id}", {"role": new_role})
    assert res.status_code == status, res.text
    owner: User = team["owner"]  # type: ignore[assignment]
    assert _role(owner, str(team["ws"]), t) == (new_role if status == 204 else before)


def test_owner_role_is_not_a_valid_invitation_role_or_unknown_role(team: dict[str, object]) -> None:
    owner: User = team["owner"]  # type: ignore[assignment]
    member: User = team["member"]  # type: ignore[assignment]
    res = owner.api.patch(f"/api/workspaces/{team['ws']}/members/{member.id}", {"role": "superuser"})
    assert res.status_code == 422


def test_the_last_owner_cannot_be_demoted_removed_or_leave(team: dict[str, object]) -> None:
    owner: User = team["owner"]  # type: ignore[assignment]
    ws = team["ws"]
    for res in (
        owner.api.patch(f"/api/workspaces/{ws}/members/{owner.id}", {"role": "admin"}),
        owner.api.delete(f"/api/workspaces/{ws}/members/{owner.id}"),
    ):
        assert res.status_code == 409 and res.json()["error"]["code"] == "LAST_OWNER"


def test_with_two_owners_one_can_step_down(team: dict[str, object]) -> None:
    owner: User = team["owner"]  # type: ignore[assignment]
    admin: User = team["admin"]  # type: ignore[assignment]
    ws = str(team["ws"])
    assert owner.api.patch(f"/api/workspaces/{ws}/members/{admin.id}", {"role": "owner"}).status_code == 204
    assert owner.api.patch(f"/api/workspaces/{ws}/members/{owner.id}", {"role": "member"}).status_code == 204
    assert _role(admin, ws, owner) == "member"


def test_concurrent_owner_demotions_cannot_leave_zero_owners(team: dict[str, object], engine: Engine) -> None:
    """Two owners demote each other at the same moment: exactly one must win."""
    owner: User = team["owner"]  # type: ignore[assignment]
    admin: User = team["admin"]  # type: ignore[assignment]
    ws = str(team["ws"])
    owner.api.patch(f"/api/workspaces/{ws}/members/{admin.id}", {"role": "owner"})
    results: list[int] = []
    barrier = threading.Barrier(2)

    def demote(actor: User, target: User) -> None:
        barrier.wait()
        results.append(
            actor.api.patch(f"/api/workspaces/{ws}/members/{target.id}", {"role": "member"}).status_code
        )

    threads = [
        threading.Thread(target=demote, args=(owner, admin)),
        threading.Thread(target=demote, args=(admin, owner)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    # Exactly one succeeds. The other is refused either as LAST_OWNER (both passed the role check
    # before the locks) or as FORBIDDEN (it re-read its own role after being demoted).
    assert sorted(results)[0] == 204 and sorted(results)[1] in (403, 409)
    with engine.connect() as conn:
        owners = conn.execute(
            text("SELECT count(*) FROM workspace_memberships WHERE role = 'owner'")
        ).scalar_one()
    assert owners == 1


@pytest.mark.parametrize(
    ("actor", "target", "status"),
    [
        ("owner", "admin", 204),
        ("admin", "member", 204),
        ("admin", "owner", 403),
        ("member", "member2", 403),
        ("member", "member", 204),  # leaving
        ("admin", "admin", 204),  # leaving
    ],
)
def test_member_removal_rules(team: dict[str, object], actor: str, target: str, status: int) -> None:
    a: User = team[actor]  # type: ignore[assignment]
    t: User = team[target]  # type: ignore[assignment]
    res = a.api.delete(f"/api/workspaces/{team['ws']}/members/{t.id}")
    assert res.status_code == status, res.text
    if status == 204:
        assert t.api.get(f"/api/workspaces/{team['ws']}").status_code == 404  # access is gone immediately


def test_removing_an_unknown_member_is_404(team: dict[str, object]) -> None:
    owner: User = team["owner"]  # type: ignore[assignment]
    res = owner.api.delete(f"/api/workspaces/{team['ws']}/members/00000000-0000-0000-0000-000000000000")
    assert res.status_code == 404 and res.json()["error"]["code"] == "MEMBER_NOT_FOUND"
