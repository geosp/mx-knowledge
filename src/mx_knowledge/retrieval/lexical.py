"""Lexical search as ONE concrete ranked-result service (Phase 03 tasks 2.1/2.2, R15/R3/R9, D10).

PostgreSQL full-text search over the ``content_chunk.search_vector`` GIN index,
restricted to chunks whose content version was produced by an ingestion job in
state ``ready`` - the ready join runs through ``content_version.ingestion_job_id``
(the single-valued readiness source, D6/R15), so a partially-ingested item never
appears. Readiness lives on the joined job, and the join - like every predicate -
is knowledge-base scoped (R1).

Matching and ranking use the row's own ``regconfig`` (coalesced to ``english``,
mirroring the insert trigger from migration 0002), because the base's text-search
configuration was copied onto the chunk row at write time (d1).

Ordering is deterministic: ``ts_rank`` descending with a tiebreaker on
``content_chunk.id`` (task 2.1: rank ties must not reorder between calls), and the
result count is bounded by ``limit``. Each hit carries the evidence the slice
promises (R15/R3): chunk text, the owning knowledge-item and content-version ids,
and the source span - native-unit precision only where the import supplied it.

D10: the per-retriever + fusion seam and unweighted RRF arrive with the retrieval
plan when a second retriever exists. Nothing here anticipates fusion: no seam, no
stub, one concrete service.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import bindparam, cast, desc, func, select
from sqlalchemy.dialects.postgresql import REGCONFIG
from sqlalchemy.engine import Result
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import BindParameter
from sqlalchemy.sql.functions import Function

from mx_knowledge.ingestion.state import JobState
from mx_knowledge.persistence.db import SessionProvider
from mx_knowledge.persistence.models import ContentChunk, ContentVersion, IngestionJob
from mx_knowledge.persistence.repository import KnowledgeBaseScope

_READY = JobState.READY.value  # the persisted string; the predicate owner is state.is_ready


def _tsquery(query: BindParameter[Any]) -> Function[Any]:
    """Parse the query with the CHUNK ROW's own regconfig (d1), not the connection's.

    Coalesced to ``english`` exactly like the migration-0002 insert trigger. The
    same parsed query feeds both the ``@@`` match and ``ts_rank`` scoring, so
    ordering and matching can never disagree.
    """
    config = cast(func.coalesce(ContentChunk.regconfig, "english"), REGCONFIG)
    return func.plainto_tsquery(config, query)


@dataclass(frozen=True)
class SearchHit:
    """One ranked result with its verifiable evidence (R15, R3)."""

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


class LexicalSearchService:
    """Concrete full-text ranked search - the only retriever this plan ships (D10)."""

    def __init__(self, db: SessionProvider) -> None:
        self._db = db

    async def search(
        self, *, knowledge_base_id: uuid.UUID | str | None, query: str, limit: int
    ) -> list[SearchHit]:
        """Ranked hits for ``query`` within one base, bounded by ``limit``.

        The mandatory KB scope (R1): a missing base context raises; every joined
        table is filtered to the same base; only ``ready``-owned versions match.
        """
        if limit <= 0:
            raise ValueError("search limit must be positive")
        scope = KnowledgeBaseScope.parse(knowledge_base_id)
        kb = scope.knowledge_base_id
        if not query.strip():
            return []

        async with self._db.session() as session:
            return await self._run(session, kb, query, limit)

    async def _run(
        self, session: AsyncSession, kb: uuid.UUID, query: str, limit: int
    ) -> list[SearchHit]:
        tsquery = _tsquery(bindparam("query", value=query))
        result: Result[Any] = await session.execute(
            select(
                ContentChunk,
                ContentVersion.knowledge_item_id,
                func.ts_rank(ContentChunk.search_vector, tsquery).label("score"),
            )
            .join(
                ContentVersion,
                (ContentVersion.id == ContentChunk.content_version_id)
                & (ContentVersion.knowledge_base_id == kb),
            )
            .join(
                IngestionJob,
                (IngestionJob.id == ContentVersion.ingestion_job_id)
                & (IngestionJob.knowledge_base_id == kb),
            )
            .where(
                ContentChunk.knowledge_base_id == kb,
                IngestionJob.state == _READY,
                # the contains-timestamp operator the search_vector index is for;
                # note the per-row regconfig keeps the tsquery non-constant, so the
                # planner may still seq-scan at this scale (correctness first, index
                # use is the later plan's tuning call).
                ContentChunk.search_vector.bool_op("@@")(tsquery),
            )
            # rank desc, then chunk id ASC so ts_rank ties never reorder (task 2.1)
            .order_by(desc("score"), ContentChunk.id.asc())
            .limit(limit)
        )
        # Result[Any] is the untyped boundary (the select mixes an ORM entity, a
        # scalar and a labelled expression); the three projected columns are read
        # positionally.
        return [self._as_hit(row[0], row[1], row[2]) for row in result]  # type: ignore[misc]

    @staticmethod
    def _as_hit(chunk: ContentChunk, knowledge_item_id: uuid.UUID, score: float) -> SearchHit:
        return SearchHit(
            chunk_id=chunk.id,
            content_version_id=chunk.content_version_id,
            knowledge_item_id=knowledge_item_id,
            text=chunk.text,
            start_offset=chunk.start_offset,
            end_offset=chunk.end_offset,
            native_unit=chunk.native_unit,
            native_start=chunk.native_start,
            native_end=chunk.native_end,
            score=float(score),
        )


__all__ = ["LexicalSearchService", "SearchHit"]
