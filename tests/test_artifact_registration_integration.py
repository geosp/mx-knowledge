"""Convergent artifact-registration test (task 4.3). Runs under -m integration.

Proves the R5 guarantee: a first attempt that writes the ``pending`` row and is
then interrupted is recovered by a retry that re-puts the same content-addressed
key and reaches ``present`` with exactly one row. The store is the in-memory fake;
only the DB makes it integration.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from sqlalchemy import func, select

from mx_knowledge.ingestion.artifact_registration import register_artifact
from mx_knowledge.persistence.db import SessionProvider, make_engine, make_session_factory
from mx_knowledge.persistence.models import Artifact, KnowledgeBase
from mx_knowledge.persistence.repository import KnowledgeBaseUnitOfWork
from mx_knowledge.storage.memory import InMemoryBlobStore

pytestmark = pytest.mark.integration


@asynccontextmanager
async def _provider(db_url: str) -> AsyncIterator[SessionProvider]:
    engine = make_engine(db_url)
    try:
        yield SessionProvider(make_session_factory(engine))
    finally:
        await engine.dispose()


async def _make_kb(provider: SessionProvider) -> uuid.UUID:
    async with provider.session() as session:
        kb = KnowledgeBase(name=f"kb-{uuid.uuid4()}", language="english")
        session.add(kb)
        await session.commit()
        return kb.id


def test_registration_converges_after_interrupt(db_url: str, fresh_schema: str) -> None:
    data = b"the payload bytes"

    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)

            # Attempt 1 interrupted AFTER the pending row is committed, before
            # present: write the pending row directly to simulate the crash.
            async with provider.session() as session:
                uow = KnowledgeBaseUnitOfWork.open(session, kb)
                pending = Artifact(
                    checksum=hashlib.sha256(data).hexdigest(),
                    storage_key="sha256/" + hashlib.sha256(data).hexdigest(),
                    content_type="text/plain",
                    size_bytes=len(data),
                    status="pending",
                )
                await uow.add(pending)
                await uow.commit()

            # Retry: register_artifact re-puts the same key, finds the pending
            # row, confirms via stat, and marks present — no new row (R5).
            async with provider.session() as session:
                uow = KnowledgeBaseUnitOfWork.open(session, kb)
                store = InMemoryBlobStore()
                art = await register_artifact(uow, store, data=data, content_type="text/plain")
                assert art.status == "present"

            async with provider.session() as session:
                rows = await session.scalars(
                    select(Artifact).where(Artifact.knowledge_base_id == kb)
                )
                artifacts = list(rows)
                assert len(artifacts) == 1
                assert artifacts[0].status == "present"

    asyncio.run(run())


def test_concurrent_same_bytes_registration_converges(db_url: str, fresh_schema: str) -> None:
    # R5/D9/Task 4.3: two concurrent registrations of the SAME bytes in one base
    # must converge to one ``present`` row. The find-then-insert form makes the
    # loser raise a UniqueViolation on uq_artifact_knowledge_base_id_checksum;
    # ON CONFLICT DO NOTHING makes it converge inline.
    data = b"concurrent identical payload"

    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)
            store = InMemoryBlobStore()
            # Make the INSERT race deterministic (asyncio would otherwise let one
            # coroutine commit before the other's find runs): warm both sessions'
            # connections so neither find is delayed by connect setup, then gate
            # each task's first (pre-insert) find on a barrier so both see "no
            # row" before either inserts. Only the first find is gated, so the
            # fixed path's post-insert re-find is not blocked.
            gate = asyncio.Barrier(2)

            async def race() -> Artifact | BaseException:
                async with provider.session() as session:
                    uow = KnowledgeBaseUnitOfWork.open(session, kb)
                    await uow.find(Artifact, checksum="warm-up-no-such-checksum")
                    real_find = uow.find
                    entered = False

                    async def find(*args: object, **kwargs: object) -> Artifact | None:
                        nonlocal entered
                        if not entered:
                            entered = True
                            await gate.wait()
                        return await real_find(*args, **kwargs)

                    uow.find = find  # type: ignore[method-assign]
                    return await register_artifact(uow, store, data=data, content_type="text/plain")

            results = await asyncio.gather(race(), race(), return_exceptions=True)
            for result in results:
                assert isinstance(result, Artifact), f"registration raised {result!r}"
                assert result.status == "present"

            async with provider.session() as session:
                count = await session.scalar(
                    select(func.count())
                    .select_from(Artifact)
                    .where(Artifact.knowledge_base_id == kb)
                )
                assert count == 1

    asyncio.run(run())


def test_registration_marks_present_on_clean_run(db_url: str, fresh_schema: str) -> None:
    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)
            async with provider.session() as session:
                uow = KnowledgeBaseUnitOfWork.open(session, kb)
                store = InMemoryBlobStore()
                art = await register_artifact(
                    uow, store, data=b"fresh bytes", content_type="text/markdown"
                )
                assert art.status == "present"
                stat = await store.stat(await store.put(b"fresh bytes"))
                assert stat.size_bytes == len(b"fresh bytes")

            async with provider.session() as session:
                count = await session.scalar(
                    select(func.count())
                    .select_from(Artifact)
                    .where(Artifact.knowledge_base_id == kb)
                )
                assert count == 1

    asyncio.run(run())
