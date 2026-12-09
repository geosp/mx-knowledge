"""tsvector-trigger integration test (task 2.2 / D1 / R9 / IM3).

Runs under ``-m integration``. No other test touched ``content_chunk.search_vector``
before this one, so a broken or missing ``BEFORE INSERT`` trigger shipped green.
This proves the trigger populates the vector from the ROW's own ``regconfig``:
two chunks with different regconfigs come back non-null, are matched by a
``plainto_tsquery`` in their own config, and each equals
``to_tsvector(<its regconfig>, text)`` while NOT equal to the other config's
vector — so the config is per-row, not a fixed default.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import text as sa_text
from sqlalchemy.ext.asyncio import AsyncSession

from conftest import _make_kb, _provider
from mx_knowledge.persistence.models import (
    Artifact,
    ContentChunk,
    ContentVersion,
    KnowledgeItem,
    Source,
)
from mx_knowledge.persistence.repository import KnowledgeBaseUnitOfWork
from mx_knowledge.storage.blobstore import BlobRef

pytestmark = pytest.mark.integration

EN_TEXT = "The dogs are running quickly in the park"
ES_TEXT = "Los perros están corriendo rápidamente en el parque"


async def _seed_two_regconfigs(session: AsyncSession, kb_id: uuid.UUID) -> tuple[str, str]:
    """One content version carrying an english and a spanish chunk (offsets differ)."""
    ref = BlobRef.from_bytes(b"seed-for-search-vector")
    uow = KnowledgeBaseUnitOfWork.open(session, kb_id)
    artifact = Artifact(
        checksum=ref.checksum,
        storage_key=ref.key,
        content_type="text/plain",
        size_bytes=ref.size_bytes,
        status="present",
    )
    await uow.add(artifact)
    await session.flush()
    source = Source(artifact_id=artifact.id, origin="direct")
    await uow.add(source)
    await session.flush()
    item = KnowledgeItem(source_id=source.id, modality="text")
    await uow.add(item)
    await session.flush()
    version = ContentVersion(
        knowledge_item_id=item.id,
        normalized_checksum=ref.checksum,
        processing_version="v1",
        config_hash="cfg-a",
    )
    await uow.add(version)
    await session.flush()
    chunk_en = ContentChunk(
        content_version_id=version.id,
        start_offset=0,
        end_offset=len(EN_TEXT),
        text=EN_TEXT,
        regconfig="english",
    )
    await uow.add(chunk_en)
    await session.flush()
    chunk_es = ContentChunk(
        content_version_id=version.id,
        start_offset=len(EN_TEXT),
        end_offset=len(EN_TEXT) + len(ES_TEXT),
        text=ES_TEXT,
        regconfig="spanish",
    )
    await uow.add(chunk_es)
    await session.commit()
    return str(chunk_en.id), str(chunk_es.id)


_PROBE = sa_text(
    """
    SELECT search_vector IS NOT NULL                              AS populated,
           (search_vector @@ plainto_tsquery('english'::regconfig, 'running')) AS match_en,
           (search_vector @@ plainto_tsquery('spanish'::regconfig, 'corriendo')) AS match_es,
           (search_vector = to_tsvector('english'::regconfig, text)) AS equals_en,
           (search_vector = to_tsvector('spanish'::regconfig, text)) AS equals_es
    FROM content_chunk
    WHERE id = CAST(:cid AS uuid)
    """
)


async def _probe_async(session: AsyncSession, chunk_id: str) -> dict[str, object]:
    row = (await session.execute(_PROBE, {"cid": chunk_id})).mappings().one()
    return dict(row)


def test_tsvector_trigger_populates_search_vector_per_row_regconfig(
    db_url: str, fresh_schema: str
) -> None:
    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)
            async with provider.session() as session:
                chunk_en, chunk_es = await _seed_two_regconfigs(session, kb)

            async with provider.session() as session:
                en = await _probe_async(session, chunk_en)
                es = await _probe_async(session, chunk_es)

            # The trigger populated both vectors (never a null slip-through).
            assert en["populated"] is True
            assert es["populated"] is True

            # Each is queryable in its own regconfig for a term in its text.
            assert en["match_en"] is True
            assert es["match_es"] is True

            # Per-row regconfig, not a fixed default: the english chunk equals the
            # english vector and differs from the spanish one; the spanish chunk
            # equals the spanish vector and differs from the english one — so a
            # trigger hard-wired to 'english' would make es["equals_es"] False.
            assert en["equals_en"] is True
            assert en["equals_es"] is False
            assert es["equals_es"] is True
            assert es["equals_en"] is False

    asyncio.run(run())
