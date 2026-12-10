"""Knowledge-item / version / chunk browsing service (Phase 03 task 1.1, R1/R3, D7).

Callable without FastAPI (D7). Every operation takes an explicit knowledge-base
context and turns it into a :class:`KnowledgeBaseScope` - the mandatory "KB
filter" (R1, task 1.3) - so no query path can omit the base: lookups run through
the scoped unit of work and every join re-asserts ``knowledge_base_id`` on each
joined table. A row owned by another base therefore reads as missing (not-found
at the API), never as found.

Chunk/version reads project the fields the evidence contract needs (R3): chunk
text, the owning item and version ids, and the source span with native-unit
precision only where the import supplied it.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.engine import Row

from mx_knowledge.persistence.db import SessionProvider
from mx_knowledge.persistence.models import (
    ContentChunk,
    ContentVersion,
    IngestionJob,
    KnowledgeItem,
)
from mx_knowledge.persistence.repository import KnowledgeBaseScope, KnowledgeBaseUnitOfWork


@dataclass(frozen=True)
class VersionView:
    """A content version plus the state of the job that made it searchable (R9/R15)."""

    id: uuid.UUID
    knowledge_item_id: uuid.UUID
    normalized_checksum: str
    processing_version: str
    config_hash: str
    ingestion_job_id: uuid.UUID | None
    ingestion_job_state: str | None


@dataclass(frozen=True)
class ChunkView:
    """A chunk with its owning ids and source span (R3); spans are never invented."""

    id: uuid.UUID
    content_version_id: uuid.UUID
    knowledge_item_id: uuid.UUID
    text: str
    start_offset: int
    end_offset: int
    native_unit: str | None
    native_start: int | None
    native_end: int | None


class KnowledgeItemService:
    def __init__(self, db: SessionProvider) -> None:
        self._db = db

    async def list_items(
        self, *, knowledge_base_id: uuid.UUID | str | None, limit: int, offset: int
    ) -> tuple[list[KnowledgeItem], int]:
        """One page of the base's items (stable order) and the base's item total."""
        scope = KnowledgeBaseScope.parse(knowledge_base_id)
        async with self._db.session() as session:
            rows = list(
                await session.scalars(
                    select(KnowledgeItem)
                    .where(KnowledgeItem.knowledge_base_id == scope.knowledge_base_id)
                    .order_by(KnowledgeItem.created_at, KnowledgeItem.id)
                    .limit(limit)
                    .offset(offset)
                )
            )
            total = await session.scalar(
                select(func.count())
                .select_from(KnowledgeItem)
                .where(KnowledgeItem.knowledge_base_id == scope.knowledge_base_id)
            )
            return rows, int(total or 0)

    async def get_item(
        self, *, knowledge_base_id: uuid.UUID | str | None, item_id: uuid.UUID
    ) -> KnowledgeItem | None:
        scope = KnowledgeBaseScope.parse(knowledge_base_id)
        async with self._db.session() as session:
            uow = KnowledgeBaseUnitOfWork.open(session, scope.knowledge_base_id)
            return await uow.get(KnowledgeItem, item_id)

    async def list_versions(
        self,
        *,
        knowledge_base_id: uuid.UUID | str | None,
        item_id: uuid.UUID,
        limit: int,
        offset: int,
    ) -> tuple[list[VersionView], int] | None:
        """One page of the item's versions and the total, or ``None`` if no such item.

        Each version carries the state of the ingestion job recorded on it
        (``ingestion_job_id``), which is the single-valued readiness predicate the
        API surfaces as ``searchable`` (R9/R15).
        """
        scope = KnowledgeBaseScope.parse(knowledge_base_id)
        async with self._db.session() as session:
            uow = KnowledgeBaseUnitOfWork.open(session, scope.knowledge_base_id)
            if await uow.get(KnowledgeItem, item_id) is None:
                return None
            total = await session.scalar(
                select(func.count())
                .select_from(ContentVersion)
                .where(
                    ContentVersion.knowledge_base_id == scope.knowledge_base_id,
                    ContentVersion.knowledge_item_id == item_id,
                )
            )
            rows = list(
                await session.execute(
                    select(ContentVersion, IngestionJob.state)
                    .outerjoin(
                        IngestionJob,
                        (IngestionJob.id == ContentVersion.ingestion_job_id)
                        & (IngestionJob.knowledge_base_id == scope.knowledge_base_id),
                    )
                    .where(
                        ContentVersion.knowledge_base_id == scope.knowledge_base_id,
                        ContentVersion.knowledge_item_id == item_id,
                    )
                    .order_by(ContentVersion.created_at, ContentVersion.id)
                    .limit(limit)
                    .offset(offset)
                )
            )
            return (
                [
                    VersionView(
                        id=row[0].id,
                        knowledge_item_id=row[0].knowledge_item_id,
                        normalized_checksum=row[0].normalized_checksum,
                        processing_version=row[0].processing_version,
                        config_hash=row[0].config_hash,
                        ingestion_job_id=row[0].ingestion_job_id,
                        ingestion_job_state=row[1],
                    )
                    for row in rows
                ],
                int(total or 0),
            )

    async def get_version(
        self, *, knowledge_base_id: uuid.UUID | str | None, version_id: uuid.UUID
    ) -> ContentVersion | None:
        """One content version in this base, or ``None``. A standalone browse primitive (D7)."""
        scope = KnowledgeBaseScope.parse(knowledge_base_id)
        async with self._db.session() as session:
            uow = KnowledgeBaseUnitOfWork.open(session, scope.knowledge_base_id)
            return await uow.get(ContentVersion, version_id)

    async def list_chunks(
        self,
        *,
        knowledge_base_id: uuid.UUID | str | None,
        item_id: uuid.UUID,
        version_id: uuid.UUID,
        limit: int,
        offset: int,
    ) -> tuple[list[ChunkView], int] | None:
        """One page of ``version_id``'s chunks and the total, or ``None``.

        The version must belong to this base AND to ``item_id`` (D7): this ownership
        rule is a service invariant, so a caller on any entry point enforces the same
        parent relationship as the HTTP route rather than relying on it being checked
        in a handler.
        """
        scope = KnowledgeBaseScope.parse(knowledge_base_id)
        async with self._db.session() as session:
            uow = KnowledgeBaseUnitOfWork.open(session, scope.knowledge_base_id)
            version = await uow.get(ContentVersion, version_id)
            if version is None or version.knowledge_item_id != item_id:
                return None
            total = await session.scalar(
                select(func.count())
                .select_from(ContentChunk)
                .where(
                    ContentChunk.knowledge_base_id == scope.knowledge_base_id,
                    ContentChunk.content_version_id == version_id,
                )
            )
            rows = list(
                await session.execute(
                    self._chunk_select(
                        scope,
                        ContentChunk.content_version_id == version_id,
                        limit=limit,
                        offset=offset,
                    )
                )
            )
            return [self._as_view(row) for row in rows], int(total or 0)

    async def get_chunk(
        self, *, knowledge_base_id: uuid.UUID | str | None, chunk_id: uuid.UUID
    ) -> ChunkView | None:
        """One chunk with its owning ids and source span, or ``None`` if not in this base."""
        scope = KnowledgeBaseScope.parse(knowledge_base_id)
        async with self._db.session() as session:
            row = (
                await session.execute(
                    self._chunk_select(scope, ContentChunk.id == chunk_id, limit=1, offset=0)
                )
            ).first()
            return self._as_view(row) if row is not None else None

    @staticmethod
    def _chunk_select(
        scope: KnowledgeBaseScope, clause: ColumnElement[Any], *, limit: int, offset: int
    ) -> Any:
        # The version join is itself KB-scoped (R1): a chunk may never project a
        # knowledge_item_id from a version in another base (the composite FKs make
        # that impossible at the DB; the filter keeps the query honest too).
        return (
            select(ContentChunk, ContentVersion.knowledge_item_id)
            .join(
                ContentVersion,
                (ContentVersion.id == ContentChunk.content_version_id)
                & (ContentVersion.knowledge_base_id == scope.knowledge_base_id),
            )
            .where(
                ContentChunk.knowledge_base_id == scope.knowledge_base_id,
                clause,
            )
            .order_by(ContentChunk.start_offset, ContentChunk.id)
            .limit(limit)
            .offset(offset)
        )

    @staticmethod
    def _as_view(row: Row[ContentChunk, uuid.UUID]) -> ChunkView:
        chunk, item_id = row
        return ChunkView(
            id=chunk.id,
            content_version_id=chunk.content_version_id,
            knowledge_item_id=item_id,
            text=chunk.text,
            start_offset=chunk.start_offset,
            end_offset=chunk.end_offset,
            native_unit=chunk.native_unit,
            native_start=chunk.native_start,
            native_end=chunk.native_end,
        )


__all__ = ["ChunkView", "KnowledgeItemService", "VersionView"]
