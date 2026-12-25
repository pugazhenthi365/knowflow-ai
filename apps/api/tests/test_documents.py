"""Collections, uploads, the ingestion job and vector search through the public API."""

from __future__ import annotations

import uuid
from collections.abc import Iterator, Sequence
from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from knowflow_api.ai.base import EmbeddingText, ProviderRateLimited, ProviderRejected, ProviderTimeout
from knowflow_api.ai.mock import MockEmbeddings, MockGeneration
from knowflow_api.ai.service import AiService
from knowflow_api.core.config import Settings
from knowflow_api.evaluation.dataset import load_documents
from knowflow_api.jobs import queue
from knowflow_api.jobs.documents import DOCUMENT_INGEST, DocumentJobs, reconcile_documents
from knowflow_api.main import create_app
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from tests.conftest import make_settings
from tests.support import (
    User,
    add_document,
    add_member,
    create_collection,
    create_workspace,
    grant,
    run_jobs,
    signup,
)

SAMPLES = {d.filename: d.data for d in load_documents()}
HANDBOOK = "# Leave\n\nEmployees receive 27 days of annual leave.\n\n# Travel\n\nTrains are preferred."


@pytest.fixture(autouse=True)
def _clean(client: TestClient) -> Iterator[None]:
    yield


@pytest.fixture
def owner(app: FastAPI, engine: Engine) -> User:
    return signup(app, engine, "owner@example.com")


@pytest.fixture
def ws(owner: User) -> str:
    return create_workspace(owner)


@pytest.fixture
def col(owner: User, ws: str) -> str:
    return create_collection(owner, ws)


def _doc(user: User, ws: str, document_id: str) -> dict[str, object]:
    res = user.api.get(f"/api/workspaces/{ws}/documents/{document_id}")
    assert res.status_code == 200, res.text
    return dict(res.json())


def _scalar(engine: Engine, sql: str) -> object:
    with engine.connect() as conn:
        return conn.execute(text(sql)).scalar_one()


# ------------------------------------------------------------------ collections
def test_collection_lifecycle(owner: User, ws: str) -> None:
    base = f"/api/workspaces/{ws}/collections"
    created = owner.api.post(base, {"name": " Policies ", "description": "Rules"}).json()
    assert (created["name"], created["access"], created["document_count"]) == ("Policies", "manager", 0)
    assert owner.api.post(base, {"name": "Policies"}).json()["error"]["code"] == "COLLECTION_NAME_TAKEN"
    renamed = owner.api.patch(f"{base}/{created['id']}", {"name": "Rules", "description": None}).json()
    assert (renamed["name"], renamed["description"]) == ("Rules", None)
    assert owner.api.delete(f"{base}/{created['id']}").status_code == 204
    assert owner.api.get(f"{base}/{created['id']}").json()["error"]["code"] == "COLLECTION_NOT_FOUND"


def test_members_only_see_collections_they_were_given(
    app: FastAPI, engine: Engine, owner: User, ws: str
) -> None:
    member = signup(app, engine, "member@example.com")
    add_member(owner, ws, member)
    open_to_member, closed = create_collection(owner, ws, "Open"), create_collection(owner, ws, "Closed")
    grant(owner, ws, open_to_member, member)
    listed = member.api.get(f"/api/workspaces/{ws}/collections").json()
    assert [(c["name"], c["access"]) for c in listed] == [("Open", "viewer")]
    assert member.api.get(f"/api/workspaces/{ws}/collections/{closed}").status_code == 404
    # Members cannot manage collections or hand out access, not even to themselves.
    base = f"/api/workspaces/{ws}/collections"
    assert member.api.post(base, {"name": "Mine"}).status_code == 403
    assert member.api.patch(f"{base}/{open_to_member}", {"name": "X"}).status_code == 403
    assert member.api.delete(f"{base}/{open_to_member}").status_code == 403
    assert (
        member.api.put(f"{base}/{open_to_member}/members/{member.id}", {"role": "editor"}).status_code == 403
    )
    assert member.api.put(f"{base}/{closed}/members/{member.id}", {"role": "viewer"}).status_code == 404


def test_access_can_only_be_given_to_workspace_members(
    app: FastAPI, engine: Engine, owner: User, ws: str, col: str
) -> None:
    outsider = signup(app, engine, "outsider@example.com")
    url = f"/api/workspaces/{ws}/collections/{col}/members/{outsider.id}"
    assert owner.api.put(url, {"role": "viewer"}).json()["error"]["code"] == "MEMBER_NOT_FOUND"


def test_viewers_read_and_editors_change(
    app: FastAPI, engine: Engine, owner: User, ws: str, col: str
) -> None:
    member = signup(app, engine, "member@example.com")
    add_member(owner, ws, member)
    grant(owner, ws, col, member, "viewer")
    doc = add_document(app, owner, ws, col, "handbook.md", HANDBOOK)
    base = f"/api/workspaces/{ws}"
    upload = f"{base}/collections/{col}/documents"
    assert _doc(member, ws, doc)["title"] == "handbook"
    assert member.api.upload(upload, "a.txt", b"hello").status_code == 403
    assert member.api.patch(f"{base}/documents/{doc}", {"title": "x"}).status_code == 403
    assert member.api.post(f"{base}/documents/{doc}/reprocess").status_code == 403
    assert member.api.delete(f"{base}/documents/{doc}").status_code == 403
    grant(owner, ws, col, member, "editor")
    assert member.api.upload(upload, "a.txt", b"hello").status_code == 202
    assert member.api.patch(f"{base}/documents/{doc}", {"title": "x"}).json()["title"] == "x"
    # Moving needs edit rights on the target too.
    hidden = create_collection(owner, ws, "Hidden")
    assert member.api.patch(f"{base}/documents/{doc}", {"collection_id": hidden}).status_code == 404
    assert member.api.delete(f"{base}/documents/{doc}").status_code == 204


# ------------------------------------------------------------------ upload and ingestion
@pytest.mark.parametrize(
    ("filename", "pages", "expected"),
    [
        ("pickpal-user-guide.pdf", 3, "12 kilograms"),
        ("information-security-policy.docx", None, "Vault system"),
        ("support-faq.txt", None, "24 months"),
        ("employee-handbook.md", None, "27 days"),
    ],
)
def test_every_supported_format_is_indexed(
    app: FastAPI, owner: User, ws: str, col: str, filename: str, pages: int | None, expected: str
) -> None:
    res = owner.api.upload(f"/api/workspaces/{ws}/collections/{col}/documents", filename, SAMPLES[filename])
    assert res.status_code == 202 and res.json()["status"] == "queued"
    assert run_jobs(app) == [("document.ingest", "succeeded")]
    doc = _doc(owner, ws, res.json()["id"])
    assert (doc["status"], doc["page_count"], doc["error_message"]) == ("indexed", pages, None)
    url = f"/api/workspaces/{ws}/documents/{doc['id']}"
    passages = owner.api.get(f"{url}/passages").json()
    assert passages["total"] == doc["chunk_count"] == len(passages["items"])
    match = next(p for p in passages["items"] if expected in p["text"])
    assert match["page_number"] == (1 if pages else None)
    assert owner.api.get(f"{url}/passages/{match['id']}").json() == match


def test_download_returns_the_original_as_an_attachment(app: FastAPI, owner: User, ws: str, col: str) -> None:
    doc = add_document(app, owner, ws, col, "plan ü.md", HANDBOOK)
    res = owner.api.get(f"/api/workspaces/{ws}/documents/{doc}/content")
    assert res.content == HANDBOOK.encode()
    assert res.headers["content-disposition"].startswith("attachment; filename*=UTF-8''plan%20%C3%BC.md")
    assert res.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in res.headers["content-security-policy"]


def test_invalid_uploads_leave_nothing_behind(owner: User, engine: Engine, ws: str, col: str) -> None:
    url = f"/api/workspaces/{ws}/collections/{col}/documents"
    assert owner.api.upload(url, "virus.exe", b"MZ").status_code == 415
    assert owner.api.upload(url, "empty.txt", b"").status_code == 422
    assert _scalar(engine, "SELECT count(*) FROM documents") == 0
    assert _scalar(engine, "SELECT count(*) FROM jobs WHERE kind = 'document.ingest'") == 0


def test_upload_size_limits(engine: Engine) -> None:
    app = create_app(make_settings(max_upload_mb=1), engine=engine)
    user = signup(app, engine, "big@example.com")
    ws = create_workspace(user)
    url = f"/api/workspaces/{ws}/collections/{create_collection(user, ws)}/documents"
    mb = 1024 * 1024
    assert user.api.upload(url, "fits.txt", b"a" * mb).status_code == 202
    for size in (mb + 1, 3 * mb):  # just over: checked by the route; far over: cut off while reading
        res = user.api.upload(url, "big.txt", b"a" * size)
        assert res.status_code == 413 and res.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"
        assert res.headers["x-request-id"]


def test_body_limit_also_counts_bytes_when_no_length_is_declared(owner: User) -> None:
    def endless() -> Iterator[bytes]:
        for _ in range(100):
            yield b" " * 65_536

    headers = {"X-CSRF-Token": owner.api.csrf(), "Content-Type": "application/json"}
    res = owner.api.http.post("/api/workspaces", content=endless(), headers=headers)
    assert res.status_code == 413


def test_the_same_file_twice_is_a_conflict(app: FastAPI, owner: User, ws: str, col: str) -> None:
    first = add_document(app, owner, ws, col, "a.md", HANDBOOK)
    url = f"/api/workspaces/{ws}/collections/{col}/documents"
    assert (
        owner.api.upload(url, "renamed.md", HANDBOOK.encode()).json()["error"]["code"] == "DUPLICATE_DOCUMENT"
    )
    other = create_collection(owner, ws, "Other")
    second = add_document(app, owner, ws, other, "a.md", HANDBOOK)
    moved = owner.api.patch(f"/api/workspaces/{ws}/documents/{second}", {"collection_id": col})
    assert moved.status_code == 409
    assert _doc(owner, ws, first)["status"] == "indexed"


def test_corrupt_files_fail_once_with_a_reason(
    app: FastAPI, owner: User, ws: str, col: str, engine: Engine
) -> None:
    res = owner.api.upload(f"/api/workspaces/{ws}/collections/{col}/documents", "bad.pdf", b"%PDF-1.7 broken")
    assert res.status_code == 202
    assert run_jobs(app) == [("document.ingest", "dead")]
    doc = _doc(owner, ws, res.json()["id"])
    assert doc["status"] == "failed" and "damaged" in str(doc["error_message"])
    assert _scalar(engine, "SELECT count(*) FROM document_chunks") == 0


def test_listing_filters_and_pages(app: FastAPI, owner: User, ws: str, col: str) -> None:
    for i in range(3):
        add_document(app, owner, ws, col, f"report 100% {i}.txt", f"Report number {i}")
    base = f"/api/workspaces/{ws}/documents"
    assert owner.api.get(f"{base}?limit=2").json()["total"] == 3
    assert len(owner.api.get(f"{base}?limit=2&offset=2").json()["items"]) == 1
    assert owner.api.get(f"{base}?q=100%25%201").json()["total"] == 1
    assert owner.api.get(f"{base}?q=_").json()["total"] == 0  # wildcards are plain characters
    assert owner.api.get(f"{base}?status=failed").json()["total"] == 0
    assert owner.api.get(f"{base}?collection_id={col}&status=indexed").json()["total"] == 3


def test_deleting_removes_chunks_and_the_stored_file(
    app: FastAPI, owner: User, engine: Engine, ws: str, col: str
) -> None:
    doc = add_document(app, owner, ws, col, "a.md", HANDBOOK)
    key = f"{ws}/{doc}"
    assert app.state.storage.exists(key)
    assert owner.api.delete(f"/api/workspaces/{ws}/documents/{doc}").status_code == 204
    assert _scalar(engine, "SELECT count(*) FROM document_chunks") == 0
    assert run_jobs(app) == [("storage.delete", "succeeded")]
    assert not app.state.storage.exists(key)


@pytest.mark.parametrize("target", ["collection", "workspace"])
def test_deleting_a_parent_deletes_the_stored_files_too(
    app: FastAPI, owner: User, ws: str, col: str, target: str
) -> None:
    doc = add_document(app, owner, ws, col, "a.md", HANDBOOK)
    url = f"/api/workspaces/{ws}" + (f"/collections/{col}" if target == "collection" else "")
    assert owner.api.delete(url).status_code == 204
    assert run_jobs(app) == [("storage.delete", "succeeded")]
    assert not app.state.storage.exists(f"{ws}/{doc}")


# ------------------------------------------------------------------ retries, duplicates, reprocessing
class FlakyEmbeddings(MockEmbeddings):
    def __init__(self, *failures: Exception) -> None:
        super().__init__(768)
        self.failures = list(failures)

    def embed_documents(self, items: Sequence[EmbeddingText]) -> list[list[float]]:
        if self.failures:
            raise self.failures.pop(0)
        return super().embed_documents(items)


def _flaky_app(settings: Settings, engine: Engine, *failures: Exception) -> FastAPI:
    ai = AiService(engine, FlakyEmbeddings(*failures), MockGeneration())
    return create_app(settings, engine=engine, ai=ai)


def _make_due(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("UPDATE jobs SET run_at = now() WHERE status = 'queued'"))


def test_temporary_provider_failures_are_retried(settings: Settings, engine: Engine) -> None:
    app = _flaky_app(settings, engine, ProviderRateLimited("busy", retry_after=300), ProviderTimeout("slow"))
    user = signup(app, engine, "a@example.com")
    ws = create_workspace(user)
    url = f"/api/workspaces/{ws}/collections/{create_collection(user, ws)}/documents"
    doc = user.api.upload(url, "a.md", HANDBOOK.encode()).json()["id"]
    assert run_jobs(app) == [("document.ingest", "queued")]
    assert _doc(user, ws, doc)["status"] == "queued"
    wait = _scalar(
        engine, "SELECT extract(epoch FROM run_at - now()) FROM jobs WHERE kind = 'document.ingest'"
    )
    assert 290 < float(wait) <= 300  # type: ignore[arg-type]  # the provider's wait is respected
    _make_due(engine)
    assert run_jobs(app) == [("document.ingest", "queued")]
    _make_due(engine)
    assert run_jobs(app) == [("document.ingest", "succeeded")]
    assert _doc(user, ws, doc)["status"] == "indexed"


def test_a_document_fails_after_the_last_attempt_and_can_be_reprocessed(
    settings: Settings, engine: Engine
) -> None:
    app = _flaky_app(settings, engine, *[ProviderTimeout("slow")] * 5)
    user = signup(app, engine, "a@example.com")
    ws = create_workspace(user)
    url = f"/api/workspaces/{ws}/collections/{create_collection(user, ws)}/documents"
    doc = user.api.upload(url, "a.md", HANDBOOK.encode()).json()["id"]
    outcomes = []
    for _ in range(5):
        _make_due(engine)
        outcomes += run_jobs(app)
    assert [o for _, o in outcomes] == ["queued"] * 4 + ["dead"]
    failed = _doc(user, ws, doc)
    assert failed["status"] == "failed" and "AI service" in str(failed["error_message"])
    again = f"/api/workspaces/{ws}/documents/{doc}/reprocess"
    assert user.api.post(again).status_code == 202
    assert user.api.post(again).json()["error"]["code"] == "ALREADY_PROCESSING"
    run_jobs(app)
    assert _doc(user, ws, doc)["status"] == "indexed"


def test_rejected_requests_are_not_retried(settings: Settings, engine: Engine) -> None:
    app = _flaky_app(settings, engine, ProviderRejected("bad key"))
    user = signup(app, engine, "a@example.com")
    ws = create_workspace(user)
    url = f"/api/workspaces/{ws}/collections/{create_collection(user, ws)}/documents"
    user.api.upload(url, "a.md", HANDBOOK.encode())
    assert run_jobs(app) == [("document.ingest", "dead")]


def _ingest(app: FastAPI, document_id: str, version: int) -> None:
    s = app.state
    job = queue.ClaimedJob(
        uuid.uuid4(), DOCUMENT_INGEST, {"document_id": document_id, "version": version}, 1, 5
    )
    DocumentJobs(s.settings, s.session_factory, s.storage, s.ai).handle_ingest(job)


def test_duplicate_and_outdated_jobs_change_nothing(
    app: FastAPI, owner: User, engine: Engine, ws: str, col: str
) -> None:
    doc = add_document(app, owner, ws, col, "a.md", HANDBOOK)
    before = _scalar(engine, "SELECT string_agg(id::text, ',' ORDER BY id) FROM document_chunks")
    _ingest(app, doc, 1)  # the same job again
    owner.api.post(f"/api/workspaces/{ws}/documents/{doc}/reprocess")
    _ingest(app, doc, 1)  # a job for the version before the reprocessing
    assert _scalar(engine, "SELECT string_agg(id::text, ',' ORDER BY id) FROM document_chunks") == before
    _ingest(app, "00000000-0000-0000-0000-000000000000", 1)  # deleted in the meantime
    assert run_jobs(app) == [("document.ingest", "succeeded")]
    assert _scalar(engine, "SELECT count(*) FROM document_chunks") == 2  # replaced, not added


def test_a_document_changed_during_processing_discards_the_old_result(
    settings: Settings, engine: Engine
) -> None:
    """A second request to process arrives while the first job is still embedding."""

    class Interrupting(MockEmbeddings):
        def embed_documents(self, items: Sequence[EmbeddingText]) -> list[list[float]]:
            with engine.begin() as conn:
                conn.execute(text("UPDATE documents SET processing_version = 2, status = 'queued'"))
            return super().embed_documents(items)

    app = create_app(settings, engine=engine, ai=AiService(engine, Interrupting(768), MockGeneration()))
    user = signup(app, engine, "a@example.com")
    ws = create_workspace(user)
    doc = add_document(app, user, ws, create_collection(user, ws), "a.md", HANDBOOK)
    assert _doc(user, ws, doc)["status"] == "queued"
    assert _scalar(engine, "SELECT count(*) FROM document_chunks") == 0


def test_a_failed_reprocessing_removes_the_old_passages(
    app: FastAPI, owner: User, engine: Engine, ws: str, col: str
) -> None:
    doc = add_document(app, owner, ws, col, "a.md", HANDBOOK)
    app.state.storage.delete(f"{ws}/{doc}")
    owner.api.post(f"/api/workspaces/{ws}/documents/{doc}/reprocess")
    run_jobs(app)
    failed = _doc(owner, ws, doc)
    assert (failed["status"], failed["chunk_count"]) == ("failed", 0)
    assert "missing" in str(failed["error_message"])
    assert _scalar(engine, "SELECT count(*) FROM document_chunks") == 0


def test_housekeeping_repairs_interrupted_uploads_and_lost_jobs(
    app: FastAPI, owner: User, engine: Engine, ws: str, col: str
) -> None:
    url = f"/api/workspaces/{ws}/collections/{col}/documents"
    interrupted = owner.api.upload(url, "a.md", b"# A\n\nFirst").json()["id"]
    lost = owner.api.upload(url, "b.md", b"# B\n\nSecond").json()["id"]
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM jobs WHERE kind = 'document.ingest'"))
        conn.execute(text("UPDATE documents SET updated_at = now() - interval '16 minutes'"))
        conn.execute(text("UPDATE documents SET status = 'uploaded' WHERE id = :id"), {"id": interrupted})
    with Session(engine) as db:
        assert reconcile_documents(db) == (1, 1)
        db.commit()
    assert _doc(owner, ws, lost)["status"] == "failed"
    run_jobs(app)
    assert _doc(owner, ws, interrupted)["status"] == "indexed"


def test_a_job_that_keeps_killing_its_worker_is_stopped(engine: Engine, db: Session) -> None:
    queue.enqueue(db, "k", {"x": 1}, max_attempts=2)
    db.commit()
    for expected in ("queued", "dead"):
        queue.claim(db, "w")
        with engine.begin() as conn:
            conn.execute(text("UPDATE jobs SET locked_at = now() - interval '1 hour'"))
        queue.release_stale(db, timedelta(minutes=10))
        assert _scalar(engine, "SELECT status FROM jobs") == expected
    assert _scalar(engine, "SELECT payload::text FROM jobs") == "{}"


# ------------------------------------------------------------------ search
def _search(user: User, ws: str, query: str, **extra: object) -> list[dict[str, object]]:
    res = user.api.post(f"/api/workspaces/{ws}/search", {"query": query, **extra})
    assert res.status_code == 200, res.text
    return list(res.json()["results"])


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
def test_search_returns_the_source_page_passage_and_score(
    app: FastAPI, owner: User, ws: str, col: str, mode: str
) -> None:
    doc = add_document(app, owner, ws, col, "guide.pdf", SAMPLES["pickpal-user-guide.pdf"])
    add_document(app, owner, ws, col, "handbook.md", HANDBOOK)
    results = _search(owner, ws, "How long does a full battery charge take?", mode=mode)
    top = results[0]
    assert (top["document_id"], top["document_title"], top["page_number"]) == (doc, "guide", 2)
    assert top["chunk_id"] and "90 minutes" in str(top["text"])
    assert 0 < float(top["similarity"]) <= 1  # type: ignore[arg-type]
    scores = [float(r["score"]) for r in results]  # type: ignore[arg-type]
    assert scores == sorted(scores, reverse=True)


def test_search_can_be_narrowed(app: FastAPI, owner: User, ws: str, col: str) -> None:
    a = add_document(app, owner, ws, col, "a.md", HANDBOOK)
    other = create_collection(owner, ws, "Other")
    b = add_document(app, owner, ws, other, "b.md", HANDBOOK + "\n\nMore annual leave rules.")
    assert {r["document_id"] for r in _search(owner, ws, "annual leave")} == {a, b}
    assert {r["document_id"] for r in _search(owner, ws, "annual leave", collection_ids=[other])} == {b}
    assert {r["document_id"] for r in _search(owner, ws, "annual leave", document_ids=[a])} == {a}
    assert _search(owner, ws, "annual leave", document_ids=[]) == []


def test_search_never_crosses_collections_or_workspaces(
    app: FastAPI, engine: Engine, owner: User, ws: str, col: str
) -> None:
    secret = add_document(app, owner, ws, col, "secret.md", "# Merger\n\nThe merger codename is Bluebird.")
    member, outsider = signup(app, engine, "m@example.com"), signup(app, engine, "o@example.com")
    add_member(owner, ws, member)
    own_ws = create_workspace(outsider, "Outsider")
    for mode in ("semantic", "hybrid"):
        assert _search(member, ws, "merger codename Bluebird", mode=mode) == []
        # Naming the collection or document explicitly does not help.
        assert _search(member, ws, "merger codename", mode=mode, collection_ids=[col]) == []
        assert _search(outsider, own_ws, "merger codename", mode=mode, document_ids=[secret]) == []
    assert outsider.api.post(f"/api/workspaces/{ws}/search", {"query": "merger"}).status_code == 404
    grant(owner, ws, col, member)
    assert [r["document_id"] for r in _search(member, ws, "merger codename")] == [secret]
    owner.api.delete(f"/api/workspaces/{ws}/collections/{col}/members/{member.id}")
    assert _search(member, ws, "merger codename") == []


def test_a_reader_of_little_still_gets_results_from_a_large_index(
    app: FastAPI, engine: Engine, owner: User, ws: str, col: str
) -> None:
    """The approximate index looks at the nearest vectors first and filters afterwards; when all of
    those are unreadable, the exact fallback must still find what the caller may read."""
    hidden = add_document(app, owner, ws, create_collection(owner, ws, "Hidden"), "h.md", "annual leave")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO document_chunks (workspace_id, document_id, chunk_index, content, token_count, "
                "embedding, embedding_model, embedding_dimensions) SELECT workspace_id, document_id, n, "
                "content, 1, embedding, embedding_model, embedding_dimensions "
                "FROM document_chunks, generate_series(1, 1500) n"
            )
        )
        conn.execute(text("ANALYZE document_chunks"))
    member = signup(app, engine, "m@example.com")
    add_member(owner, ws, member)
    grant(owner, ws, col, member)
    mine = add_document(app, owner, ws, col, "mine.md", "Train travel is preferred over annual flights")
    results = _search(member, ws, "annual leave", mode="semantic")
    assert [r["document_id"] for r in results] == [mine] and hidden != mine


def test_vectors_of_different_models_are_never_compared(
    app: FastAPI, engine: Engine, settings: Settings, owner: User, ws: str, col: str
) -> None:
    doc = add_document(app, owner, ws, col, "a.md", HANDBOOK)

    class OtherModel(MockEmbeddings):
        model = "other-model"

    switched = create_app(settings, engine=engine, ai=AiService(engine, OtherModel(768), MockGeneration()))
    bigger = create_app(make_settings(embedding_dimensions=1536), engine=engine)
    for changed in (switched, bigger):
        user = User(type(owner.api)(changed), owner.email, owner.id)
        user.api.login(owner.email)
        assert _search(user, ws, "annual leave", mode="semantic") == []
        # Full-text search still finds the document, without a made-up similarity.
        assert _search(user, ws, "annual leave")[0]["similarity"] is None
        user.api.post(f"/api/workspaces/{ws}/documents/{doc}/reprocess")
        run_jobs(changed)
        assert _search(user, ws, "annual leave", mode="semantic")[0]["document_id"] == doc


def test_the_vector_indexes_match_the_search_expression(
    app: FastAPI, engine: Engine, owner: User, ws: str, col: str
) -> None:
    add_document(app, owner, ws, col, "a.md", HANDBOOK)
    zero = "[1" + ",0" * 767 + "]"
    with engine.connect() as conn:
        conn.execute(text("SET LOCAL enable_seqscan = off"))
        conn.execute(text("SET LOCAL enable_sort = off"))
        plan = conn.execute(
            text(
                "EXPLAIN SELECT id FROM document_chunks WHERE embedding_dimensions = 768 "
                "ORDER BY embedding::vector(768) <=> CAST(:v AS vector(768)) LIMIT 5"
            ),
            {"v": zero},
        ).scalars()
        assert "ix_document_chunks_embedding_hnsw_768" in "\n".join(plan)
