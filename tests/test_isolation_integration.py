"""Integration tests for isolation and immutability (tasks 3.1-3.3).

These run against a live Postgres (``-m integration``); the default offline run
skips them (R13). They prove: content versions are immutable and reprocessing
yields a new version (R4), knowledge items keep a stable id across versions (R2),
and the mandatory KB filter never leaks cross-base rows (R1) — including a
cross-base parent reference, which the composite FKs refuse at the DB (IM2).
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from conftest import _make_kb, _provider, _seed_item, _sha
from mx_knowledge.persistence.models import ContentChunk, ContentVersion, KnowledgeItem, Source
from mx_knowledge.persistence.repository import KnowledgeBaseUnitOfWork

pytestmark = pytest.mark.integration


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
                    normalized_checksum=_sha(b"stable"),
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
            # the filter. (Deliberately bypassing the unit of work here.) This is
            # the mutation guard: if the filter were removed the assertions above
            # would fail, and this contrast proves the rows really are present.
            async with provider.session() as session:
                all_items = list(await session.scalars(select(KnowledgeItem)))
                assert {a["item"], b["item"]} <= {i.id for i in all_items}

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

            # A KnowledgeItem in base A may not reference base B's source.
            async with provider.session() as session:
                uow_a = KnowledgeBaseUnitOfWork.open(session, kb_a)
                bad_item = KnowledgeItem(source_id=b["source"], modality="text")
                await uow_a.add(bad_item)
                with pytest.raises(IntegrityError):
                    await session.commit()

            # A ContentVersion in base A may not reference base B's knowledge item.
            async with provider.session() as session:
                uow_a = KnowledgeBaseUnitOfWork.open(session, kb_a)
                bad_version = ContentVersion(
                    knowledge_item_id=b["item"],
                    normalized_checksum="deadbeef",
                    processing_version="v1",
                    config_hash="cfg-x",
                )
                await uow_a.add(bad_version)
                with pytest.raises(IntegrityError):
                    await session.commit()

            # All four illegal parent writes left nothing behind; only base B's
            # chain exists, and it is fully intact.
            async with provider.session() as session:
                for model in (Source, KnowledgeItem, ContentVersion, ContentChunk):
                    count = await session.scalar(
                        select(func.count())
                        .select_from(model)
                        .where(model.knowledge_base_id == kb_a)
                    )
                    assert count == 0, f"{model.__tablename__} leaked into base A"

    asyncio.run(run())


def test_nonexistent_base_reads_are_empty_and_leak_nothing(db_url: str, fresh_schema: str) -> None:
    # IN4 (R1): a request naming a base that does not exist returns nothing and
    # never surfaces another base's rows.
    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)
            seed = await _seed_item(provider, kb, "secret content", "cfg-a")

            missing = uuid.uuid4()  # a base that was never created
            async with provider.session() as session:
                uow = KnowledgeBaseUnitOfWork.open(session, missing)
                assert await uow.get(ContentChunk, seed["chunk"]) is None
                assert await uow.get(KnowledgeItem, seed["item"]) is None
                assert await uow.list(KnowledgeItem) == []
                assert await uow.list(ContentChunk) == []

    asyncio.run(run())
