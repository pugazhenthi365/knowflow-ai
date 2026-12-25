"""Uploading, listing, reading, moving, reprocessing and deleting documents."""

from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import Select, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from knowflow_api.core.config import Settings
from knowflow_api.core.errors import AppError
from knowflow_api.documents.filetypes import validate_upload
from knowflow_api.jobs.documents import enqueue_file_deletion, enqueue_ingest
from knowflow_api.models import Document, DocumentChunk, DocumentCollection, DocumentStatus, User
from knowflow_api.security import rate_limit
from knowflow_api.services.audit import RequestMeta, record
from knowflow_api.services.collections import CollectionService, accessible_collection_ids
from knowflow_api.services.workspaces import WorkspaceContext
from knowflow_api.storage.base import FileMissing, Storage, document_key

logger = logging.getLogger("knowflow.documents")


def document_not_found() -> AppError:
    return AppError(404, "DOCUMENT_NOT_FOUND", "Document not found.")


def _duplicate() -> AppError:
    return AppError(409, "DUPLICATE_DOCUMENT", "This file is already in the collection.")


@dataclass(frozen=True)
class DocumentView:
    document: Document
    collection_name: str
    uploaded_by: str | None


class DocumentService:
    def __init__(
        self, db: Session, settings: Settings, storage: Storage, ctx: WorkspaceContext, meta: RequestMeta
    ) -> None:
        self.db = db
        self.settings = settings
        self.storage = storage
        self.ctx = ctx
        self.meta = meta
        self.collections = CollectionService(db, ctx, meta)

    def _record(self, action: str, document: Document, details: dict[str, object]) -> None:
        record(
            self.db,
            self.meta,
            action,
            actor_id=self.ctx.user.id,
            workspace_id=self.ctx.workspace.id,
            target_type="document",
            target_id=document.id,
            details=details,
        )

    def _visible(self) -> Select[Document, str, str | None]:
        return (
            select(Document, DocumentCollection.name, User.display_name)
            .join(DocumentCollection, DocumentCollection.id == Document.collection_id)
            .outerjoin(User, User.id == Document.uploaded_by_id)
            .where(
                Document.workspace_id == self.ctx.workspace.id,
                Document.collection_id.in_(accessible_collection_ids(self.ctx)),
            )
        )

    def get(self, document_id: uuid.UUID) -> DocumentView:
        row = self.db.execute(self._visible().where(Document.id == document_id)).first()
        if row is None:
            raise document_not_found()
        return DocumentView(row[0], row[1], row[2])

    def _editable(self, document_id: uuid.UUID) -> Document:
        document = self.get(document_id).document
        self.collections.require_editor(document.collection_id)
        locked = self.db.scalar(
            select(Document)
            .where(Document.id == document.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if locked is None:
            raise document_not_found()
        return locked

    # ---------------------------------------------------------------- upload
    def upload(
        self, collection_id: uuid.UUID, filename: str | None, data: bytes, title: str | None = None
    ) -> DocumentView:
        """Three steps, so a crash at any point is recoverable: the row (``uploaded``), the file,
        then ``queued`` together with its job. Housekeeping finishes interrupted uploads."""
        collection = self.collections.require_editor(collection_id)
        rate_limit.hit(self.db, rate_limit.UPLOAD_PER_USER, str(self.ctx.user.id))
        if len(data) > self.settings.max_upload_bytes:
            raise too_large(self.settings)
        file = validate_upload(filename, data)
        digest = hashlib.sha256(data).hexdigest()
        document = Document(
            id=uuid.uuid4(),
            workspace_id=self.ctx.workspace.id,
            collection_id=collection.id,
            title=(title or file.filename.rpartition(".")[0] or file.filename)[:255],
            original_filename=file.filename,
            content_type=file.content_type,
            size_bytes=len(data),
            sha256=digest,
            status=DocumentStatus.UPLOADED,
            uploaded_by_id=self.ctx.user.id,
        )
        self.db.add(document)
        self._record(
            "document.uploaded",
            document,
            {"collection_id": str(collection.id), "size_bytes": len(data), "type": file.kind.value},
        )
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raise _duplicate() from None
        try:
            self.storage.put(document_key(self.ctx.workspace.id, document.id), data)
        except Exception as exc:
            logger.error("File could not be stored", extra={"error_type": type(exc).__name__})
            self.db.delete(document)
            self.db.commit()
            raise AppError(
                503, "STORAGE_UNAVAILABLE", "The file could not be stored. Please try again."
            ) from None
        still_there = self.db.scalar(select(Document).where(Document.id == document.id).with_for_update())
        if still_there is None:  # the collection or workspace was deleted during the upload
            self.db.rollback()
            self.storage.delete(document_key(self.ctx.workspace.id, document.id))
            raise document_not_found()
        enqueue_ingest(self.db, document)
        self.db.commit()
        return DocumentView(document, collection.name, self.ctx.user.display_name)

    # ---------------------------------------------------------------- read
    def list_page(
        self,
        *,
        collection_id: uuid.UUID | None,
        status: DocumentStatus | None,
        search: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[DocumentView], int]:
        query = self._visible()
        if collection_id is not None:
            self.collections.get(collection_id)
            query = query.where(Document.collection_id == collection_id)
        if status is not None:
            query = query.where(Document.status == status)
        if search:
            query = query.where(Document.title.icontains(search, autoescape=True))
        total = self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = self.db.execute(
            query.order_by(Document.created_at.desc(), Document.id).limit(limit).offset(offset)
        ).all()
        return [DocumentView(d, name, uploader) for d, name, uploader in rows], int(total)

    def content(self, document_id: uuid.UUID) -> tuple[Document, bytes]:
        document = self.get(document_id).document
        try:
            data = self.storage.get(document_key(document.workspace_id, document.id))
        except FileMissing:
            raise AppError(404, "FILE_NOT_FOUND", "The stored file is missing.") from None
        self._record("document.downloaded", document, {})
        self.db.commit()
        return document, data

    def chunks(self, document_id: uuid.UUID, limit: int, offset: int) -> tuple[list[DocumentChunk], int]:
        document = self.get(document_id).document
        base = select(DocumentChunk).where(DocumentChunk.document_id == document.id)
        rows = self.db.scalars(base.order_by(DocumentChunk.chunk_index).limit(limit).offset(offset)).all()
        return list(rows), document.chunk_count

    def chunk(self, document_id: uuid.UUID, chunk_id: uuid.UUID) -> DocumentChunk:
        document = self.get(document_id).document
        chunk = self.db.scalar(
            select(DocumentChunk).where(
                DocumentChunk.id == chunk_id, DocumentChunk.document_id == document.id
            )
        )
        if chunk is None:
            raise AppError(404, "CHUNK_NOT_FOUND", "This passage no longer exists.")
        return chunk

    # ---------------------------------------------------------------- change
    def update(
        self, document_id: uuid.UUID, title: str | None, collection_id: uuid.UUID | None
    ) -> DocumentView:
        document = self._editable(document_id)
        details: dict[str, object] = {}
        if title is not None:
            document.title = title
            details["renamed"] = True
        if collection_id is not None and collection_id != document.collection_id:
            target = self.collections.require_editor(collection_id)
            details["from_collection"] = str(document.collection_id)
            details["to_collection"] = str(target.id)
            document.collection_id = target.id
        self._record("document.updated", document, details)
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            raise _duplicate() from None
        return self.get(document_id)

    def reprocess(self, document_id: uuid.UUID) -> DocumentView:
        document = self._editable(document_id)
        if document.status in (DocumentStatus.QUEUED, DocumentStatus.PROCESSING, DocumentStatus.UPLOADED):
            raise AppError(409, "ALREADY_PROCESSING", "This document is already being processed.")
        enqueue_ingest(self.db, document)
        self._record("document.reprocessed", document, {})
        self.db.commit()
        return self.get(document_id)

    def delete(self, document_id: uuid.UUID) -> None:
        document = self._editable(document_id)
        enqueue_file_deletion(self.db, [document_key(document.workspace_id, document.id)])
        self._record("document.deleted", document, {"collection_id": str(document.collection_id)})
        self.db.delete(document)
        self.db.commit()


def too_large(settings: Settings) -> AppError:
    return AppError(413, "PAYLOAD_TOO_LARGE", f"Files can be at most {settings.max_upload_mb} MB.")
