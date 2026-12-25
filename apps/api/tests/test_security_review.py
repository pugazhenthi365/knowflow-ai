"""Security review: attacks across all endpoints."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from knowflow_api.security import rate_limit
from sqlalchemy import Engine, text

from tests.support import (
    PASSWORD,
    Api,
    User,
    add_document,
    add_member,
    ask,
    create_collection,
    create_workspace,
    signup,
)

SECRET_TEXT = "The merger codename is Bluebird."


@pytest.fixture(autouse=True)
def _clean(client: TestClient) -> Iterator[None]:
    yield


@pytest.fixture
def victim(app: FastAPI, engine: Engine) -> tuple[User, dict[str, str]]:
    owner = signup(app, engine, "victim@example.com")
    ws = create_workspace(owner, "Victim")
    col = create_collection(owner, ws)
    doc = add_document(app, owner, ws, col, "secret.md", SECRET_TEXT)
    answer = ask(owner, ws, "What is the merger codename?").json()
    assert "Bluebird" in answer["answer"]["content"]
    return owner, {
        "workspace_id": ws,
        "collection_id": col,
        "document_id": doc,
        "passage_id": answer["answer"]["citations"][0]["chunk_id"],
        "conversation_id": answer["conversation"]["id"],
        "message_id": answer["answer"]["id"],
        "user_id": owner.id,
        "invitation_id": str(uuid.uuid4()),
    }


BODIES: dict[str, object] = {
    "/search": {"query": "merger codename"},
    "/messages": {"question": "merger codename?"},
    "/feedback": {"rating": "positive"},
    "/conversations": {"title": "x"},
    "/collections": {"name": "x"},
    "/invitations": {"email": "x@example.com", "role": "member"},
    "/transfer-ownership": {"user_id": str(uuid.uuid4())},
}


def _workspace_routes(app: FastAPI) -> list[tuple[str, str]]:
    paths = app.openapi()["paths"]
    return [(m.upper(), p) for p, item in paths.items() for m in item if "{workspace_id}" in p]


def _call(user: User, method: str, path: str, ids: dict[str, str]) -> int:
    url = re.sub(r"\{(\w+)\}", lambda m: ids[m.group(1)], path)
    headers = {"X-CSRF-Token": user.api.csrf(), "Origin": "http://localhost:5173"}
    if method == "POST" and path.endswith("/documents"):
        res = user.api.http.post(url, files={"file": ("a.txt", b"hello")}, headers=headers)
    else:
        body = next((b for end, b in BODIES.items() if path.endswith(end)), None)
        if method in ("PATCH", "PUT") and body is None:
            body = {"role": "viewer" if "collections" in path else "member"} if "members" in path else {}
            if method == "PATCH" and "members" not in path:
                field = "title" if "documents" in path or "conversations" in path else "name"
                body = {field: "x"}
        json = body if method != "GET" and method != "DELETE" else None
        res = user.api.http.request(method, url, json=json, headers=headers)
    assert "Bluebird" not in res.text
    return int(res.status_code)


def test_every_workspace_route_is_closed_to_outsiders(
    app: FastAPI, engine: Engine, victim: tuple[User, dict[str, str]]
) -> None:
    """Runs over the API schema, so an endpoint added later is covered automatically."""
    _, ids = victim
    attacker = signup(app, engine, "attacker@example.com")
    own = create_workspace(attacker, "Own")
    routes = _workspace_routes(app)
    assert len(routes) >= 35
    for method, path in routes:
        assert _call(attacker, method, path, ids) == 404, f"{method} {path}"
        # The attacker's own workspace with the victim's object ids.
        if re.search(r"\{(collection|document|conversation|invitation)_id\}", path):
            assert _call(attacker, method, path, {**ids, "workspace_id": own}) == 404, f"own {method} {path}"
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM documents")).scalar_one() == 1


def test_a_plain_member_cannot_reach_ungranted_content(
    app: FastAPI, engine: Engine, victim: tuple[User, dict[str, str]]
) -> None:
    owner, ids = victim
    member = signup(app, engine, "member@example.com")
    add_member(owner, ids["workspace_id"], member)
    for method, path in _workspace_routes(app):
        if re.search(r"\{(collection|document|conversation)_id\}", path):
            assert _call(member, method, path, ids) == 404, f"{method} {path}"


def test_every_route_needs_a_session_except_the_public_ones(app: FastAPI) -> None:
    public = {
        "/api/metrics", "/api/auth/csrf", "/api/auth/register",
        "/api/auth/login", "/api/auth/logout", "/api/auth/verify-email", "/api/auth/verify-email/resend",
        "/api/auth/password-reset/request", "/api/auth/password-reset/confirm",
    }  # fmt: skip
    anonymous = Api(app)
    checked = 0
    for path, item in app.openapi()["paths"].items():
        for method in item:
            url = re.sub(r"\{\w+\}", str(uuid.uuid4()), path)
            headers = {"X-CSRF-Token": anonymous.csrf(), "Origin": "http://localhost:5173"}
            res = anonymous.http.request(method.upper(), url, json={}, headers=headers)
            if path in public or path.startswith("/api/health"):
                continue
            checked += 1
            assert res.status_code == 401, f"{method} {path}: {res.status_code}"
    assert checked >= 40


def test_state_changes_need_a_csrf_token(victim: tuple[User, dict[str, str]], app: FastAPI) -> None:
    owner, ids = victim
    for method, path in _workspace_routes(app):
        if method == "GET":
            continue
        url = re.sub(r"\{(\w+)\}", lambda m: ids[m.group(1)], path)
        res = owner.api.http.request(method, url, json={}, headers={"Origin": "http://localhost:5173"})
        assert res.status_code == 403 and res.json()["error"]["code"].startswith("CSRF"), f"{method} {path}"


@pytest.mark.parametrize(
    "payload",
    [
        "' OR 1=1 --",
        "'); DROP TABLE documents; --",
        "\\'; SELECT pg_sleep(5) --",
        "foo & | ! <-> :* ( )",
        "%' UNION SELECT content FROM document_chunks --",
        "\u0000null byte",
        "{{7*7}} ${7*7}",
    ],
)
def test_sql_injection_attempts_are_plain_text(
    app: FastAPI, engine: Engine, victim: tuple[User, dict[str, str]], payload: str
) -> None:
    attacker = signup(app, engine, "attacker@example.com")
    ws = create_workspace(attacker, "Own")
    base = f"/api/workspaces/{ws}"
    responses = [
        attacker.api.post(f"{base}/search", {"query": payload}),
        attacker.api.http.get(f"{base}/documents", params={"q": payload}),
        attacker.api.post(f"{base}/collections", {"name": payload}),
        ask(attacker, ws, payload),
    ]
    for res in responses:
        assert res.status_code in (200, 201, 422), res.text
        assert ("\u0000" in payload) == (res.status_code == 422)
        assert "Bluebird" not in res.text
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM documents")).scalar_one() == 1


def test_malformed_identifiers_are_rejected(victim: tuple[User, dict[str, str]]) -> None:
    owner, ids = victim
    for bad in ("1", "..%2f..%2fetc%2fpasswd", "' OR 1=1"):
        assert owner.api.http.get(f"/api/workspaces/{ids['workspace_id']}/documents/{bad}").status_code in (
            404,
            422,
        )


def test_a_session_ends_on_the_server(victim: tuple[User, dict[str, str]]) -> None:
    owner, ids = victim
    url = f"/api/workspaces/{ids['workspace_id']}/documents/{ids['document_id']}/content"
    cookies = dict(owner.api.http.cookies)
    assert owner.api.get(url).status_code == 200
    owner.api.post("/api/auth/logout")
    owner.api.http.cookies.update(cookies)  # a stolen copy of the old cookie
    assert owner.api.get(url).status_code == 401


def test_uploads_are_rate_limited(
    victim: tuple[User, dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, ids = victim
    limit = next(v for k, v in vars(rate_limit).items() if k.startswith("UPLOAD"))
    monkeypatch.setattr(
        "knowflow_api.security.rate_limit." + next(k for k in vars(rate_limit) if k.startswith("UPLOAD")),
        type(limit)(limit.name, 2, limit.window),
    )
    url = f"/api/workspaces/{ids['workspace_id']}/collections/{ids['collection_id']}/documents"
    codes = [owner.api.upload(url, "a.txt", f"text {i}".encode()).status_code for i in range(3)]
    assert codes[-1] == 429


def test_private_content_never_reaches_the_logs(
    app: FastAPI, engine: Engine, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.DEBUG, logger="knowflow")
    user = signup(app, engine, "private.person@example.com")
    ws = create_workspace(user, "Hidden Name GmbH")
    col = create_collection(user, ws, "Board minutes")
    add_document(app, user, ws, col, "layoff-plan.md", SECRET_TEXT)
    add_document(app, user, ws, col, "salaries.pdf", b"%PDF-1.7 broken")
    ask(user, ws, "What is the merger codename?")
    user.api.http.get(f"/api/workspaces/{ws}/documents", params={"q": "layoff"})
    output = capsys.readouterr()
    logs = (
        output.out
        + output.err
        + "\n".join(str(r.__dict__) for r in caplog.records if r.name.startswith("knowflow"))
    )
    assert "Question answered" in logs and "Document indexed" in logs
    session = next(v for k, v in user.api.http.cookies.items() if "session" in k)
    for private in (
        "Bluebird", "merger", "layoff", "salaries", "Board minutes", "Hidden Name",
        "private.person", PASSWORD, session, user.api.csrf(),
    ):  # fmt: skip
        assert private not in logs, private


def test_error_responses_reveal_no_internals(victim: tuple[User, dict[str, str]]) -> None:
    owner, ids = victim
    for res in (
        owner.api.get(f"/api/workspaces/{ids['workspace_id']}/documents/{uuid.uuid4()}"),
        owner.api.post(f"/api/workspaces/{ids['workspace_id']}/search", {"query": 5}),
        owner.api.get("/api/nope"),
    ):
        assert 400 <= res.status_code < 500
        assert not re.search(r"Traceback|sqlalchemy|psycopg|/root/|knowflow_api", res.text)
