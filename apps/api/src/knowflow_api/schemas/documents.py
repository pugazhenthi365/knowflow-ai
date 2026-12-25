from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from knowflow_api.models import CollectionRole, DocumentStatus

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CollectionCreateIn(_In):
    name: Name
    description: Description | None = None


class CollectionUpdateIn(_In):
    name: Name | None = None
    description: Description | None = None


class CollectionOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    access: Literal["manager", "editor", "viewer"]
    document_count: int
    created_at: datetime


class CollectionMemberIn(_In):
    role: CollectionRole


class CollectionMemberOut(BaseModel):
    user_id: uuid.UUID
    display_name: str
    email: str
    role: CollectionRole


class DocumentOut(BaseModel):
    id: uuid.UUID
    collection_id: uuid.UUID
    collection_name: str
    title: str
    original_filename: str
    content_type: str
    size_bytes: int
    status: DocumentStatus
    error_message: str | None
    page_count: int | None
    chunk_count: int
    uploaded_by: str | None
    created_at: datetime
    indexed_at: datetime | None


class DocumentPage(BaseModel):
    items: list[DocumentOut]
    total: int


class DocumentUpdateIn(_In):
    title: Title | None = None
    collection_id: uuid.UUID | None = None


class PassageOut(BaseModel):
    id: uuid.UUID
    index: int
    page_number: int | None
    section: str | None
    text: str


class PassagePage(BaseModel):
    items: list[PassageOut]
    total: int


class SearchIn(_In):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=1000)]
    mode: Literal["hybrid", "semantic"] = "hybrid"
    limit: int = Field(default=10, ge=1, le=30)
    collection_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)
    document_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)


class SearchHitOut(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    collection_id: uuid.UUID
    page_number: int | None
    section: str | None
    text: str
    # Cosine similarity (1 = same direction); null if the document was indexed by another model.
    similarity: float | None
    # Ordering score: cosine similarity in semantic mode, reciprocal rank fusion in hybrid mode.
    score: float


class SearchOut(BaseModel):
    mode: Literal["hybrid", "semantic"]
    results: list[SearchHitOut]
