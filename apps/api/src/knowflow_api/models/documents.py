"""Collections, documents and their embedded chunks.

Tenant integrity: child rows carry ``workspace_id`` and reference their parent through a
composite foreign key ``(workspace_id, parent_id)``. The database therefore rejects any row
that would link records from two different workspaces, even if application code had a bug.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    cast,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from knowflow_api.db.base import SUPPORTED_EMBEDDING_DIMENSIONS, Base, CreatedAt, TimestampMixin, UuidPk
from knowflow_api.models._types import enum_column
from knowflow_api.models.enums import CollectionRole, DocumentStatus


class DocumentCollection(TimestampMixin, Base):
    """A named group of documents; the unit of access control for documents."""

    __tablename__ = "document_collections"
    __table_args__ = (
        UniqueConstraint("workspace_id", "name"),
        UniqueConstraint("workspace_id", "id"),
    )

    id: Mapped[UuidPk]
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    documents: Mapped[list[Document]] = relationship(back_populates="collection", passive_deletes=True)


class CollectionMembership(Base):
    """Grants a workspace member access to a collection."""

    __tablename__ = "collection_memberships"
    __table_args__ = (
        UniqueConstraint("collection_id", "user_id"),
        ForeignKeyConstraint(
            ["workspace_id", "collection_id"],
            ["document_collections.workspace_id", "document_collections.id"],
            ondelete="CASCADE",
        ),
        # The user must be a member of the same workspace; removing the workspace membership
        # removes their collection access too.
        ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["workspace_memberships.workspace_id", "workspace_memberships.user_id"],
            ondelete="CASCADE",
        ),
        Index("ix_collection_memberships_workspace_id_user_id", "workspace_id", "user_id"),
    )

    id: Mapped[UuidPk]
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    collection_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]
    role: Mapped[CollectionRole] = mapped_column(enum_column(CollectionRole, "collection_role"))
    created_at: Mapped[CreatedAt]


class Document(TimestampMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        ForeignKeyConstraint(
            ["workspace_id", "collection_id"],
            ["document_collections.workspace_id", "document_collections.id"],
            ondelete="CASCADE",
        ),
        # The same file cannot be added twice to one collection.
        UniqueConstraint("collection_id", "sha256"),
        CheckConstraint("size_bytes >= 0", name="size_non_negative"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_hex"),
        Index("ix_documents_collection_id_created_at", "collection_id", "created_at"),
        Index("ix_documents_workspace_id_status", "workspace_id", "status"),
    )

    id: Mapped[UuidPk]
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    collection_id: Mapped[uuid.UUID]
    title: Mapped[str] = mapped_column(String(255))
    original_filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(127))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[DocumentStatus] = mapped_column(
        enum_column(DocumentStatus, "document_status"),
        default=DocumentStatus.UPLOADED,
        server_default=DocumentStatus.UPLOADED.value,
    )
    # A user-facing reason only; internal error text stays in the logs.
    error_message: Mapped[str | None] = mapped_column(Text)
    page_count: Mapped[int | None] = mapped_column(Integer)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    # Increases each time processing is requested. A job only acts on the version it was queued
    # for, so duplicate or outdated jobs do nothing.
    processing_version: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    # Which model (and size) produced the current vectors; NULL until indexed.
    embedding_model: Mapped[str | None] = mapped_column(String(100))
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    uploaded_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    collection: Mapped[DocumentCollection] = relationship(back_populates="documents")
    chunks: Mapped[list[DocumentChunk]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="DocumentChunk.chunk_index",
    )


class DocumentChunk(Base):
    """A retrievable piece of a document with its embedding vector."""

    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index"),
        ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("chunk_index >= 0", name="chunk_index_non_negative"),
        CheckConstraint("token_count >= 0", name="token_count_non_negative"),
        CheckConstraint(
            "(embedding IS NULL AND embedding_model IS NULL) OR "
            "(embedding IS NOT NULL AND embedding_model IS NOT NULL "
            "AND vector_dims(embedding) = embedding_dimensions)",
            name="embedding_described",
        ),
        Index("ix_document_chunks_search_vector", "search_vector", postgresql_using="gin"),
        Index("ix_document_chunks_workspace_id", "workspace_id"),
    )

    id: Mapped[UuidPk]
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    document_id: Mapped[uuid.UUID]
    chunk_index: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    token_count: Mapped[int] = mapped_column(Integer)
    # PDF only. DOCX, TXT and Markdown have no fixed pages, so this stays NULL (never guessed).
    page_number: Mapped[int | None] = mapped_column(Integer)
    # Nearest heading, where the format has headings (DOCX, Markdown).
    section: Mapped[str | None] = mapped_column(String(300))
    # Position in the normalised text of the page/section; used to trim overlapping context.
    char_start: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    char_end: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    # The column has no fixed size because the dimension is configurable. Every vector records
    # the model and size that produced it, and searches only compare identical pairs.
    embedding: Mapped[list[float] | None] = mapped_column(Vector())
    embedding_model: Mapped[str | None] = mapped_column(String(100))
    embedding_dimensions: Mapped[int | None] = mapped_column(Integer)
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('english'::regconfig, "
            "((COALESCE(section, ''::character varying))::text || ' '::text) || content)",
            persisted=True,
        ),
    )
    created_at: Mapped[CreatedAt]

    document: Mapped[Document] = relationship(back_populates="chunks")


# One partial HNSW index per supported dimension (approximate nearest neighbour, cosine).
for _dimensions in SUPPORTED_EMBEDDING_DIMENSIONS:
    Index(
        f"ix_document_chunks_embedding_hnsw_{_dimensions}",
        cast(DocumentChunk.embedding, Vector(_dimensions)).label("vec"),
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"vec": "vector_cosine_ops"},
        postgresql_where=DocumentChunk.embedding_dimensions == text(str(_dimensions)),
    )


class StoredFile(Base):
    """File contents for ``STORAGE_BACKEND=database`` (API and worker on hosts without a shared disk)."""

    __tablename__ = "stored_files"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
