"""Database-level guarantees of the initial schema: relationships, tenant integrity, pgvector."""

from __future__ import annotations

import hashlib
import uuid

import pytest
from knowflow_api.models import (
    AuditEvent,
    CollectionMembership,
    CollectionRole,
    Conversation,
    Document,
    DocumentChunk,
    DocumentCollection,
    DocumentStatus,
    Feedback,
    FeedbackRating,
    Job,
    JobStatus,
    Message,
    MessageRole,
    User,
    UserSession,
    Workspace,
    WorkspaceMembership,
    WorkspaceRole,
)
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


def _vector(*leading: float) -> list[float]:
    return list(leading) + [0.0] * (768 - len(leading))


def _user(db: Session, email: str) -> User:
    user = User(email=email, display_name=email.split("@")[0], password_hash="x")
    db.add(user)
    db.flush()
    return user


def _workspace(db: Session, slug: str, owner: User) -> Workspace:
    ws = Workspace(name=slug.title(), slug=slug, created_by_id=owner.id)
    db.add(ws)
    db.flush()
    db.add(WorkspaceMembership(workspace_id=ws.id, user_id=owner.id, role=WorkspaceRole.OWNER))
    db.flush()
    return ws


def _collection(db: Session, ws: Workspace, name: str = "Handbook") -> DocumentCollection:
    col = DocumentCollection(workspace_id=ws.id, name=name)
    db.add(col)
    db.flush()
    return col


def _document(db: Session, ws: Workspace, col: DocumentCollection, title: str = "Policy") -> Document:
    doc = Document(
        workspace_id=ws.id,
        collection_id=col.id,
        title=title,
        original_filename=f"{title}.pdf",
        content_type="application/pdf",
        size_bytes=1024,
        sha256=hashlib.sha256(title.encode()).hexdigest(),
    )
    db.add(doc)
    db.flush()
    return doc


def test_full_object_graph_round_trips(db: Session) -> None:
    owner = _user(db, "owner@acme.test")
    ws = _workspace(db, "acme", owner)
    col = _collection(db, ws)
    db.add(
        CollectionMembership(
            workspace_id=ws.id, collection_id=col.id, user_id=owner.id, role=CollectionRole.EDITOR
        )
    )
    doc = _document(db, ws, col)
    db.add(
        DocumentChunk(
            workspace_id=ws.id,
            document_id=doc.id,
            chunk_index=0,
            content="Leave policy",
            token_count=2,
            page_number=1,
            embedding=_vector(1.0),
            embedding_model="m",
            embedding_dimensions=768,
        )
    )
    conv = Conversation(workspace_id=ws.id, user_id=owner.id, title="Leave question")
    db.add(conv)
    db.flush()
    answer = Message(
        workspace_id=ws.id,
        conversation_id=conv.id,
        role=MessageRole.ASSISTANT,
        position=0,
        content="20 days",
        citations=[{"document_id": str(doc.id), "chunk_index": 0}],
    )
    db.add(answer)
    db.flush()
    db.add(
        Feedback(workspace_id=ws.id, message_id=answer.id, user_id=owner.id, rating=FeedbackRating.POSITIVE)
    )
    db.add(UserSession(user_id=owner.id, token_hash="a" * 64, expires_at=text("now() + interval '7 days'")))
    db.add(Job(kind="document.ingest", payload={"document_id": str(doc.id)}, workspace_id=ws.id))
    db.add(
        AuditEvent(
            workspace_id=ws.id,
            actor_user_id=owner.id,
            action="document.uploaded",
            target_type="document",
            target_id=str(doc.id),
            details={"size": 1024},
        )
    )
    db.commit()

    db.expire_all()
    loaded = db.get(Document, doc.id)
    assert loaded is not None
    assert loaded.status is DocumentStatus.UPLOADED
    assert [c.content for c in loaded.chunks] == ["Leave policy"]
    assert db.scalars(select(Message)).one().citations[0]["chunk_index"] == 0
    job = db.scalars(select(Job)).one()
    assert (job.status, job.attempts, job.max_attempts) == (JobStatus.QUEUED, 0, 5)
    assert db.scalars(select(User)).one().is_active is True


def test_vector_similarity_search_orders_by_cosine_distance(db: Session) -> None:
    owner = _user(db, "owner@acme.test")
    ws = _workspace(db, "acme", owner)
    doc = _document(db, ws, _collection(db, ws))
    vectors = {"north": _vector(1.0, 0.0), "east": _vector(0.0, 1.0), "north-east": _vector(0.7, 0.7)}
    for i, (label, vec) in enumerate(vectors.items()):
        db.add(
            DocumentChunk(
                workspace_id=ws.id,
                document_id=doc.id,
                chunk_index=i,
                content=label,
                token_count=1,
                embedding=vec,
                embedding_model="m",
                embedding_dimensions=768,
            )
        )
    db.flush()

    query = _vector(0.9, 0.1)
    ranked = db.scalars(
        select(DocumentChunk.content).order_by(DocumentChunk.embedding.cosine_distance(query)).limit(3)
    ).all()
    assert ranked == ["north", "north-east", "east"]


def test_embedding_dimension_is_enforced(db: Session) -> None:
    owner = _user(db, "owner@acme.test")
    ws = _workspace(db, "acme", owner)
    doc = _document(db, ws, _collection(db, ws))
    db.add(
        DocumentChunk(
            workspace_id=ws.id,
            document_id=doc.id,
            chunk_index=0,
            content="x",
            token_count=1,
            embedding=[1.0, 2.0, 3.0],
            embedding_model="m",
            embedding_dimensions=768,
        )
    )
    with pytest.raises(Exception, match="embedding_described"):
        db.flush()


def test_chunk_cannot_point_at_a_document_in_another_workspace(db: Session) -> None:
    owner = _user(db, "owner@acme.test")
    acme = _workspace(db, "acme", owner)
    globex = _workspace(db, "globex", owner)
    acme_doc = _document(db, acme, _collection(db, acme))
    db.add(
        DocumentChunk(
            workspace_id=globex.id, document_id=acme_doc.id, chunk_index=0, content="leak", token_count=1
        )
    )
    with pytest.raises(IntegrityError, match="fk_document_chunks_workspace_id_document_id_documents"):
        db.flush()


def test_document_cannot_be_filed_in_another_workspaces_collection(db: Session) -> None:
    owner = _user(db, "owner@acme.test")
    acme = _workspace(db, "acme", owner)
    globex = _workspace(db, "globex", owner)
    globex_col = _collection(db, globex)
    with pytest.raises(IntegrityError, match="fk_documents_workspace_id_collection_id"):
        _document(db, acme, globex_col)


def test_message_cannot_join_a_conversation_in_another_workspace(db: Session) -> None:
    owner = _user(db, "owner@acme.test")
    acme = _workspace(db, "acme", owner)
    globex = _workspace(db, "globex", owner)
    conv = Conversation(workspace_id=acme.id, user_id=owner.id, title="t")
    db.add(conv)
    db.flush()
    db.add(
        Message(
            workspace_id=globex.id, conversation_id=conv.id, role=MessageRole.USER, position=0, content="hi"
        )
    )
    with pytest.raises(IntegrityError, match="fk_messages_workspace_id_conversation_id"):
        db.flush()


def test_collection_access_requires_workspace_membership(db: Session) -> None:
    owner = _user(db, "owner@acme.test")
    outsider = _user(db, "outsider@other.test")
    ws = _workspace(db, "acme", owner)
    col = _collection(db, ws)
    db.add(
        CollectionMembership(
            workspace_id=ws.id, collection_id=col.id, user_id=outsider.id, role=CollectionRole.VIEWER
        )
    )
    with pytest.raises(IntegrityError, match="fk_collection_memberships_workspace_id_user_id"):
        db.flush()


def test_leaving_a_workspace_removes_collection_access(db: Session) -> None:
    owner = _user(db, "owner@acme.test")
    member = _user(db, "member@acme.test")
    ws = _workspace(db, "acme", owner)
    membership = WorkspaceMembership(workspace_id=ws.id, user_id=member.id, role=WorkspaceRole.MEMBER)
    db.add(membership)
    col = _collection(db, ws)
    db.flush()
    db.add(
        CollectionMembership(
            workspace_id=ws.id, collection_id=col.id, user_id=member.id, role=CollectionRole.VIEWER
        )
    )
    db.commit()

    db.delete(membership)
    db.commit()
    assert (
        db.scalars(select(CollectionMembership).where(CollectionMembership.user_id == member.id)).all() == []
    )


def test_deleting_a_workspace_cascades_but_keeps_the_audit_trail(db: Session) -> None:
    owner = _user(db, "owner@acme.test")
    ws = _workspace(db, "acme", owner)
    doc = _document(db, ws, _collection(db, ws))
    db.add(DocumentChunk(workspace_id=ws.id, document_id=doc.id, chunk_index=0, content="c", token_count=1))
    db.add(AuditEvent(workspace_id=ws.id, actor_user_id=owner.id, action="workspace.created"))
    db.commit()

    db.execute(text("DELETE FROM workspaces WHERE id = :id"), {"id": ws.id})
    db.commit()
    assert db.scalar(text("SELECT count(*) FROM documents")) == 0
    assert db.scalar(text("SELECT count(*) FROM document_chunks")) == 0
    event = db.scalars(select(AuditEvent)).one()
    assert event.workspace_id is None and event.action == "workspace.created"


def test_one_feedback_per_user_per_message(db: Session) -> None:
    owner = _user(db, "owner@acme.test")
    ws = _workspace(db, "acme", owner)
    conv = Conversation(workspace_id=ws.id, user_id=owner.id, title="t")
    db.add(conv)
    db.flush()
    msg = Message(
        workspace_id=ws.id, conversation_id=conv.id, role=MessageRole.ASSISTANT, position=0, content="a"
    )
    db.add(msg)
    db.flush()
    db.add(Feedback(workspace_id=ws.id, message_id=msg.id, user_id=owner.id, rating=FeedbackRating.POSITIVE))
    db.flush()
    db.add(Feedback(workspace_id=ws.id, message_id=msg.id, user_id=owner.id, rating=FeedbackRating.NEGATIVE))
    with pytest.raises(IntegrityError, match="uq_feedback_message_id_user_id"):
        db.flush()


@pytest.mark.parametrize(
    ("sql", "constraint"),
    [
        (
            "INSERT INTO users (email, display_name, password_hash) VALUES ('Upper@Acme.test', 'u', 'x')",
            "ck_users_email_lowercase",
        ),
        ("INSERT INTO workspaces (name, slug) VALUES ('Bad', 'Bad Slug!')", "ck_workspaces_slug_format"),
        ("INSERT INTO jobs (kind, status) VALUES ('x', 'exploded')", "ck_jobs_job_status"),
        ("INSERT INTO jobs (kind, attempts) VALUES ('x', -1)", "ck_jobs_attempts_non_negative"),
    ],
)
def test_check_constraints(db: Session, sql: str, constraint: str) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        db.execute(text(sql))


def test_emails_are_unique(db: Session) -> None:
    _user(db, "same@acme.test")
    with pytest.raises(IntegrityError, match="uq_users_email"):
        _user(db, "same@acme.test")


def test_ids_are_generated_by_the_database_too(db: Session) -> None:
    new_id = db.execute(
        text(
            "INSERT INTO users (email, display_name, password_hash) "
            "VALUES ('db@acme.test', 'd', 'x') RETURNING id"
        )
    ).scalar_one()
    assert isinstance(new_id, uuid.UUID)


def test_database_errors_do_not_include_parameter_values(engine: object) -> None:
    from knowflow_api.db.session import create_db_engine
    from sqlalchemy.orm import Session as OrmSession

    from tests.conftest import make_settings

    app_engine = create_db_engine(make_settings())
    try:
        with OrmSession(app_engine) as session:
            session.add(User(email="dup@acme.test", display_name="a", password_hash="hash-one"))
            session.commit()
            session.add(User(email="dup@acme.test", display_name="b", password_hash="private-hash-value"))
            with pytest.raises(IntegrityError) as exc:
                session.commit()
            assert "private-hash-value" not in str(exc.value)
            session.rollback()
            session.execute(text("DELETE FROM users WHERE email = 'dup@acme.test'"))
            session.commit()
    finally:
        app_engine.dispose()
