"""Phase 4: full-text search on chunks; message order, answer outcome, model, tokens and timings.

Revision ID: 0004
Revises: 0003
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEARCH_VECTOR = (
    "to_tsvector('english'::regconfig, "
    "((COALESCE(section, ''::character varying))::text || ' '::text) || content)"
)


def upgrade() -> None:
    op.add_column(
        "document_chunks",
        sa.Column(
            "search_vector", postgresql.TSVECTOR(), sa.Computed(SEARCH_VECTOR, persisted=True), nullable=False
        ),
    )
    op.create_index(
        "ix_document_chunks_search_vector", "document_chunks", ["search_vector"], postgresql_using="gin"
    )

    op.add_column("messages", sa.Column("position", sa.Integer(), nullable=True))
    op.execute(
        "UPDATE messages m SET position = n.rn - 1 FROM ("
        "SELECT id, row_number() OVER (PARTITION BY conversation_id ORDER BY created_at, id) AS rn FROM messages"
        ") n WHERE n.id = m.id"
    )
    op.alter_column("messages", "position", nullable=False)
    op.create_unique_constraint(
        op.f("uq_messages_conversation_id_position"), "messages", ["conversation_id", "position"]
    )
    op.drop_index("ix_messages_conversation_id_created_at", table_name="messages")
    op.add_column(
        "messages",
        sa.Column(
            "outcome",
            sa.Enum(
                "answered",
                "insufficient",
                name="answer_outcome",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=True,
        ),
    )
    op.add_column("messages", sa.Column("model", sa.String(length=100), nullable=True))
    for column in ("input_tokens", "output_tokens", "retrieval_ms", "generation_ms"):
        op.add_column("messages", sa.Column(column, sa.Integer(), nullable=True))


def downgrade() -> None:
    for column in ("generation_ms", "retrieval_ms", "output_tokens", "input_tokens", "model", "outcome"):
        op.drop_column("messages", column)
    op.create_index("ix_messages_conversation_id_created_at", "messages", ["conversation_id", "created_at"])
    op.drop_constraint(op.f("uq_messages_conversation_id_position"), "messages", type_="unique")
    op.drop_column("messages", "position")
    op.drop_index("ix_document_chunks_search_vector", table_name="document_chunks")
    op.drop_column("document_chunks", "search_vector")
