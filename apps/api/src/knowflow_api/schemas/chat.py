from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from knowflow_api.models import AnswerOutcome, FeedbackRating, MessageRole

ConversationTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=2000)]
Comment = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConversationCreateIn(_In):
    title: ConversationTitle | None = None


class ConversationUpdateIn(_In):
    title: ConversationTitle


class QuestionIn(_In):
    question: Question


class FeedbackIn(_In):
    rating: FeedbackRating
    comment: Comment | None = None


class FeedbackOut(BaseModel):
    rating: FeedbackRating
    comment: str | None


class ConversationOut(BaseModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationPage(BaseModel):
    items: list[ConversationOut]
    total: int


class CitationLinks(BaseModel):
    """Ready-made links, so a client can make every citation clickable without building URLs."""

    app: str  # page in the web app that opens the document at the cited passage
    document: str  # API: document details
    passage: str | None  # API: the full cited passage; null if the document was reprocessed since
    download: str  # API: the original file


class CitationOut(BaseModel):
    number: int  # matches [n] in the answer text
    document_id: uuid.UUID
    document_title: str
    chunk_id: uuid.UUID
    page_number: int | None  # null for formats without pages, never estimated
    section: str | None
    excerpt: str  # verbatim text of the cited passage
    similarity: float | None
    links: CitationLinks


class ChatMessageOut(BaseModel):
    id: uuid.UUID
    role: MessageRole
    content: str
    citations: list[CitationOut]
    outcome: AnswerOutcome | None
    model: str | None
    # True when a cited document is no longer accessible to the reader; the text is then replaced.
    withheld: bool
    feedback: FeedbackOut | None
    created_at: datetime


class ConversationDetailOut(ConversationOut):
    messages: list[ChatMessageOut]


class AskOut(BaseModel):
    conversation: ConversationOut
    question: ChatMessageOut
    answer: ChatMessageOut


class FeedbackEntryOut(BaseModel):
    id: uuid.UUID
    rating: FeedbackRating
    comment: str | None
    user: str
    conversation_id: uuid.UUID
    message_id: uuid.UUID
    question: str
    answer: str
    updated_at: datetime


class FeedbackPage(BaseModel):
    items: list[FeedbackEntryOut]
    total: int


class AiStatusOut(BaseModel):
    # live: a real provider is configured. demo: the built-in mock. unavailable: no API key.
    mode: Literal["live", "demo", "unavailable"]
    provider: str
    generation_model: str
    embedding_model: str


class SampleQuestionsOut(BaseModel):
    questions: list[str]


class EvaluationOut(BaseModel):
    id: uuid.UUID
    dataset_version: str
    provider: str
    generation_model: str
    embedding_model: str
    question_count: int
    recall_at_k: float
    mrr: float
    metrics: dict[str, Any]
    created_at: datetime
