"""Typed request/response models for every endpoint (R10: typed OpenAPI)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from mx_knowledge.ingestion.state import is_ready
from mx_knowledge.knowledge_items.service import ChunkView, VersionView
from mx_knowledge.persistence.models import IngestionJob, KnowledgeBase, KnowledgeItem
from mx_knowledge.retrieval.lexical import SearchHit


class KnowledgeBaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=500)
    language: str = Field(min_length=2, max_length=64, default="english")


class KnowledgeBaseRead(BaseModel):
    id: uuid.UUID
    name: str
    language: str
    created_at: datetime

    @classmethod
    def from_orm_model(cls, kb: KnowledgeBase) -> KnowledgeBaseRead:
        return cls(id=kb.id, name=kb.name, language=kb.language, created_at=kb.created_at)


class KnowledgeBasePage(BaseModel):
    items: list[KnowledgeBaseRead]
    limit: int
    offset: int
    total: int


class IngestionRead(BaseModel):
    """One ingestion job as the API presents it (id + observable state, R9)."""

    id: uuid.UUID
    state: str
    content_type: str
    checksum: str
    size_bytes: int
    artifact_id: uuid.UUID | None
    knowledge_item_id: uuid.UUID | None
    error: str | None
    created_at: datetime

    @classmethod
    def from_job(cls, job: IngestionJob) -> IngestionRead:
        return cls(
            id=job.id,
            state=job.state,
            content_type=job.content_type,
            checksum=job.checksum,
            size_bytes=job.size_bytes,
            artifact_id=job.artifact_id,
            knowledge_item_id=job.knowledge_item_id,
            error=job.error,
            created_at=job.created_at,
        )


class JobStateRead(BaseModel):
    id: uuid.UUID
    state: str


class KnowledgeItemRead(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    modality: str
    created_at: datetime

    @classmethod
    def from_orm_model(cls, item: KnowledgeItem) -> KnowledgeItemRead:
        return cls(
            id=item.id, source_id=item.source_id, modality=item.modality, created_at=item.created_at
        )


class KnowledgeItemPage(BaseModel):
    items: list[KnowledgeItemRead]
    limit: int
    offset: int
    total: int


class VersionRead(BaseModel):
    id: uuid.UUID
    knowledge_item_id: uuid.UUID
    normalized_checksum: str
    processing_version: str
    config_hash: str
    ingestion_job_id: uuid.UUID | None
    ingestion_job_state: str | None
    # Derived from the job state (R15's single-valued readiness predicate).
    searchable: bool

    @classmethod
    def from_view(cls, view: VersionView) -> VersionRead:
        return cls(
            id=view.id,
            knowledge_item_id=view.knowledge_item_id,
            normalized_checksum=view.normalized_checksum,
            processing_version=view.processing_version,
            config_hash=view.config_hash,
            ingestion_job_id=view.ingestion_job_id,
            ingestion_job_state=view.ingestion_job_state,
            searchable=is_ready(view.ingestion_job_state),
        )


class VersionPage(BaseModel):
    items: list[VersionRead]
    limit: int
    offset: int
    total: int


class ChunkRead(BaseModel):
    """Chunk content with the source span it is anchored to (R3)."""

    id: uuid.UUID
    content_version_id: uuid.UUID
    knowledge_item_id: uuid.UUID
    text: str
    start_offset: int
    end_offset: int
    native_unit: str | None
    native_start: int | None
    native_end: int | None

    @classmethod
    def from_view(cls, view: ChunkView) -> ChunkRead:
        return cls(
            id=view.id,
            content_version_id=view.content_version_id,
            knowledge_item_id=view.knowledge_item_id,
            text=view.text,
            start_offset=view.start_offset,
            end_offset=view.end_offset,
            native_unit=view.native_unit,
            native_start=view.native_start,
            native_end=view.native_end,
        )


class ChunkPage(BaseModel):
    items: list[ChunkRead]
    limit: int
    offset: int
    total: int


class SearchResult(BaseModel):
    """One ranked hit with its verifiable evidence (R15)."""

    chunk_id: uuid.UUID
    content_version_id: uuid.UUID
    knowledge_item_id: uuid.UUID
    text: str
    start_offset: int
    end_offset: int
    native_unit: str | None
    native_start: int | None
    native_end: int | None
    score: float

    @classmethod
    def from_hit(cls, hit: SearchHit) -> SearchResult:
        return cls(
            chunk_id=hit.chunk_id,
            content_version_id=hit.content_version_id,
            knowledge_item_id=hit.knowledge_item_id,
            text=hit.text,
            start_offset=hit.start_offset,
            end_offset=hit.end_offset,
            native_unit=hit.native_unit,
            native_start=hit.native_start,
            native_end=hit.native_end,
            score=hit.score,
        )


class SearchResponse(BaseModel):
    query: str
    limit: int
    results: list[SearchResult]


class HealthRead(BaseModel):
    status: str


class ErrorDetail(BaseModel):
    """The machine code and human message every failure carries (R10 one shape)."""

    code: str
    message: str


class ErrorEnvelope(BaseModel):
    """``{"error": {"code", "message"}}`` - the single body ``error_response`` renders.

    Declared on every operation's failure responses so a generated client sees the
    shape the API actually returns, not FastAPI's default ``{"detail": ...}``.
    """

    error: ErrorDetail


__all__ = [
    "ChunkPage",
    "ChunkRead",
    "ErrorDetail",
    "ErrorEnvelope",
    "HealthRead",
    "IngestionRead",
    "JobStateRead",
    "KnowledgeBaseCreate",
    "KnowledgeBasePage",
    "KnowledgeBaseRead",
    "KnowledgeItemPage",
    "KnowledgeItemRead",
    "SearchResponse",
    "SearchResult",
    "VersionPage",
    "VersionRead",
]
