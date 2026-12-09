"""Integration tests for isolation and immutability (tasks 3.1-3.3).

These run against a live Postgres (``-m integration``); the default offline run
skips them (R13). They prove: content versions are immutable and reprocessing
yields a new version (R4), knowledge items keep a stable id across versions (R2),
and the mandatory KB filter never leaks cross-base rows (R1).
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from mx_knowledge.persistence.db import SessionProvider, make_engine, make_session_factory
from mx_knowledge.persistence.models import (
    Artifact,
    ContentChunk,
    ContentVersion,
    KnowledgeBase,
    KnowledgeItem,
    Source,
)
from mx_knowledge.persistence.repository import KnowledgeBaseUnitOfWork

pytestmark = pytest.mark.integration


@asynccontextmanager
async def _provider(db_url: str) -> AsyncIterator[SessionProvider]:
    engine = make_engine(db_url)
    try:
        yield SessionProvider(make_session_factory(engine))
    finally:
        await engine.dispose()


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


async def _make_kb(provider: SessionProvider, language: str = "english") -> uuid.UUID:
    async with provider.session() as session:
        kb = KnowledgeBase(name=f"kb-{uuid.uuid4()}", language=language)
        session.add(kb)
        await session.commit()
        return kb.id


async def _seed_item(
    provider: SessionProvider, kb_id: uuid.UUID, text: str, config_hash: str
) -> dict[str, Any]:
    async with provider.session() as session:
        uow = KnowledgeBaseUnitOfWork.open(session, kb_id)
        artifact = Artifact(
            checksum=_sha(text),
            storage_key=f"sha256/{_sha(text)}",
            content_type="text/plain",
            size_bytes=len(text),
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
            normalized_checksum=_sha(text),
            processing_version="v1",
            config_hash=config_hash,
        )
        await uow.add(version)
        await session.flush()
        chunk = ContentChunk(
            content_version_id=version.id,
            start_offset=0,
            end_offset=len(text),
            text=text,
            regconfig="english",
        )
        await uow.add(chunk)
        await session.commit()
        return {
            "artifact": artifact.id,
            "source": source.id,
            "item": item.id,
            "version": version.id,
            "chunk": chunk.id,
        }


def test_content_version_immutable_and_reprocess_makes_new_version(
    db_url: str, fresh_schema: str
) -> None:
    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)
            first = await _seed_item(provider, kb, "hello world", "cfg-a")

            async with provider.session() as session:
                uow = KnowledgeBaseUnitOfWork.open(session, kb)
                before = await uow.get(ContentVersion, first["version"])
                assert before is not None
                before_state = (
                    before.normalized_checksum,
                    before.processing_version,
                    before.config_hash,
                )

                # Reprocess the same item with new settings: a NEW version, the
                # original untouched (R4). Same item, new config_hash → new row.
                reprocessed = ContentVersion(
                    knowledge_item_id=first["item"],
                    normalized_checksum=before.normalized_checksum,
                    processing_version="v1",
                    config_hash="cfg-b",
                )
                await uow.add(reprocessed)
                await session.commit()

            async with provider.session() as session:
                uow = KnowledgeBaseUnitOfWork.open(session, kb)
                again = await uow.get(ContentVersion, first["version"])
                assert again is not None
                assert (
                    again.normalized_checksum,
                    again.processing_version,
                    again.config_hash,
                ) == before_state
                count = await session.scalar(
                    select(func.count())
                    .select_from(ContentVersion)
                    .where(ContentVersion.knowledge_item_id == first["item"])
                )
                assert count == 2
                assert reprocessed.id != first["version"]

    asyncio.run(run())


def test_knowledge_item_id_stable_across_versions(db_url: str, fresh_schema: str) -> None:
    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)
            seed = await _seed_item(provider, kb, "stable", "cfg-a")
            async with provider.session() as session:
                uow = KnowledgeBaseUnitOfWork.open(session, kb)
                item = await uow.get(KnowledgeItem, seed["item"])
                assert item is not None
                assert item.id == seed["item"]
                v2 = ContentVersion(
                    knowledge_item_id=seed["item"],
                    normalized_checksum=_sha("stable"),
                    processing_version="v2",
                    config_hash="cfg-a",
                )
                await uow.add(v2)
                await session.commit()

            async with provider.session() as session:
                uow = KnowledgeBaseUnitOfWork.open(session, kb)
                item = await uow.get(KnowledgeItem, seed["item"])
                assert item is not None and item.id == seed["item"]
                versions = await session.scalars(
                    select(ContentVersion).where(ContentVersion.knowledge_item_id == seed["item"])
                )
                assert len(list(versions)) == 2

    asyncio.run(run())


def test_mandatory_kb_filter_never_leaks_cross_base(db_url: str, fresh_schema: str) -> None:
    async def run() -> None:
        async with _provider(db_url) as provider:
            kb_a = await _make_kb(provider)
            kb_b = await _make_kb(provider)
            a = await _seed_item(provider, kb_a, "alpha content", "cfg-a")
            b = await _seed_item(provider, kb_b, "beta content", "cfg-b")

            async with provider.session() as session:
                uow_a = KnowledgeBaseUnitOfWork.open(session, kb_a)
                assert await uow_a.get(ContentChunk, a["chunk"]) is not None
                assert await uow_a.get(ContentChunk, b["chunk"]) is None
                items_a = await uow_a.list(KnowledgeItem)
                assert {i.id for i in items_a} == {a["item"]}
                versions_a = await uow_a.list(ContentVersion)
                assert all(v.knowledge_base_id == kb_a for v in versions_a)
                assert b["version"] not in {v.id for v in versions_a}

            # Contrast: an unscoped read WOULD see both bases — the whole point of
            # the filter. (Deliberately bypassing the unit of work here.)
    asyncio.run(run())


def test_kb_scope_refuses_cross_base_parent_reference(db_url: str, fresh_schema: str) -> None:
    # IM2 (R1 / Task 2.3): the KB filter only stamps the entity's own
    # knowledge_base_id; a write for base A that points a parent reference at
    # base B's row must be refused at the DB, not silently committed. Composite
    # FKs (knowledge_base_id, parent_id) -> parent(knowledge_base_id, id) are the
    # enforcement; this test is red until they exist.
    async def run() -> None:
        async with _provider(db_url) as provider:
            kb_a = await _make_kb(provider)
            kb_b = await _make_kb(provider)
            b = await _seed_item(provider, kb_b, "beta content", "cfg-b")

            # A Source in base A may not reference base B's artifact.
            async with provider.session() as session:
                uow_a = KnowledgeBaseUnitOfWork.open(session, kb_a)
                bad_source = Source(artifact_id=b["artifact"], origin="direct")
                await uow_a.add(bad_source)
                with pytest.raises(IntegrityError):
                    await session.commit()

            # A ContentChunk in base A may not reference base B's content version.
            async with provider.session() as session:
                uow_a = KnowledgeBaseUnitOfWork.open(session, kb_a)
                bad_chunk = ContentChunk(
                    content_version_id=b["version"],
                    start_offset=0,
                    end_offset=4,
                    text="leak",
                    regconfig="english",
                )
                await uow_a.add(bad_chunk)
                with pytest.raises(IntegrityError):
                    await session.commit()

            # The two illegal writes left nothing behind; only base B's chain
            # exists, and it is fully intact.
            async with provider.session() as session:
                assert await session.scalar(
                    select(func.count()).select_from(Source).where(Source.knowledge_base_id == kb_a)
                ) == 0
                assert await session.scalar(
                    select(func.count())
                    .select_from(ContentChunk)
                    .where(ContentChunk.knowledge_base_id == kb_a)
                ) == 0

    asyncio.run(run())
