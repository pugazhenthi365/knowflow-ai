"""Background jobs (PostgreSQL-backed queue) and the audit trail."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from knowflow_api.db.base import Base, CreatedAt, TimestampMixin, UuidPk
from knowflow_api.models._types import enum_column
from knowflow_api.models.enums import JobStatus


class Job(TimestampMixin, Base):
    """A unit of background work claimed by the worker with ``FOR UPDATE SKIP LOCKED``."""

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        CheckConstraint("max_attempts >= 1", name="max_attempts_positive"),
        # The claim query: due, queued jobs in order.
        Index("ix_jobs_status_run_at", "status", "run_at"),
    )

    id: Mapped[UuidPk]
    kind: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    status: Mapped[JobStatus] = mapped_column(
        enum_column(JobStatus, "job_status"), default=JobStatus.QUEUED, server_default=JobStatus.QUEUED.value
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(Integer, default=5, server_default=text("5"))
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_by: Mapped[str | None] = mapped_column(String(128))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    # Correlation ID: the request that queued the job. The worker logs under the same ID.
    request_id: Mapped[str | None] = mapped_column(String(128))


class AiCall(Base):
    """One call to an AI provider: latency, outcome and token counts. Never any content."""

    __tablename__ = "ai_calls"
    __table_args__ = (
        Index("ix_ai_calls_workspace_id_created_at", "workspace_id", "created_at"),
        Index("ix_ai_calls_created_at", "created_at"),
    )

    id: Mapped[UuidPk]
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    operation: Mapped[str] = mapped_column(String(20))  # embed_documents | embed_query | generate
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(100))
    ok: Mapped[bool] = mapped_column(Boolean)
    error_code: Mapped[str | None] = mapped_column(String(50))
    latency_ms: Mapped[int] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    request_id: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[CreatedAt]


class EvaluationRun(Base):
    """History of evaluation runs over the bundled, non-sensitive dataset (aggregates and examples)."""

    __tablename__ = "evaluation_runs"

    id: Mapped[UuidPk]
    dataset_version: Mapped[str] = mapped_column(String(50))
    provider: Mapped[str] = mapped_column(String(20))
    generation_model: Mapped[str] = mapped_column(String(100))
    embedding_model: Mapped[str] = mapped_column(String(100))
    question_count: Mapped[int] = mapped_column(Integer)
    recall_at_k: Mapped[float] = mapped_column(Float)
    mrr: Mapped[float] = mapped_column(Float)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[CreatedAt] = mapped_column(index=True)


class AuditEvent(Base):
    """Append-only record of security-relevant and administrative actions."""

    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_workspace_id_created_at", "workspace_id", "created_at"),
        Index("ix_audit_events_actor_user_id", "actor_user_id"),
    )

    id: Mapped[UuidPk]
    # SET NULL keeps the trail when a workspace or user is deleted.
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workspaces.id", ondelete="SET NULL"))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(100))
    target_type: Mapped[str | None] = mapped_column(String(50))
    target_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    ip_address: Mapped[str | None] = mapped_column(String(45))
    request_id: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[CreatedAt]
