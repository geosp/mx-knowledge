"""Convergent artifact-registration tests (task 4.3). Run under -m integration.

Prove the R5 guarantee: a first attempt that writes the ``pending`` row and is
then interrupted is recovered by a retry that re-puts the same content-addressed
key and reaches ``present`` with exactly one row; and two concurrent same-bytes
registrations converge inline (IM1) rather than the loser raising a UniqueViolation.
The store is the in-memory fake; only the DB makes these integration.
"""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import func, select

from conftest import _make_kb, _provider
from mx_knowledge.ingestion.artifact_registration import register_artifact
from mx_knowledge.persistence.models import Artifact
from mx_knowledge.persistence.repository import KnowledgeBaseUnitOfWork
from mx_knowledge.storage.blobstore import BlobRef, UnavailableError
from mx_knowledge.storage.memory import InMemoryBlobStore

pytestmark = pytest.mark.integration


def test_put_failure_leaves_no_orphan_artifact_row(db_url: str, fresh_schema: str) -> None:
    # IN5 (R5): the put runs before any DB write, so a store failure leaves no
    # artifact row at all — only the convergent path ever inserts one.
    class _FailingStore(InMemoryBlobStore):
        async def put(self, data: bytes) -> BlobRef:
            raise UnavailableError("store unreachable")

    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)
            async with provider.session() as session:
                uow = KnowledgeBaseUnitOfWork.open(session, kb)
                with pytest.raises(UnavailableError):
                    await register_artifact(
                        uow, _FailingStore(), data=b"never stored", content_type="text/plain"
                    )

            async with provider.session() as session:
                count = await session.scalar(
                    select(func.count())
                    .select_from(Artifact)
                    .where(Artifact.knowledge_base_id == kb)
                )
                assert count == 0

    asyncio.run(run())


def test_registration_converges_after_interrupt(db_url: str, fresh_schema: str) -> None:
    data = b"the payload bytes"
    ref = BlobRef.from_bytes(data)

    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)

            # Attempt 1 interrupted AFTER the pending row is committed, before
            # present: write the pending row directly to simulate the crash.
            async with provider.session() as session:
                uow = KnowledgeBaseUnitOfWork.open(session, kb)
                pending = Artifact(
                    checksum=ref.checksum,
                    storage_key=ref.key,
                    content_type="text/plain",
                    size_bytes=ref.size_bytes,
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
    # ON CONFLICT DO NOTHING makes it converge inline. This test is red on the
    # old find-then-insert code and green on the ON CONFLICT fix, and it forces
    # the two INSERTs to actually overlap rather than relying on event-loop timing.
    data = b"concurrent identical payload"

    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)
            store = InMemoryBlobStore()
            # Two deterministic synchronisation points (asyncio alone lets one
            # coroutine finish before the other starts):
            #  - insert_gate pairs the two execute_insert calls, so both
            #    ``INSERT … ON CONFLICT`` statements are dispatched while neither
            #    has committed → PostgreSQL's block-then-skip concurrency runs.
            #  - find_gate pairs each task's FIRST find. On the fixed code that
            #    sole find is the post-insert re-find; on the pre-fix
            #    find-then-insert code it is the pre-insert read, so both read
            #    "no row" and their INSERTs collide (the regression we catch).
            # Connections are warmed first so neither find/insert is delayed by
            # connect setup, which would otherwise desynchronise the gates.
            insert_gate = asyncio.Barrier(2)
            find_gate = asyncio.Barrier(2)

            async def race() -> Artifact | BaseException:
                async with provider.session() as session:
                    uow = KnowledgeBaseUnitOfWork.open(session, kb)
                    await uow.find(Artifact, checksum="warm-up-no-such-checksum")

                    real_find = uow.find
                    real_insert = uow.execute_insert
                    found_once = False

                    async def find(*args: object, **kwargs: object) -> Artifact | None:
                        nonlocal found_once
                        if not found_once:
                            found_once = True
                            await find_gate.wait()
                        return await real_find(*args, **kwargs)

                    async def execute_insert(stmt: object) -> None:
                        await insert_gate.wait()
                        await real_insert(stmt)

                    uow.find = find  # type: ignore[method-assign]
                    uow.execute_insert = execute_insert  # type: ignore[method-assign]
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
                stat = await store.stat(BlobRef.from_bytes(b"fresh bytes"))
                assert stat.size_bytes == len(b"fresh bytes")

            async with provider.session() as session:
                count = await session.scalar(
                    select(func.count())
                    .select_from(Artifact)
                    .where(Artifact.knowledge_base_id == kb)
                )
                assert count == 1

    asyncio.run(run())
