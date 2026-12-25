from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, status

from knowflow_api.api.deps import ChatServiceDep, WorkspaceCtx
from knowflow_api.models import Conversation, FeedbackRating
from knowflow_api.schemas.chat import (
    AskOut,
    ChatMessageOut,
    CitationLinks,
    CitationOut,
    ConversationCreateIn,
    ConversationDetailOut,
    ConversationOut,
    ConversationPage,
    ConversationUpdateIn,
    FeedbackEntryOut,
    FeedbackIn,
    FeedbackOut,
    FeedbackPage,
    QuestionIn,
)
from knowflow_api.services.chat import MessageView

router = APIRouter(prefix="/workspaces/{workspace_id}")
NO_CONTENT = status.HTTP_204_NO_CONTENT
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100_000)]


def _conversation(c: Conversation) -> ConversationOut:
    return ConversationOut(id=c.id, title=c.title, created_at=c.created_at, updated_at=c.updated_at)


def _citation(workspace_id: uuid.UUID, c: dict[str, Any]) -> CitationOut:
    document = f"/api/workspaces/{workspace_id}/documents/{c['document_id']}"
    return CitationOut(
        number=c["number"],
        document_id=c["document_id"],
        document_title=c["document_title"],
        chunk_id=c["chunk_id"],
        page_number=c["page_number"],
        section=c["section"],
        excerpt=c["excerpt"],
        similarity=c["similarity"],
        links=CitationLinks(
            app=f"/w/{workspace_id}/documents/{c['document_id']}?passage={c['chunk_id']}",
            document=document,
            passage=f"{document}/passages/{c['chunk_id']}" if c["passage_available"] else None,
            download=f"{document}/content",
        ),
    )


def _message(workspace_id: uuid.UUID, view: MessageView) -> ChatMessageOut:
    m = view.message
    return ChatMessageOut(
        id=m.id,
        role=m.role,
        content=view.content,
        citations=[_citation(workspace_id, c) for c in view.citations],
        outcome=m.outcome,
        model=m.model,
        withheld=view.withheld,
        feedback=FeedbackOut(rating=view.feedback.rating, comment=view.feedback.comment)
        if view.feedback
        else None,
        created_at=m.created_at,
    )


@router.get("/conversations", response_model=ConversationPage, tags=["chat"])
def list_conversations(service: ChatServiceDep, limit: Limit = 50, offset: Offset = 0) -> ConversationPage:
    items, total = service.list_page(limit, offset)
    return ConversationPage(items=[_conversation(c) for c in items], total=total)


@router.post(
    "/conversations", response_model=ConversationOut, status_code=status.HTTP_201_CREATED, tags=["chat"]
)
def create_conversation(body: ConversationCreateIn, service: ChatServiceDep) -> ConversationOut:
    return _conversation(service.create(body.title))


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailOut, tags=["chat"])
def get_conversation(
    conversation_id: uuid.UUID, ctx: WorkspaceCtx, service: ChatServiceDep
) -> ConversationDetailOut:
    conversation, messages = service.read(conversation_id)
    return ConversationDetailOut(
        **_conversation(conversation).model_dump(),
        messages=[_message(ctx.workspace.id, m) for m in messages],
    )


@router.patch("/conversations/{conversation_id}", response_model=ConversationOut, tags=["chat"])
def rename_conversation(
    conversation_id: uuid.UUID, body: ConversationUpdateIn, service: ChatServiceDep
) -> ConversationOut:
    return _conversation(service.rename(conversation_id, body.title))


@router.delete("/conversations/{conversation_id}", status_code=NO_CONTENT, tags=["chat"])
def delete_conversation(conversation_id: uuid.UUID, service: ChatServiceDep) -> None:
    service.delete(conversation_id)


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=AskOut,
    status_code=status.HTTP_201_CREATED,
    tags=["chat"],
    summary="Ask a question; answered from documents you can access, with citations",
)
def ask(conversation_id: uuid.UUID, body: QuestionIn, ctx: WorkspaceCtx, service: ChatServiceDep) -> AskOut:
    conversation, (question, answer) = service.ask(conversation_id, body.question)
    return AskOut(
        conversation=_conversation(conversation),
        question=_message(ctx.workspace.id, question),
        answer=_message(ctx.workspace.id, answer),
    )


@router.put(
    "/conversations/{conversation_id}/messages/{message_id}/feedback",
    response_model=FeedbackOut,
    tags=["feedback"],
)
def rate_answer(
    conversation_id: uuid.UUID, message_id: uuid.UUID, body: FeedbackIn, service: ChatServiceDep
) -> FeedbackOut:
    feedback = service.rate(conversation_id, message_id, body.rating, body.comment or None)
    return FeedbackOut(rating=feedback.rating, comment=feedback.comment)


@router.delete(
    "/conversations/{conversation_id}/messages/{message_id}/feedback",
    status_code=NO_CONTENT,
    tags=["feedback"],
)
def remove_rating(conversation_id: uuid.UUID, message_id: uuid.UUID, service: ChatServiceDep) -> None:
    service.unrate(conversation_id, message_id)


@router.get("/feedback", response_model=FeedbackPage, tags=["feedback"], summary="Rated answers (admin)")
def list_feedback(
    service: ChatServiceDep, rating: FeedbackRating | None = None, limit: Limit = 20, offset: Offset = 0
) -> FeedbackPage:
    items, total = service.workspace_feedback(rating, limit, offset)
    return FeedbackPage(
        items=[
            FeedbackEntryOut(
                id=f.id,
                rating=f.rating,
                comment=f.comment,
                user=name,
                conversation_id=view.message.conversation_id,
                message_id=f.message_id,
                question=question,
                answer=view.content,
                updated_at=f.updated_at,
            )
            for f, name, question, view in items
        ],
        total=total,
    )
