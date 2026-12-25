from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel


class DocumentStats(BaseModel):
    total: int
    by_status: dict[str, int]
    passages: int
    storage_bytes: int


class FailedDocument(BaseModel):
    id: uuid.UUID
    title: str
    error_message: str | None
    updated_at: datetime


class ProcessingStats(BaseModel):
    jobs_by_status: dict[str, int]
    jobs_retried: int
    recent_failures: list[FailedDocument]


class DayUsage(BaseModel):
    day: date
    questions: int


class UsageStats(BaseModel):
    questions: int
    answered: int
    insufficient: int
    active_people: int
    input_tokens: int
    output_tokens: int
    by_day: list[DayUsage]
    retrieval_p50_ms: float | None
    retrieval_p95_ms: float | None


class AiOperationStats(BaseModel):
    operation: str
    calls: int
    failures: int
    p50_ms: float
    p95_ms: float


class FeedbackStats(BaseModel):
    positive: int
    negative: int


class AdminOverviewOut(BaseModel):
    """Counts for one workspace. Usage, AI and job numbers cover the last ``window_days`` days."""

    window_days: int
    documents: DocumentStats
    processing: ProcessingStats
    usage: UsageStats
    ai: list[AiOperationStats]
    feedback: FeedbackStats
