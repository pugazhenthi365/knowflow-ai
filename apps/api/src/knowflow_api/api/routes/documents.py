from __future__ import annotations

import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Query, Response, UploadFile, status

from knowflow_api.ai.base import ProviderError, to_app_error
from knowflow_api.api.deps import (
    AiDep,
    CollectionServiceDep,
    DbSession,
    DocumentServiceDep,
    SettingsDep,
    WorkspaceCtx,
)
from knowflow_api.models import DocumentChunk, DocumentStatus
from knowflow_api.rag.retrieval import Retriever, Scope
from knowflow_api.schemas.documents import (
    CollectionCreateIn,
    CollectionMemberIn,
    CollectionMemberOut,
    CollectionOut,
    CollectionUpdateIn,
    DocumentOut,
    DocumentPage,
    DocumentUpdateIn,
    PassageOut,
    PassagePage,
    SearchHitOut,
    SearchIn,
    SearchOut,
    Title,
)
from knowflow_api.security import rate_limit
from knowflow_api.services.collections import CollectionView
from knowflow_api.services.documents import DocumentView, too_large

router = APIRouter(prefix="/workspaces/{workspace_id}")
NO_CONTENT = status.HTTP_204_NO_CONTENT


def _collection(view: CollectionView) -> CollectionOut:
    c = view.collection
    return CollectionOut(
        id=c.id,
        name=c.name,
        description=c.description,
        access=view.access,
        document_count=view.document_count,
        created_at=c.created_at,
    )


def _document(view: DocumentView) -> DocumentOut:
    d = view.document
    return DocumentOut(
        id=d.id,
        collection_id=d.collection_id,
        collection_name=view.collection_name,
        title=d.title,
        original_filename=d.original_filename,
        content_type=d.content_type,
        size_bytes=d.size_bytes,
        status=d.status,
        error_message=d.error_message,
        page_count=d.page_count,
        chunk_count=d.chunk_count,
        uploaded_by=view.uploaded_by,
        created_at=d.created_at,
        indexed_at=d.indexed_at,
    )


def _passage(chunk: DocumentChunk) -> PassageOut:
    return PassageOut(
        id=chunk.id,
        index=chunk.chunk_index,
        page_number=chunk.page_number,
        section=chunk.section,
        text=chunk.content,
    )


# ------------------------------------------------------------------ collections
@router.get("/collections", response_model=list[CollectionOut], tags=["collections"])
def list_collections(service: CollectionServiceDep) -> list[CollectionOut]:
    return [_collection(v) for v in service.list_all()]


@router.post(
    "/collections", response_model=CollectionOut, status_code=status.HTTP_201_CREATED, tags=["collections"]
)
def create_collection(body: CollectionCreateIn, service: CollectionServiceDep) -> CollectionOut:
    return _collection(service.create(body.name, body.description or None))


@router.get("/collections/{collection_id}", response_model=CollectionOut, tags=["collections"])
def get_collection(collection_id: uuid.UUID, service: CollectionServiceDep) -> CollectionOut:
    return _collection(service.view(*service.get(collection_id)))


@router.patch("/collections/{collection_id}", response_model=CollectionOut, tags=["collections"])
def update_collection(
    collection_id: uuid.UUID, body: CollectionUpdateIn, service: CollectionServiceDep
) -> CollectionOut:
    changes: dict[str, str | None] = {}
    if body.name is not None:
        changes["name"] = body.name
    if "description" in body.model_fields_set:
        changes["description"] = body.description or None
    return _collection(service.update(collection_id, changes))


@router.delete("/collections/{collection_id}", status_code=NO_CONTENT, tags=["collections"])
def delete_collection(collection_id: uuid.UUID, service: CollectionServiceDep) -> None:
    service.delete(collection_id)


@router.get(
    "/collections/{collection_id}/members", response_model=list[CollectionMemberOut], tags=["collections"]
)
def list_collection_members(
    collection_id: uuid.UUID, service: CollectionServiceDep
) -> list[CollectionMemberOut]:
    return [
        CollectionMemberOut(user_id=u.id, display_name=u.display_name, email=u.email, role=role)
        for u, role in service.members(collection_id)
    ]


@router.put("/collections/{collection_id}/members/{user_id}", status_code=NO_CONTENT, tags=["collections"])
def set_collection_member(
    collection_id: uuid.UUID, user_id: uuid.UUID, body: CollectionMemberIn, service: CollectionServiceDep
) -> None:
    service.set_member(collection_id, user_id, body.role)


@router.delete("/collections/{collection_id}/members/{user_id}", status_code=NO_CONTENT, tags=["collections"])
def remove_collection_member(
    collection_id: uuid.UUID, user_id: uuid.UUID, service: CollectionServiceDep
) -> None:
    service.remove_member(collection_id, user_id)


# ------------------------------------------------------------------ documents
@router.post(
    "/collections/{collection_id}/documents",
    response_model=DocumentOut,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["documents"],
    summary="Upload a file; processing continues in the background",
)
def upload_document(
    collection_id: uuid.UUID,
    service: DocumentServiceDep,
    settings: SettingsDep,
    file: Annotated[UploadFile, File(description="PDF, DOCX, TXT or Markdown")],
    title: Annotated[Title | None, Form()] = None,
) -> DocumentOut:
    data = file.file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise too_large(settings)
    return _document(service.upload(collection_id, file.filename, data, title))


@router.get("/documents", response_model=DocumentPage, tags=["documents"])
def list_documents(
    service: DocumentServiceDep,
    collection_id: uuid.UUID | None = None,
    status: DocumentStatus | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> DocumentPage:
    items, total = service.list_page(
        collection_id=collection_id, status=status, search=q, limit=limit, offset=offset
    )
    return DocumentPage(items=[_document(v) for v in items], total=total)


@router.get("/documents/{document_id}", response_model=DocumentOut, tags=["documents"])
def get_document(document_id: uuid.UUID, service: DocumentServiceDep) -> DocumentOut:
    return _document(service.get(document_id))


@router.patch("/documents/{document_id}", response_model=DocumentOut, tags=["documents"])
def update_document(
    document_id: uuid.UUID, body: DocumentUpdateIn, service: DocumentServiceDep
) -> DocumentOut:
    return _document(service.update(document_id, body.title, body.collection_id))


@router.delete("/documents/{document_id}", status_code=NO_CONTENT, tags=["documents"])
def delete_document(document_id: uuid.UUID, service: DocumentServiceDep) -> None:
    service.delete(document_id)


@router.post(
    "/documents/{document_id}/reprocess",
    response_model=DocumentOut,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["documents"],
)
def reprocess_document(document_id: uuid.UUID, service: DocumentServiceDep) -> DocumentOut:
    return _document(service.reprocess(document_id))


@router.get("/documents/{document_id}/content", tags=["documents"], summary="Download the original file")
def download_document(document_id: uuid.UUID, service: DocumentServiceDep) -> Response:
    document, data = service.content(document_id)
    filename = quote(document.original_filename, safe="")
    # Always an attachment with a type we chose at upload, so a file can never run as a page on our
    # origin. The filename is percent-encoded (RFC 5987): quotes or line breaks cannot add headers.
    return Response(
        content=data,
        media_type=document.content_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@router.get("/documents/{document_id}/passages", response_model=PassagePage, tags=["documents"])
def list_passages(
    document_id: uuid.UUID,
    service: DocumentServiceDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> PassagePage:
    items, total = service.chunks(document_id, limit, offset)
    return PassagePage(items=[_passage(c) for c in items], total=total)


@router.get("/documents/{document_id}/passages/{passage_id}", response_model=PassageOut, tags=["documents"])
def get_passage(document_id: uuid.UUID, passage_id: uuid.UUID, service: DocumentServiceDep) -> PassageOut:
    return _passage(service.chunk(document_id, passage_id))


# ------------------------------------------------------------------ search
@router.post("/search", response_model=SearchOut, tags=["search"], summary="Search passages you can access")
def search(body: SearchIn, ctx: WorkspaceCtx, db: DbSession, settings: SettingsDep, ai: AiDep) -> SearchOut:
    rate_limit.hit(db, rate_limit.SEARCH_PER_USER, str(ctx.user.id))
    db.commit()
    scope = Scope(body.collection_ids, body.document_ids)
    try:
        vector = ai.embed_query(body.query, ctx.workspace.id)
    except ProviderError as exc:
        raise to_app_error(exc) from None
    retriever = Retriever(db, settings, ai, ctx)
    if body.mode == "semantic":
        hits = retriever.vector_search(vector, body.limit, scope)
    else:
        hits = retriever.hybrid_search(body.query, vector, scope)[: body.limit]
    return SearchOut(
        mode=body.mode,
        results=[
            SearchHitOut(
                chunk_id=h.chunk_id,
                document_id=h.document_id,
                document_title=h.document_title,
                collection_id=h.collection_id,
                page_number=h.page_number,
                section=h.section,
                text=h.content,
                similarity=round(h.similarity, 4) if h.similarity is not None else None,
                score=round(h.score, 6),
            )
            for h in hits
        ],
    )
