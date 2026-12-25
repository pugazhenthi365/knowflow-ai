"""Permission-filtered hybrid retrieval.

1. **Vector search**: cosine similarity over vectors from the *current* embedding model only.
2. **Full-text search**: PostgreSQL ``tsvector`` (English), any query word may match, ranked by
   ``ts_rank_cd``. Finds exact terms, names and codes that embeddings blur.
3. **Reciprocal rank fusion**: ``score = sum(1 / (60 + rank))`` over both lists. Only ranks are
   combined, because cosine similarity and ``ts_rank_cd`` are not on comparable scales.
4. **Evidence gate**: a chunk counts as evidence if it is similar enough, or contains most of the
   question's content words.
5. **Deduplication**: near-identical text, and chunks that mostly repeat a better one, are dropped.

Both queries filter by workspace and accessible collections in SQL, so text the caller may not
read never leaves the database, let alone reaches the AI provider.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import Select, Text, case, cast, func, null, select, text
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.orm import Session

from knowflow_api.ai.service import AiService, min_similarity
from knowflow_api.ai.text import content_words, coverage, jaccard
from knowflow_api.core.config import Settings
from knowflow_api.models import Document, DocumentChunk, DocumentStatus
from knowflow_api.services.collections import accessible_collection_ids
from knowflow_api.services.workspaces import WorkspaceContext

RRF_K = 60
LEXICAL_EVIDENCE = 0.6
DUPLICATE_SIMILARITY = 0.85


@dataclass(frozen=True)
class Hit:
    chunk_id: uuid.UUID
    chunk_index: int
    document_id: uuid.UUID
    document_title: str
    collection_id: uuid.UUID
    page_number: int | None
    section: str | None
    content: str
    char_start: int
    char_end: int
    similarity: float | None
    vector_rank: int | None = None
    text_rank: int | None = None
    score: float = 0.0


@dataclass(frozen=True)
class Scope:
    """Optional narrowing by the caller. It can only reduce what permissions allow."""

    collection_ids: Sequence[uuid.UUID] | None = None
    document_ids: Sequence[uuid.UUID] | None = None


class Retriever:
    def __init__(self, db: Session, settings: Settings, ai: AiService, ctx: WorkspaceContext) -> None:
        self.db = db
        self.settings = settings
        self.ai = ai
        self.ctx = ctx

    # ---------------------------------------------------------------- queries
    def _distance(self, vector: list[float]) -> Any:
        dimensions = self.ai.embeddings.dimensions
        return cast(DocumentChunk.embedding, Vector(dimensions)).cosine_distance(vector)

    def _comparable(self) -> Any:
        """Vectors from another model or size live in a different space and are never compared.
        The dimension is a literal so that PostgreSQL can match the partial HNSW index."""
        return (DocumentChunk.embedding_model == self.ai.embeddings.model) & (
            DocumentChunk.embedding_dimensions == text(str(int(self.ai.embeddings.dimensions)))
        )

    def _select(self, similarity: Any, scope: Scope) -> Select[*tuple[Any, ...]]:
        query = (
            select(
                DocumentChunk.id,
                DocumentChunk.chunk_index,
                DocumentChunk.document_id,
                Document.title,
                Document.collection_id,
                DocumentChunk.page_number,
                DocumentChunk.section,
                DocumentChunk.content,
                DocumentChunk.char_start,
                DocumentChunk.char_end,
                similarity,
            )
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(
                DocumentChunk.workspace_id == self.ctx.workspace.id,
                Document.workspace_id == self.ctx.workspace.id,
                Document.status == DocumentStatus.INDEXED,
                Document.collection_id.in_(accessible_collection_ids(self.ctx)),
            )
        )
        if scope.collection_ids is not None:
            query = query.where(Document.collection_id.in_(scope.collection_ids))
        if scope.document_ids is not None:
            query = query.where(Document.id.in_(scope.document_ids))
        return query

    def _hits(self, query: Select[*tuple[Any, ...]]) -> list[Hit]:
        return [Hit(*row) for row in self.db.execute(query).all()]

    def vector_search(self, vector: list[float], limit: int, scope: Scope | None = None) -> list[Hit]:
        distance = self._distance(vector)
        query = self._select((1 - distance).label("similarity"), scope or Scope()).where(self._comparable())
        # HNSW filters after searching, so a caller who can read little of a large index could get
        # too few rows. Look further than needed, and fall back to an exact scan of the readable
        # chunks ("+ 0" keeps the planner off the approximate index) if rows are still missing.
        ef_search = min(max(limit * 4, 100), 1000)
        self.db.execute(text(f"SET LOCAL hnsw.ef_search = {int(ef_search)}"))
        hits = self._hits(query.order_by(distance).limit(limit))
        if len(hits) < limit:
            hits = self._hits(query.order_by(distance + 0, DocumentChunk.id).limit(limit))
        return [replace(h, vector_rank=i, score=h.similarity or 0.0) for i, h in enumerate(hits, 1)]

    def text_search(
        self, question: str, vector: list[float], limit: int, scope: Scope | None = None
    ) -> list[Hit]:
        # plainto_tsquery treats the input purely as words; joining with OR instead of AND lets a
        # natural-language question match without every word being present.
        all_words = cast(func.plainto_tsquery("english", question), Text)
        any_word = cast(func.replace(all_words, "&", "|"), TSQUERY)
        similarity = case((self._comparable(), 1 - self._distance(vector)), else_=None)
        query = (
            self._select(similarity.label("similarity"), scope or Scope())
            .where(DocumentChunk.search_vector.op("@@")(any_word))
            .order_by(func.ts_rank_cd(DocumentChunk.search_vector, any_word, 1).desc(), DocumentChunk.id)
            .limit(limit)
        )
        return [replace(h, text_rank=i) for i, h in enumerate(self._hits(query), 1)]

    # ---------------------------------------------------------------- whole documents
    def overview(self, subject: Sequence[str], recent_documents: Sequence[uuid.UUID]) -> list[Hit]:
        """Opening passages for a question about whole documents, which matches no passage by itself.

        The documents are those whose title contains every word of ``subject``. Without a subject,
        those the last answer was based on, or else the newest ones. One document contributes its
        first passages, several contribute their first passage each."""
        limit = self.settings.retrieval_top_k
        documents = self.db.execute(
            select(Document.id, Document.title)
            .where(
                Document.workspace_id == self.ctx.workspace.id,
                Document.status == DocumentStatus.INDEXED,
                Document.collection_id.in_(accessible_collection_ids(self.ctx)),
            )
            .order_by(Document.created_at.desc(), Document.id)
        ).all()
        if subject:
            chosen = [d.id for d in documents if set(subject) <= set(content_words(d.title))]
        else:
            chosen = [d.id for d in documents if d.id in set(recent_documents)] or [d.id for d in documents]
        chosen = chosen[:limit]
        query = self._select(null(), Scope(document_ids=chosen))
        if len(chosen) > 1:
            query = query.where(DocumentChunk.chunk_index == 0)
        hits = self._hits(query.order_by(DocumentChunk.chunk_index, DocumentChunk.document_id).limit(limit))
        return sorted(hits, key=lambda h: (chosen.index(h.document_id), h.chunk_index))

    # ---------------------------------------------------------------- hybrid
    def hybrid_search(self, question: str, vector: list[float], scope: Scope | None = None) -> list[Hit]:
        """All candidates, best first."""
        limit = self.settings.retrieval_candidates
        return fuse(
            self.vector_search(vector, limit, scope), self.text_search(question, vector, limit, scope)
        )

    def evidence(self, question: str, vector: list[float]) -> list[Hit]:
        """What the assistant may use to answer: relevant, distinct and few."""
        floor = min_similarity(self.settings)
        relevant = [h for h in self.hybrid_search(question, vector) if is_evidence(h, question, floor)]
        return deduplicate(relevant)[: self.settings.retrieval_top_k]


def fuse(vector_hits: Sequence[Hit], text_hits: Sequence[Hit]) -> list[Hit]:
    merged: dict[uuid.UUID, Hit] = {h.chunk_id: h for h in vector_hits}
    for hit in text_hits:
        known = merged.get(hit.chunk_id)
        merged[hit.chunk_id] = replace(known, text_rank=hit.text_rank) if known else hit

    def score(hit: Hit) -> float:
        return sum(1 / (RRF_K + rank) for rank in (hit.vector_rank, hit.text_rank) if rank is not None)

    ranked = [replace(h, score=score(h)) for h in merged.values()]
    return sorted(ranked, key=lambda h: (-h.score, -(h.similarity or 0.0), str(h.chunk_id)))


def is_evidence(hit: Hit, question: str, floor: float) -> bool:
    if hit.similarity is not None and hit.similarity >= floor:
        return True
    return coverage(question, f"{hit.document_title} {hit.section or ''} {hit.content}") >= LEXICAL_EVIDENCE


def _overlap(better: Hit, hit: Hit) -> int:
    """Characters at the start of ``hit`` that repeat the end of ``better`` (checked on the text)."""
    if better.document_id != hit.document_id or not better.char_start <= hit.char_start < better.char_end:
        return 0
    length = better.char_end - hit.char_start
    same = better.content[-length:] == hit.content[:length]
    return min(length, len(hit.content)) if same else 0


def deduplicate(hits: Sequence[Hit]) -> list[Hit]:
    kept: list[Hit] = []
    for hit in hits:
        if any(
            jaccard(hit.content, other.content) >= DUPLICATE_SIMILARITY
            or _overlap(other, hit) > len(hit.content) / 2
            for other in kept
        ):
            continue
        kept.append(hit)
    return kept


def trim_overlap(hit: Hit, earlier: Sequence[Hit]) -> str:
    """The chunk's text without the part an already selected neighbour contains."""
    longest = max((_overlap(other, hit) for other in earlier), default=0)
    return hit.content[longest:].lstrip()
