"""Phase 3: ingestion states and versions, chunk metadata, multi-model vectors, stored files, job request IDs.

Revision ID: 0003
Revises: 0002
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_STATUSES = "'uploaded', 'queued', 'processing', 'indexed', 'failed'"
OLD_STATUSES = "'pending', 'processing', 'ready', 'failed'"


def _hnsw(dimensions: int) -> str:
    return (
        f"CREATE INDEX ix_document_chunks_embedding_hnsw_{dimensions} ON document_chunks "
        f"USING hnsw ((embedding::vector({dimensions})) vector_cosine_ops) "
        f"WITH (m = 16, ef_construction = 64) WHERE embedding_dimensions = {dimensions}"
    )


def upgrade() -> None:
    op.add_column("jobs", sa.Column("request_id", sa.String(length=128), nullable=True))

    op.drop_constraint(op.f("ck_documents_document_status"), "documents", type_="check")
    op.execute(
        "UPDATE documents SET status = CASE status WHEN 'pending' THEN 'uploaded' "
        "WHEN 'ready' THEN 'indexed' ELSE status END"
    )
    op.alter_column("documents", "status", server_default="uploaded")
    op.create_check_constraint(
        op.f("ck_documents_document_status"), "documents", f"status IN ({NEW_STATUSES})"
    )
    op.add_column(
        "documents", sa.Column("chunk_count", sa.Integer(), server_default=sa.text("0"), nullable=False)
    )
    op.add_column(
        "documents",
        sa.Column("processing_version", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column("documents", sa.Column("embedding_model", sa.String(length=100), nullable=True))
    op.add_column("documents", sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_unique_constraint(
        op.f("uq_documents_collection_id_sha256"), "documents", ["collection_id", "sha256"]
    )

    op.drop_index("ix_document_chunks_embedding_hnsw", table_name="document_chunks")
    # No code before this phase wrote vectors; any present have no known model and cannot be compared.
    op.execute("UPDATE document_chunks SET embedding = NULL")
    op.alter_column(
        "document_chunks", "embedding", type_=Vector(), existing_type=Vector(768), existing_nullable=True
    )
    op.add_column("document_chunks", sa.Column("section", sa.String(length=300), nullable=True))
    op.add_column(
        "document_chunks", sa.Column("char_start", sa.Integer(), server_default=sa.text("0"), nullable=False)
    )
    op.add_column(
        "document_chunks", sa.Column("char_end", sa.Integer(), server_default=sa.text("0"), nullable=False)
    )
    op.add_column("document_chunks", sa.Column("embedding_model", sa.String(length=100), nullable=True))
    op.add_column("document_chunks", sa.Column("embedding_dimensions", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_document_chunks_embedding_described"),
        "document_chunks",
        "(embedding IS NULL AND embedding_model IS NULL) OR "
        "(embedding IS NOT NULL AND embedding_model IS NOT NULL AND vector_dims(embedding) = embedding_dimensions)",
    )
    for dimensions in (768, 1536):
        op.execute(_hnsw(dimensions))

    op.create_table(
        "stored_files",
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_stored_files")),
    )


def downgrade() -> None:
    op.drop_table("stored_files")
    for dimensions in (1536, 768):
        op.drop_index(f"ix_document_chunks_embedding_hnsw_{dimensions}", table_name="document_chunks")
    op.drop_constraint(op.f("ck_document_chunks_embedding_described"), "document_chunks", type_="check")
    for column in ("embedding_dimensions", "embedding_model", "char_end", "char_start", "section"):
        op.drop_column("document_chunks", column)
    # The old column holds 768-dimensional vectors only.
    op.execute("UPDATE document_chunks SET embedding = NULL WHERE vector_dims(embedding) <> 768")
    op.alter_column(
        "document_chunks", "embedding", type_=Vector(768), existing_type=Vector(), existing_nullable=True
    )
    op.create_index(
        "ix_document_chunks_embedding_hnsw",
        "document_chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.drop_constraint(op.f("uq_documents_collection_id_sha256"), "documents", type_="unique")
    for column in ("indexed_at", "embedding_model", "processing_version", "chunk_count"):
        op.drop_column("documents", column)
    op.drop_constraint(op.f("ck_documents_document_status"), "documents", type_="check")
    op.execute(
        "UPDATE documents SET status = CASE status WHEN 'uploaded' THEN 'pending' "
        "WHEN 'queued' THEN 'pending' WHEN 'indexed' THEN 'ready' ELSE status END"
    )
    op.alter_column("documents", "status", server_default="pending")
    op.create_check_constraint(
        op.f("ck_documents_document_status"), "documents", f"status IN ({OLD_STATUSES})"
    )
    op.drop_column("jobs", "request_id")
