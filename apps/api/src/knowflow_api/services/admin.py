"""Numbers for the workspace admin dashboard and for Prometheus. Read-only aggregates."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from knowflow_api.models import (
    AiCall,
    Conversation,
    Document,
    DocumentStatus,
    EvaluationRun,
    Feedback,
    FeedbackRating,
    Job,
    Message,
    MessageRole,
    WorkspaceRole,
)
from knowflow_api.schemas.admin import (
    AdminOverviewOut,
    AiOperationStats,
    DayUsage,
    DocumentStats,
    FailedDocument,
    FeedbackStats,
    ProcessingStats,
    UsageStats,
)
from knowflow_api.services.workspaces import WorkspaceContext

WINDOW_DAYS = 30


def _percentile(share: float, column: Any) -> Any:
    return func.percentile_cont(share).within_group(column)


def _number(value: Any) -> float | None:
    return round(float(value), 1) if value is not None else None


class AdminService:
    def __init__(self, db: Session, ctx: WorkspaceContext) -> None:
        ctx.require(WorkspaceRole.ADMIN)
        self.db = db
        self.workspace_id = ctx.workspace.id
        self.now = datetime.now(UTC)
        self.since = self.now - timedelta(days=WINDOW_DAYS)

    def overview(self) -> AdminOverviewOut:
        return AdminOverviewOut(
            window_days=WINDOW_DAYS,
            documents=self._documents(),
            processing=self._processing(),
            usage=self._usage(),
            ai=self._ai(),
            feedback=self._feedback(),
        )

    def _documents(self) -> DocumentStats:
        rows = self.db.execute(
            select(
                Document.status, func.count(), func.sum(Document.chunk_count), func.sum(Document.size_bytes)
            )
            .where(Document.workspace_id == self.workspace_id)
            .group_by(Document.status)
        ).all()
        by_status = {status.value: 0 for status in DocumentStatus}
        by_status.update({status.value: int(n) for status, n, _, _ in rows})
        return DocumentStats(
            total=sum(by_status.values()),
            by_status=by_status,
            passages=sum(int(r[2] or 0) for r in rows),
            storage_bytes=sum(int(r[3] or 0) for r in rows),
        )

    def _processing(self) -> ProcessingStats:
        recent = (
            Job.workspace_id == self.workspace_id,
            Job.kind == "document.ingest",
            Job.created_at >= self.since,
        )
        by_status = self.db.execute(
            select(Job.status, func.count()).where(*recent).group_by(Job.status)
        ).all()
        retried = self.db.scalar(select(func.count()).select_from(Job).where(*recent, Job.attempts > 1)) or 0
        failures = self.db.scalars(
            select(Document)
            .where(Document.workspace_id == self.workspace_id, Document.status == DocumentStatus.FAILED)
            .order_by(Document.updated_at.desc())
            .limit(5)
        ).all()
        return ProcessingStats(
            jobs_by_status={status.value: int(n) for status, n in by_status},
            jobs_retried=int(retried),
            recent_failures=[
                FailedDocument(id=d.id, title=d.title, error_message=d.error_message, updated_at=d.updated_at)
                for d in failures
            ],
        )

    def _usage(self) -> UsageStats:
        answers = (
            Message.workspace_id == self.workspace_id,
            Message.role == MessageRole.ASSISTANT,
            Message.outcome.is_not(None),  # greetings are not questions
            Message.created_at >= self.since,
        )
        total, answered, tokens_in, tokens_out, p50, p95 = self.db.execute(
            select(
                func.count(),
                func.count().filter(Message.outcome == "answered"),
                func.coalesce(func.sum(Message.input_tokens), 0),
                func.coalesce(func.sum(Message.output_tokens), 0),
                _percentile(0.5, Message.retrieval_ms),
                _percentile(0.95, Message.retrieval_ms),
            ).where(*answers)
        ).one()
        people = (
            self.db.scalar(
                select(func.count(func.distinct(Conversation.user_id)))
                .join(Message, Message.conversation_id == Conversation.id)
                .where(*answers)
            )
            or 0
        )
        day = func.date(func.timezone("UTC", Message.created_at))
        first = self.now.date() - timedelta(days=13)
        counts = {
            d: int(n)
            for d, n in self.db.execute(select(day, func.count()).where(*answers).group_by(day)).all()
        }
        return UsageStats(
            questions=int(total),
            answered=int(answered),
            insufficient=int(total) - int(answered),
            active_people=int(people),
            input_tokens=int(tokens_in),
            output_tokens=int(tokens_out),
            by_day=[
                DayUsage(day=d, questions=counts.get(d, 0))
                for d in (first + timedelta(days=i) for i in range(14))
            ],
            retrieval_p50_ms=_number(p50),
            retrieval_p95_ms=_number(p95),
        )

    def _ai(self) -> list[AiOperationStats]:
        rows = self.db.execute(
            select(
                AiCall.operation,
                func.count(),
                func.count().filter(AiCall.ok.is_(False)),
                _percentile(0.5, AiCall.latency_ms),
                _percentile(0.95, AiCall.latency_ms),
            )
            .where(AiCall.workspace_id == self.workspace_id, AiCall.created_at >= self.since)
            .group_by(AiCall.operation)
            .order_by(AiCall.operation)
        ).all()
        return [
            AiOperationStats(
                operation=op, calls=int(n), failures=int(bad), p50_ms=_number(a) or 0, p95_ms=_number(b) or 0
            )
            for op, n, bad, a, b in rows
        ]

    def _feedback(self) -> FeedbackStats:
        rows = self.db.execute(
            select(Feedback.rating, func.count())
            .where(Feedback.workspace_id == self.workspace_id)
            .group_by(Feedback.rating)
        ).all()
        counts = {rating: int(n) for rating, n in rows}
        return FeedbackStats(
            positive=counts.get(FeedbackRating.POSITIVE, 0), negative=counts.get(FeedbackRating.NEGATIVE, 0)
        )

    def evaluations(self, limit: int) -> list[EvaluationRun]:
        """Runs over the bundled sample dataset; they contain no workspace data."""
        return list(
            self.db.scalars(
                select(EvaluationRun).order_by(EvaluationRun.created_at.desc()).limit(limit)
            ).all()
        )


# ------------------------------------------------------------------ Prometheus
_METRICS: tuple[tuple[str, str, str, tuple[str, ...], str], ...] = (
    (
        "knowflow_jobs",
        "gauge",
        "Jobs in the queue table by kind and status",
        ("kind", "status"),
        "SELECT kind, status, count(*) FROM jobs GROUP BY kind, status",
    ),
    (
        "knowflow_jobs_retried",
        "gauge",
        "Jobs that needed more than one attempt",
        ("kind",),
        "SELECT kind, count(*) FROM jobs WHERE attempts > 1 GROUP BY kind",
    ),
    (
        "knowflow_job_queue_oldest_seconds",
        "gauge",
        "Age of the oldest job that is due and still waiting",
        (),
        "SELECT coalesce(extract(epoch FROM now() - min(run_at)), 0) FROM jobs "
        "WHERE status = 'queued' AND run_at <= now()",
    ),
    (
        "knowflow_documents",
        "gauge",
        "Documents by processing status",
        ("status",),
        "SELECT status, count(*) FROM documents GROUP BY status",
    ),
    (
        "knowflow_ai_calls_24h",
        "gauge",
        "AI provider calls in the last 24 hours by outcome",
        ("operation", "provider", "outcome"),
        "SELECT operation, provider, coalesce(error_code, 'ok'), count(*) FROM ai_calls "
        "WHERE created_at > now() - interval '24 hours' GROUP BY 1, 2, 3",
    ),
    (
        "knowflow_ai_latency_p95_ms_24h",
        "gauge",
        "95th percentile AI provider latency in the last 24 hours",
        ("operation",),
        "SELECT operation, percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) FROM ai_calls "
        "WHERE created_at > now() - interval '24 hours' GROUP BY 1",
    ),
    (
        "knowflow_ai_tokens_24h",
        "gauge",
        "Tokens reported by the provider in the last 24 hours",
        ("direction",),
        "SELECT d, coalesce(sum(n), 0) FROM (SELECT 'input' AS d, input_tokens AS n FROM ai_calls "
        "WHERE created_at > now() - interval '24 hours' UNION ALL SELECT 'output', output_tokens "
        "FROM ai_calls WHERE created_at > now() - interval '24 hours') t GROUP BY d",
    ),
    (
        "knowflow_retrieval_p95_ms_24h",
        "gauge",
        "95th percentile retrieval time (query embedding + search) in the last 24 hours",
        (),
        "SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY retrieval_ms) FROM messages "
        "WHERE retrieval_ms IS NOT NULL AND created_at > now() - interval '24 hours'",
    ),
)


def prometheus_text(db: Session) -> str:
    """Prometheus exposition format. Labels are fixed vocabularies: no names, titles or IDs."""
    lines: list[str] = []
    for name, kind, description, labels, query in _METRICS:
        lines += [f"# HELP {name} {description}", f"# TYPE {name} {kind}"]
        for row in db.execute(text(query)).all():
            if row[-1] is None:
                continue
            pairs = ",".join(f'{key}="{value}"' for key, value in zip(labels, row, strict=False))
            lines.append(f"{name}{{{pairs}}} {float(row[-1]):g}" if pairs else f"{name} {float(row[-1]):g}")
    return "\n".join(lines) + "\n"
