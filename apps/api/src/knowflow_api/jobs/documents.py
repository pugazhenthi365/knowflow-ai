"""The document pipeline: ``document.ingest`` and ``storage.delete`` jobs.

Ingestion is idempotent. A job carries the document's ``processing_version``; it only writes if
that version is still current and not indexed yet, and it replaces all chunks in one transaction.
Duplicate, outdated or repeated jobs therefore change nothing, and a reader never sees a
half-indexed document.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, insert, select, text
from sqlalchemy.orm import Session, sessionmaker

from knowflow_api.ai.base import EmbeddingText, ProviderError
from knowflow_api.ai.service import AiService
from knowflow_api.core.config import Settings
from knowflow_api.documents.chunking import Chunk, chunk_blocks
from knowflow_api.documents.filetypes import KIND_BY_CONTENT_TYPE
from knowflow_api.documents.parsers import DocumentError, parse_document
from knowflow_api.jobs.queue import ClaimedJob, PermanentJobError, RetryLater, enqueue
from knowflow_api.models import Document, DocumentChunk, DocumentStatus
from knowflow_api.storage.base import FileMissing, Storage

logger = logging.getLogger("knowflow.ingest")

DOCUMENT_INGEST = "document.ingest"
STORAGE_DELETE = "storage.delete"
STUCK_AFTER = timedelta(minutes=15)
_GAVE_UP = "Processing failed. Try again, or upload the document again if it keeps failing."


def enqueue_ingest(db: Session, document: Document) -> None:
    """Queue (re)processing in the caller's transaction. Older jobs for this document become no-ops."""
    document.processing_version += 1
    document.status = DocumentStatus.QUEUED
    document.error_message = None
    db.flush()
    enqueue(
        db,
        DOCUMENT_INGEST,
        {"document_id": str(document.id), "version": document.processing_version},
        workspace_id=document.workspace_id,
    )


def enqueue_file_deletion(db: Session, keys: list[str]) -> None:
    """Delete stored files after the caller's transaction commits. Not tied to the workspace row,
    because these jobs must survive the deletion of the workspace itself."""
    for start in range(0, len(keys), 100):
        enqueue(db, STORAGE_DELETE, {"keys": keys[start : start + 100]})


@dataclass(frozen=True)
class _Work:
    document_id: uuid.UUID
    workspace_id: uuid.UUID
    version: int
    title: str
    content_type: str
    storage_key: str


class DocumentJobs:
    def __init__(
        self, settings: Settings, sessions: sessionmaker[Session], storage: Storage, ai: AiService
    ) -> None:
        self.settings = settings
        self.sessions = sessions
        self.storage = storage
        self.ai = ai

    # ---------------------------------------------------------------- handlers
    def handle_delete(self, job: ClaimedJob) -> None:
        for key in job.payload["keys"]:
            self.storage.delete(str(key))

    def handle_ingest(self, job: ClaimedJob) -> None:
        work = self._start(uuid.UUID(str(job.payload["document_id"])), int(job.payload["version"]))
        if work is None:
            return
        started = time.perf_counter()
        try:
            chunks, page_count = self._extract(work)
            vectors = self._embed(work, chunks)
        except DocumentError as exc:
            self._finish_failed(work, str(exc))
            raise PermanentJobError(str(exc)) from None
        except ProviderError as exc:
            if not exc.retryable or job.is_last_attempt:
                self._finish_failed(work, _provider_reason(exc))
                raise PermanentJobError(f"{exc.code}: {exc}") from None
            self._back_to_queue(work)
            raise RetryLater(f"{exc.code}: {exc}", exc.retry_after) from None
        except Exception as exc:
            if job.is_last_attempt:
                self._finish_failed(work, _GAVE_UP)
            else:
                self._back_to_queue(work)
            # Only the type: parser and driver messages can quote document text.
            raise RetryLater(f"unexpected {type(exc).__name__}") from None
        stored = self._store(work, chunks, vectors, page_count)
        logger.info(
            "Document indexed" if stored else "Document changed while processing; result discarded",
            extra={
                "document_id": str(work.document_id),
                "chunks": len(chunks),
                "pages": page_count,
                "duration_ms": round((time.perf_counter() - started) * 1000),
            },
        )

    # ---------------------------------------------------------------- steps
    def _start(self, document_id: uuid.UUID, version: int) -> _Work | None:
        with self.sessions() as db:
            document = db.scalar(select(Document).where(Document.id == document_id).with_for_update())
            if (
                document is None
                or document.processing_version != version
                or document.status not in (DocumentStatus.QUEUED, DocumentStatus.PROCESSING)
            ):
                logger.info("Ingest job skipped (outdated)", extra={"document_id": str(document_id)})
                return None
            document.status = DocumentStatus.PROCESSING
            db.commit()
            return _Work(
                document.id,
                document.workspace_id,
                version,
                document.title,
                document.content_type,
                f"{document.workspace_id}/{document.id}",
            )

    def _extract(self, work: _Work) -> tuple[list[Chunk], int | None]:
        kind = KIND_BY_CONTENT_TYPE.get(work.content_type)
        if kind is None:
            raise DocumentError("This file type is not supported.")
        try:
            data = self.storage.get(work.storage_key)
        except FileMissing:
            raise DocumentError("The stored file is missing. Upload the document again.") from None
        parsed = parse_document(kind, data, max_pages=self.settings.max_document_pages)
        chunks = chunk_blocks(
            parsed.blocks, size=self.settings.chunk_size_chars, overlap=self.settings.chunk_overlap_chars
        )
        if len(chunks) > self.settings.max_document_chunks:
            raise DocumentError("The document contains too much text. Split it into smaller files.")
        return chunks, parsed.page_count

    def _embed(self, work: _Work, chunks: list[Chunk]) -> list[list[float]]:
        items = [
            EmbeddingText(c.text, title=f"{work.title} - {c.section}" if c.section else work.title)
            for c in chunks
        ]
        vectors: list[list[float]] = []
        size = self.settings.embedding_batch_size
        for start in range(0, len(items), size):
            vectors += self.ai.embed_documents(items[start : start + size], work.workspace_id)
        return vectors

    def _current(self, db: Session, work: _Work) -> Document | None:
        """The locked document, if this job still owns it."""
        return db.scalar(
            select(Document)
            .where(
                Document.id == work.document_id,
                Document.processing_version == work.version,
                Document.status.in_((DocumentStatus.QUEUED, DocumentStatus.PROCESSING)),
            )
            .with_for_update()
        )

    def _store(
        self, work: _Work, chunks: list[Chunk], vectors: list[list[float]], page_count: int | None
    ) -> bool:
        model, dimensions = self.ai.embeddings.model, self.ai.embeddings.dimensions
        with self.sessions() as db:
            document = self._current(db, work)
            if document is None:
                return False
            db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document.id))
            db.execute(
                insert(DocumentChunk),
                [
                    {
                        "workspace_id": document.workspace_id,
                        "document_id": document.id,
                        "chunk_index": chunk.index,
                        "content": chunk.text,
                        "token_count": chunk.token_estimate,
                        "page_number": chunk.page_number,
                        "section": chunk.section,
                        "char_start": chunk.char_start,
                        "char_end": chunk.char_end,
                        "embedding": vector,
                        "embedding_model": model,
                        "embedding_dimensions": dimensions,
                    }
                    for chunk, vector in zip(chunks, vectors, strict=True)
                ],
            )
            document.status = DocumentStatus.INDEXED
            document.error_message = None
            document.page_count = page_count
            document.chunk_count = len(chunks)
            document.embedding_model = f"{model}/{dimensions}"
            document.indexed_at = datetime.now(UTC)
            db.commit()
            return True

    def _finish_failed(self, work: _Work, reason: str) -> None:
        with self.sessions() as db:
            document = self._current(db, work)
            if document is not None:
                # A failed reprocessing must not leave old chunks answering questions.
                db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document.id))
                document.status = DocumentStatus.FAILED
                document.error_message = reason
                document.chunk_count = 0
                document.embedding_model = None
                document.indexed_at = None
                db.commit()

    def _back_to_queue(self, work: _Work) -> None:
        with self.sessions() as db:
            document = self._current(db, work)
            if document is not None:
                document.status = DocumentStatus.QUEUED
                db.commit()


def _provider_reason(error: ProviderError) -> str:
    if error.code == "AI_NOT_CONFIGURED":
        return "The AI service is not configured on this server, so the document could not be indexed."
    return "The AI service could not process this document. Try again later."


def reconcile_documents(db: Session) -> tuple[int, int]:
    """Repair documents left behind by a crash. Returns (requeued, marked failed).

    * ``uploaded`` for a while: the API stopped between storing the file and queueing it. Queue it.
    * ``queued``/``processing`` without a live job: the job died. Mark the document failed, so the
      user can retry instead of waiting forever.
    """
    cutoff = datetime.now(UTC) - STUCK_AFTER
    forgotten = db.scalars(
        select(Document)
        .where(Document.status == DocumentStatus.UPLOADED, Document.updated_at < cutoff)
        .with_for_update(skip_locked=True)
    ).all()
    for document in forgotten:
        enqueue_ingest(db, document)
    result = db.execute(
        text(
            "UPDATE documents d SET status = 'failed', error_message = :reason, updated_at = now() "
            "WHERE d.status IN ('queued', 'processing') AND d.updated_at < :cutoff AND NOT EXISTS ("
            "SELECT 1 FROM jobs j WHERE j.kind = :kind AND j.status IN ('queued', 'running') "
            "AND j.payload->>'document_id' = d.id::text)"
        ),
        {"reason": _GAVE_UP, "cutoff": cutoff, "kind": DOCUMENT_INGEST},
    )
    return len(forgotten), int(getattr(result, "rowcount", 0) or 0)
