"""Conversations with the assistant.

A conversation belongs to one person in one workspace; nobody else can open it, whatever their
role. A question and its answer are stored together, only after the answer exists: if the AI
provider fails, the caller gets an error and the conversation is unchanged.

Access is checked again when old answers are read. If the reader can no longer open one of the
documents an answer was based on, that answer is withheld and not sent to the AI as history.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from knowflow_api.ai.base import ChatTurn, GenerationResult, ProviderError, to_app_error
from knowflow_api.ai.service import AiService
from knowflow_api.ai.text import is_follow_up, is_small_talk, overview_subject
from knowflow_api.core.config import Settings
from knowflow_api.core.errors import AppError
from knowflow_api.models import (
    AnswerOutcome,
    Conversation,
    Document,
    DocumentChunk,
    Feedback,
    FeedbackRating,
    Message,
    MessageRole,
    User,
    WorkspaceRole,
)
from knowflow_api.rag.answer import INSUFFICIENT, Answer, build_context, verify_answer
from knowflow_api.rag.prompt import build_request
from knowflow_api.rag.retrieval import Retriever
from knowflow_api.security import rate_limit
from knowflow_api.services.collections import accessible_collection_ids
from knowflow_api.services.workspaces import WorkspaceContext

logger = logging.getLogger("knowflow.chat")

DEFAULT_TITLE = "New conversation"
WITHHELD = "This answer is hidden because you no longer have access to one of its sources."
INTRODUCTION = (
    "Hello! I answer questions about the documents in this workspace and show the source of every answer. "
    'Ask something specific, for example "How many days of leave do we get?", or ask what a document '
    "is about."
)
HISTORY_MESSAGE_CHARS = 1500


@dataclass(frozen=True)
class MessageView:
    message: Message
    content: str
    citations: list[dict[str, Any]]
    withheld: bool = False
    feedback: Feedback | None = None


@dataclass
class _Visibility:
    documents: set[uuid.UUID] = field(default_factory=set)
    chunks: set[uuid.UUID] = field(default_factory=set)


def conversation_not_found() -> AppError:
    return AppError(404, "CONVERSATION_NOT_FOUND", "Conversation not found.")


class ChatService:
    def __init__(self, db: Session, settings: Settings, ai: AiService, ctx: WorkspaceContext) -> None:
        self.db = db
        self.settings = settings
        self.ai = ai
        self.ctx = ctx

    # ---------------------------------------------------------------- conversations
    def _get(self, conversation_id: uuid.UUID, *, lock: bool = False) -> Conversation:
        query = select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.workspace_id == self.ctx.workspace.id,
            Conversation.user_id == self.ctx.user.id,
        )
        conversation = self.db.scalar(query.with_for_update() if lock else query)
        if conversation is None:
            raise conversation_not_found()
        return conversation

    def list_page(self, limit: int, offset: int) -> tuple[list[Conversation], int]:
        mine = (
            Conversation.workspace_id == self.ctx.workspace.id,
            Conversation.user_id == self.ctx.user.id,
        )
        total = self.db.scalar(select(func.count()).select_from(Conversation).where(*mine)) or 0
        rows = self.db.scalars(
            select(Conversation)
            .where(*mine)
            .order_by(Conversation.updated_at.desc(), Conversation.id)
            .limit(limit)
            .offset(offset)
        ).all()
        return list(rows), int(total)

    def create(self, title: str | None) -> Conversation:
        conversation = Conversation(
            workspace_id=self.ctx.workspace.id, user_id=self.ctx.user.id, title=title or DEFAULT_TITLE
        )
        self.db.add(conversation)
        self.db.commit()
        return conversation

    def rename(self, conversation_id: uuid.UUID, title: str) -> Conversation:
        conversation = self._get(conversation_id)
        conversation.title = title
        self.db.commit()
        return conversation

    def delete(self, conversation_id: uuid.UUID) -> None:
        self.db.delete(self._get(conversation_id))
        self.db.commit()

    def read(self, conversation_id: uuid.UUID) -> tuple[Conversation, list[MessageView]]:
        conversation = self._get(conversation_id)
        messages = self.db.scalars(
            select(Message).where(Message.conversation_id == conversation.id).order_by(Message.position)
        ).all()
        return conversation, self._views(messages)

    # ---------------------------------------------------------------- visibility
    def _visibility(self, messages: Sequence[Message]) -> _Visibility:
        cited = [c for m in messages for c in m.citations]
        if not cited:
            return _Visibility()
        documents = {uuid.UUID(c["document_id"]) for c in cited}
        chunks = {uuid.UUID(c["chunk_id"]) for c in cited}
        return _Visibility(
            set(
                self.db.scalars(
                    select(Document.id).where(
                        Document.id.in_(documents),
                        Document.workspace_id == self.ctx.workspace.id,
                        Document.collection_id.in_(accessible_collection_ids(self.ctx)),
                    )
                )
            ),
            set(self.db.scalars(select(DocumentChunk.id).where(DocumentChunk.id.in_(chunks)))),
        )

    def _views(self, messages: Sequence[Message]) -> list[MessageView]:
        visible = self._visibility(messages)
        ids = [m.id for m in messages]
        feedback = {
            f.message_id: f
            for f in self.db.scalars(
                select(Feedback).where(Feedback.message_id.in_(ids), Feedback.user_id == self.ctx.user.id)
            )
        }
        views = []
        for message in messages:
            if any(uuid.UUID(c["document_id"]) not in visible.documents for c in message.citations):
                views.append(MessageView(message, WITHHELD, [], True, feedback.get(message.id)))
                continue
            citations = [
                {**c, "passage_available": uuid.UUID(c["chunk_id"]) in visible.chunks}
                for c in message.citations
            ]
            views.append(MessageView(message, message.content, citations, False, feedback.get(message.id)))
        return views

    # ---------------------------------------------------------------- asking
    def _history(self, conversation_id: uuid.UUID) -> list[ChatTurn]:
        limit = self.settings.history_max_messages
        if limit == 0:
            return []
        recent = self.db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.position.desc())
            .limit(limit)
        ).all()
        turns = []
        for view in self._views(list(reversed(recent))):
            if view.withheld or view.content == INTRODUCTION or is_small_talk(view.content):
                continue
            content = re.sub(r"\s?\[\d+\]", "", view.content)[:HISTORY_MESSAGE_CHARS]
            turns.append(ChatTurn(view.message.role.value, content))
        return turns

    def _last_cited_documents(self, conversation_id: uuid.UUID) -> list[uuid.UUID]:
        """What "that document" most likely means. Access is checked again by the retriever."""
        citations = self.db.scalar(
            select(Message.citations)
            .where(Message.conversation_id == conversation_id, func.jsonb_array_length(Message.citations) > 0)
            .order_by(Message.position.desc())
            .limit(1)
        )
        return [uuid.UUID(c["document_id"]) for c in citations or []]

    def ask(self, conversation_id: uuid.UUID, question: str) -> tuple[Conversation, list[MessageView]]:
        self._get(conversation_id)
        limit = rate_limit.chat_per_user(self.settings.chat_requests_per_hour)
        rate_limit.hit(self.db, limit, str(self.ctx.user.id))
        if is_small_talk(question):  # needs no documents and no AI
            return self._store(conversation_id, question, Answer(INTRODUCTION, []), None, None, None)
        history = self._history(conversation_id)
        subject = overview_subject(question)
        recent_documents = self._last_cited_documents(conversation_id) if subject == [] else []
        self.db.commit()  # releases the connection while waiting for the AI provider

        started = time.perf_counter()
        query = retrieval_query(question, history)
        try:
            retriever = Retriever(self.db, self.settings, self.ai, self.ctx)
            hits = retriever.overview(subject, recent_documents) if subject is not None else []
            if not hits:
                vector = self.ai.embed_query(query, self.ctx.workspace.id)
                hits = retriever.evidence(query, vector)
            self.db.commit()
            retrieval_ms = round((time.perf_counter() - started) * 1000)
            context = build_context(hits, self.settings.context_max_chars)
            answer, result, generation_ms = INSUFFICIENT, None, None
            if context:  # without evidence there is nothing to ask the model
                generation_started = time.perf_counter()
                result = self.ai.generate(
                    build_request(
                        question, [s for s, _ in context], history, self.settings.ai_max_output_tokens
                    ),
                    self.ctx.workspace.id,
                )
                generation_ms = round((time.perf_counter() - generation_started) * 1000)
                answer = verify_answer(result.text, context)
                if result.truncated and answer.grounded:
                    answer = replace(answer, text=f"{answer.text} …")
        except ProviderError as exc:
            self.db.rollback()
            raise to_app_error(exc) from None
        logger.info(
            "Question answered",
            extra={
                "outcome": "answered" if answer.grounded else "insufficient",
                "evidence_chunks": len(context),
                "citations": len(answer.citations),
                "retrieval_ms": retrieval_ms,
                "generation_ms": generation_ms,
            },
        )
        return self._store(conversation_id, question, answer, result, retrieval_ms, generation_ms)

    def _store(
        self,
        conversation_id: uuid.UUID,
        question: str,
        answer: Answer,
        result: GenerationResult | None,
        retrieval_ms: int | None,
        generation_ms: int | None,
    ) -> tuple[Conversation, list[MessageView]]:
        conversation = self._get(conversation_id, lock=True)  # orders concurrent questions
        last = self.db.scalar(
            select(func.max(Message.position)).where(Message.conversation_id == conversation.id)
        )
        position = -1 if last is None else int(last)
        outcome: AnswerOutcome | None = None  # small talk is neither answered nor refused
        if answer.text != INTRODUCTION:
            outcome = AnswerOutcome.ANSWERED if answer.grounded else AnswerOutcome.INSUFFICIENT_EVIDENCE
        common = {"workspace_id": self.ctx.workspace.id, "conversation_id": conversation.id}
        asked = Message(
            **common, role=MessageRole.USER, content=question, position=position + 1, citations=[]
        )
        answered = Message(
            **common,
            role=MessageRole.ASSISTANT,
            content=answer.text,
            position=position + 2,
            citations=[
                {
                    "number": c.number,
                    "chunk_id": str(c.hit.chunk_id),
                    "document_id": str(c.hit.document_id),
                    "document_title": c.hit.document_title,
                    "page_number": c.hit.page_number,
                    "section": c.hit.section,
                    "excerpt": c.excerpt,
                    "similarity": round(c.hit.similarity, 4) if c.hit.similarity is not None else None,
                }
                for c in answer.citations
            ],
            outcome=outcome,
            model=result.model if result else None,
            input_tokens=result.input_tokens if result else None,
            output_tokens=result.output_tokens if result else None,
            retrieval_ms=retrieval_ms,
            generation_ms=generation_ms,
        )
        self.db.add_all([asked, answered])
        if conversation.title == DEFAULT_TITLE and outcome is not None:
            conversation.title = question if len(question) <= 80 else question[:79].rstrip() + "…"
        conversation.updated_at = func.now()
        self.db.commit()
        self.db.refresh(conversation)
        return conversation, self._views([asked, answered])

    # ---------------------------------------------------------------- feedback
    def _own_answer(self, conversation_id: uuid.UUID, message_id: uuid.UUID) -> Message:
        self._get(conversation_id)
        message = self.db.scalar(
            select(Message).where(
                Message.id == message_id,
                Message.conversation_id == conversation_id,
                Message.role == MessageRole.ASSISTANT,
            )
        )
        if message is None:
            raise AppError(404, "MESSAGE_NOT_FOUND", "Answer not found.")
        return message

    def _own_feedback(self, message_id: uuid.UUID) -> Feedback | None:
        return self.db.scalar(
            select(Feedback).where(Feedback.message_id == message_id, Feedback.user_id == self.ctx.user.id)
        )

    def rate(
        self, conversation_id: uuid.UUID, message_id: uuid.UUID, rating: FeedbackRating, comment: str | None
    ) -> Feedback:
        message = self._own_answer(conversation_id, message_id)
        feedback = self._own_feedback(message.id)
        if feedback is None:
            feedback = Feedback(
                workspace_id=self.ctx.workspace.id, message_id=message.id, user_id=self.ctx.user.id
            )
            self.db.add(feedback)
        feedback.rating = rating
        feedback.comment = comment
        try:
            self.db.commit()
        except IntegrityError:  # two clicks at once
            self.db.rollback()
            raise AppError(409, "CONFLICT", "Feedback was saved at the same time. Try again.") from None
        return feedback

    def unrate(self, conversation_id: uuid.UUID, message_id: uuid.UUID) -> None:
        message = self._own_answer(conversation_id, message_id)
        feedback = self._own_feedback(message.id)
        if feedback is not None:
            self.db.delete(feedback)
            self.db.commit()

    def workspace_feedback(
        self, rating: FeedbackRating | None, limit: int, offset: int
    ) -> tuple[list[tuple[Feedback, str, str, MessageView]], int]:
        """For admins: rated answers with their question. Unrated conversations stay private."""
        self.ctx.require(WorkspaceRole.ADMIN)
        where = [Feedback.workspace_id == self.ctx.workspace.id]
        if rating is not None:
            where.append(Feedback.rating == rating)
        total = self.db.scalar(select(func.count()).select_from(Feedback).where(*where)) or 0
        rows = self.db.execute(
            select(Feedback, User.display_name, Message)
            .join(User, User.id == Feedback.user_id)
            .join(Message, Message.id == Feedback.message_id)
            .where(*where)
            .order_by(Feedback.updated_at.desc(), Feedback.id)
            .limit(limit)
            .offset(offset)
        ).all()
        views = {v.message.id: v for v in self._views([m for _, _, m in rows])}
        result = []
        for feedback, name, message in rows:
            question = self.db.scalar(
                select(Message.content).where(
                    Message.conversation_id == message.conversation_id,
                    Message.position == message.position - 1,
                )
            )
            result.append((feedback, name, question or "", views[message.id]))
        return result, int(total)


def retrieval_query(question: str, history: Sequence[ChatTurn]) -> str:
    """Follow-ups such as "And how long does it take?" say little on their own, so the previous
    question is added for retrieval. Self-contained questions are searched as they are."""
    previous = next((t.text for t in reversed(history) if t.role == "user"), None)
    if previous and is_follow_up(question):
        return f"{previous}\n{question}"
    return question
