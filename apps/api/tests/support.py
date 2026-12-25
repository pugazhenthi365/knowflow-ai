"""Test helpers: a browser-like API client (cookies + CSRF header) and email inspection.

Emails are queued as ``email.send`` jobs in the same transaction as the action that caused
them; tests read the job payload (what the worker would deliver) to follow verification,
reset and invitation links exactly as a user would.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from knowflow_api.jobs import queue
from knowflow_api.jobs.documents import DOCUMENT_INGEST, STORAGE_DELETE, DocumentJobs
from knowflow_api.rag.retrieval import Hit
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

PASSWORD = "Correct-Horse-42"
ORIGIN = "http://localhost:5173"


class Api:
    """One browser: its own cookie jar, and the CSRF header on every unsafe request."""

    def __init__(self, app: FastAPI) -> None:
        self.http = TestClient(app, raise_server_exceptions=False)
        self.http.get("/api/auth/csrf")

    def csrf(self) -> str:
        return self.http.cookies.get("kf_csrf") or ""

    def replace_cookie(self, name: str, value: str) -> None:
        """Overwrite a cookie the server set (simulates a stolen or planted value)."""
        self.http.cookies.delete(name)
        self.http.cookies.set(name, value, domain="testserver.local")

    def _unsafe(
        self, method: str, url: str, json: Any = None, headers: dict[str, str] | None = None
    ) -> Response:
        merged = {"X-CSRF-Token": self.csrf(), "Origin": ORIGIN, **(headers or {})}
        return self.http.request(method, url, json=json, headers=merged)

    def get(self, url: str) -> Response:
        return self.http.get(url)

    def post(self, url: str, json: Any = None, headers: dict[str, str] | None = None) -> Response:
        return self._unsafe("POST", url, json, headers)

    def put(self, url: str, json: Any = None) -> Response:
        return self._unsafe("PUT", url, json)

    def upload(self, url: str, filename: str, data: bytes, title: str | None = None) -> Response:
        return self.http.post(
            url,
            files={"file": (filename, data)},
            data={"title": title} if title else None,
            headers={"X-CSRF-Token": self.csrf(), "Origin": ORIGIN},
        )

    def patch(self, url: str, json: Any = None) -> Response:
        return self._unsafe("PATCH", url, json)

    def delete(self, url: str) -> Response:
        return self._unsafe("DELETE", url)

    # convenience flows ---------------------------------------------------------
    def register(self, email: str, password: str = PASSWORD, name: str | None = None) -> Response:
        return self.post(
            "/api/auth/register",
            {"email": email, "password": password, "display_name": name or email.split("@")[0].title()},
        )

    def login(self, email: str, password: str = PASSWORD) -> Response:
        return self.post("/api/auth/login", {"email": email, "password": password})


def emails_to(engine: Engine, to: str) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = (
            conn.execute(
                text(
                    "SELECT payload FROM jobs WHERE kind = 'email.send' AND payload->>'to' = :to "
                    "ORDER BY created_at"
                ),
                {"to": to},
            )
            .scalars()
            .all()
        )
    return [dict(r) for r in rows]


def token_from_latest_email(engine: Engine, to: str, path: str) -> str:
    for email in reversed(emails_to(engine, to)):
        match = re.search(rf"{re.escape(path)}\?token=([A-Za-z0-9_\-]+)", email["text"])
        if match:
            return match.group(1)
    raise AssertionError(f"no email with a {path} link sent to {to}")


@dataclass
class User:
    api: Api
    email: str
    id: str


def signup(
    app: FastAPI, engine: Engine, email: str, *, verified: bool = True, name: str | None = None
) -> User:
    """Register, optionally verify via the emailed link, and sign in. Returns a signed-in browser."""
    api = Api(app)
    assert api.register(email, name=name).status_code == 202
    if verified:
        token = token_from_latest_email(engine, email, "/verify-email")
        assert api.post("/api/auth/verify-email", {"token": token}).status_code == 200
    res = api.login(email)
    assert res.status_code == 200, res.text
    return User(api=api, email=email, id=res.json()["user"]["id"])


def create_workspace(user: User, name: str = "Acme Research") -> str:
    res = user.api.post("/api/workspaces", {"name": name})
    assert res.status_code == 201, res.text
    return str(res.json()["id"])


def add_member(owner: User, workspace_id: str, member: User, role: str = "member") -> None:
    """Invite + accept, the only way into a workspace."""
    inv = owner.api.post(f"/api/workspaces/{workspace_id}/invitations", {"email": member.email, "role": role})
    assert inv.status_code == 201, inv.text
    res = member.api.post(f"/api/invitations/{inv.json()['id']}/accept")
    assert res.status_code == 200, res.text


# ------------------------------------------------------------------ documents and chat
def create_collection(user: User, workspace_id: str, name: str = "Handbook") -> str:
    res = user.api.post(f"/api/workspaces/{workspace_id}/collections", {"name": name})
    assert res.status_code == 201, res.text
    return str(res.json()["id"])


def grant(owner: User, workspace_id: str, collection_id: str, member: User, role: str = "viewer") -> None:
    url = f"/api/workspaces/{workspace_id}/collections/{collection_id}/members/{member.id}"
    assert owner.api.put(url, {"role": role}).status_code == 204


def run_jobs(app: FastAPI) -> list[tuple[str, str]]:
    """Run the document jobs that are due, like the worker does. Returns (kind, outcome) pairs."""
    state = app.state
    documents = DocumentJobs(state.settings, state.session_factory, state.storage, state.ai)
    handlers = {DOCUMENT_INGEST: documents.handle_ingest, STORAGE_DELETE: documents.handle_delete}
    outcomes = []
    with Session(state.engine) as db:
        for job in queue.claim(db, "test", limit=100):
            handler = handlers.get(job.kind)
            if handler is None:
                queue.complete(db, job.id)
                continue
            try:
                handler(job)
            except queue.PermanentJobError as exc:
                outcomes.append((job.kind, queue.fail(db, job, str(exc), permanent=True).value))
            except queue.RetryLater as exc:
                outcomes.append(
                    (job.kind, queue.fail(db, job, str(exc), delay_seconds=exc.delay_seconds).value)
                )
            else:
                queue.complete(db, job.id)
                outcomes.append((job.kind, "succeeded"))
    return outcomes


def add_document(
    app: FastAPI, user: User, workspace_id: str, collection_id: str, filename: str, data: str | bytes
) -> str:
    """Upload a file and process it. Returns the document id."""
    raw = data.encode() if isinstance(data, str) else data
    res = user.api.upload(
        f"/api/workspaces/{workspace_id}/collections/{collection_id}/documents", filename, raw
    )
    assert res.status_code == 202, res.text
    run_jobs(app)
    return str(res.json()["id"])


def ask(user: User, workspace_id: str, question: str, conversation_id: str | None = None) -> Response:
    base = f"/api/workspaces/{workspace_id}/conversations"
    if conversation_id is None:
        conversation_id = user.api.post(base, {}).json()["id"]
    return user.api.post(f"{base}/{conversation_id}/messages", {"question": question})


def make_hit(
    content: str,
    *,
    title: str = "Doc",
    page: int | None = None,
    document_id: uuid.UUID | None = None,
    index: int = 0,
    start: int = 0,
) -> Hit:
    return Hit(
        chunk_id=uuid.uuid4(),
        chunk_index=index,
        document_id=document_id or uuid.uuid4(),
        document_title=title,
        collection_id=uuid.uuid4(),
        page_number=page,
        section=None,
        content=content,
        char_start=start,
        char_end=start + len(content),
        similarity=0.8,
    )
