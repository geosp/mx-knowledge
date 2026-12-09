"""End-to-end durable-ingestion tests (tasks 2.1-2.4, 3.1, 3.2, 4.1).

These run the real spine - service + Temporal worker + activities - in the
time-skipping test server against Postgres and the in-memory object store. They
prove the spine's guarantees together: durable, idempotent, observable ingestion with
no generative LLM (R6/R7/R8/R9/R11), and they are what the CI job's Temporal test
server exists to run.
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import func, select, text
from temporalio.client import WorkflowFailureError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from conftest import _make_kb, _provider
from mx_knowledge.activities.ingestion import IngestionActivities
from mx_knowledge.config import IngestionSettings
from mx_knowledge.ingestion.service import (
    IngestionService,
    InvalidIdempotencyKeyError,
    StartFailedError,
)
from mx_knowledge.persistence.db import SessionProvider
from mx_knowledge.persistence.models import (
    Artifact,
    ContentChunk,
    ContentVersion,
    IngestionJob,
    KnowledgeItem,
    Source,
)
from mx_knowledge.persistence.repository import KnowledgeBaseUnitOfWork
from mx_knowledge.storage.memory import InMemoryBlobStore
from mx_knowledge.workers.ingestion_worker import WORKFLOWS, make_activities

pytestmark = pytest.mark.integration


@dataclass
class _Ctx:
    service: IngestionService
    provider: SessionProvider
    store: InMemoryBlobStore
    client: Any


def _default_activities(provider: SessionProvider, store: InMemoryBlobStore) -> IngestionActivities:
    return make_activities(provider, store, IngestionSettings())


@contextlib.asynccontextmanager
async def _spine(
    db_url: str,
    build_activities: Callable[
        [SessionProvider, InMemoryBlobStore], IngestionActivities
    ] = _default_activities,
) -> AsyncIterator[_Ctx]:
    async with _provider(db_url) as provider:
        store = InMemoryBlobStore()
        env = await WorkflowEnvironment.start_time_skipping()
        try:
            activities = build_activities(provider, store)
            queue = f"test-{uuid.uuid4()}"
            worker = Worker(
                env.client,
                task_queue=queue,
                workflows=WORKFLOWS,
                activities=[activities.register_artifact, activities.create_version_and_chunks],
            )
            async with worker:
                service = IngestionService(
                    db=provider, store=store, client=env.client, task_queue=queue
                )
                yield _Ctx(service=service, provider=provider, store=store, client=env.client)
        finally:
            await env.shutdown()


async def _await_workflow(client: Any, workflow_id: str) -> None:
    await client.get_workflow_handle(workflow_id).result()


async def _counts(provider: SessionProvider, kb: uuid.UUID) -> dict[str, int]:
    async with provider.session() as session:
        out: dict[str, int] = {}
        for model in (Artifact, Source, KnowledgeItem, ContentVersion, ContentChunk):
            out[model.__tablename__] = int(
                await session.scalar(
                    select(func.count()).select_from(model).where(model.knowledge_base_id == kb)
                )
                or 0
            )
        return out


async def _job_state(provider: SessionProvider, kb: uuid.UUID, key: str) -> str:
    async with provider.session() as session:
        uow = KnowledgeBaseUnitOfWork.open(session, kb)
        job = await uow.find(IngestionJob, idempotency_key=key)
        assert job is not None
        return job.state


def test_end_to_end_text_ingestion_is_durable_searchable_and_llm_free(
    db_url: str, fresh_schema: str
) -> None:
    payload = "# Title\n\nQuantum entanglement persists across distance.\n\nMore body text."

    async def run() -> None:
        async with _spine(db_url) as ctx:
            kb = await _make_kb(ctx.provider, language="english")
            await ctx.service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="e2e-1",
                data=payload.encode(),
                content_type="text/markdown",
            )
            await _await_workflow(ctx.client, "e2e-1")

            state = await _job_state(ctx.provider, kb, "e2e-1")
            assert state == "ready"
            counts = await _counts(ctx.provider, kb)
            assert counts["artifact"] == 1
            assert counts["source"] == 1
            assert counts["knowledge_item"] == 1
            assert counts["content_version"] == 1
            assert counts["content_chunk"] >= 1

            async with ctx.provider.session() as session:
                # The version records its creating job (R15 single-valued readiness).
                ver_job = await session.scalar(
                    select(ContentVersion.ingestion_job_id).where(
                        ContentVersion.knowledge_base_id == kb
                    )
                )
                assert ver_job is not None
                # FTS: a term from the text matches a chunk once the job is ready.
                hits = await session.scalar(
                    select(func.count())
                    .select_from(ContentChunk)
                    .where(ContentChunk.knowledge_base_id == kb)
                    .where(
                        text("search_vector @@ plainto_tsquery('english', :q)").bindparams(
                            q="entanglement"
                        )
                    )
                )
                assert hits >= 1
                # Provenance: chunk offsets are exact spans of the normalized text.
                rows = await session.scalars(
                    select(ContentChunk).where(ContentChunk.knowledge_base_id == kb)
                )
                chunks = list(rows)
                assert (
                    "".join(c.text for c in sorted(chunks, key=lambda c: c.start_offset)) == payload
                )

    asyncio.run(run())


def test_duplicate_submission_makes_one_artifact_and_one_item(
    db_url: str, fresh_schema: str
) -> None:
    payload = b"identical bytes for dedup"

    async def run() -> None:
        async with _spine(db_url) as ctx:
            kb = await _make_kb(ctx.provider)
            # Two submissions of the SAME content under two different idempotency keys.
            await ctx.service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="d1",
                data=payload,
                content_type="text/plain",
            )
            await ctx.service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="d2",
                data=payload,
                content_type="text/plain",
            )
            await _await_workflow(ctx.client, "d1")
            await _await_workflow(ctx.client, "d2")

            counts = await _counts(ctx.provider, kb)
            assert counts["artifact"] == 1  # one artifact (unique kb,checksum)
            assert counts["source"] == 1  # one source (unique kb,artifact)
            assert counts["knowledge_item"] == 1  # one knowledge item
            assert counts["content_version"] == 1  # version dedup, not a reprocess

    asyncio.run(run())


def test_workflow_history_stays_under_the_64kib_cap(db_url: str, fresh_schema: str) -> None:
    # A payload far larger than 64 KiB: the workflow carries only ids/refs, so its
    # history must stay tiny no matter the payload size (guard for D3/R7).
    payload = ("large content line\n" * 6000).encode()  # > 100 KiB

    async def run() -> None:
        async with _spine(db_url) as ctx:
            kb = await _make_kb(ctx.provider)
            await ctx.service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="hist-1",
                data=payload,
                content_type="text/plain",
            )
            handle = ctx.client.get_workflow_handle("hist-1")
            await handle.result()
            history = await handle.fetch_history()
            total = sum(len(e.SerializeToString()) for e in history.events)
            assert total < 64 * 1024, f"workflow history {total} bytes exceeds the 64 KiB cap"

    asyncio.run(run())


def test_duplicate_chunk_execution_after_commit_adds_no_duplicates(
    db_url: str, fresh_schema: str
) -> None:
    payload = b"one two three four five six seven eight nine ten"

    async def run() -> None:
        async with _spine(db_url) as ctx:
            kb = await _make_kb(ctx.provider)
            await ctx.service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="dupc-1",
                data=payload,
                content_type="text/plain",
            )
            await _await_workflow(ctx.client, "dupc-1")
            before = await _counts(ctx.provider, kb)

            # Force a duplicate execution of the create activity on a committed
            # version by rewinding the job to processing and re-running the activity.
            async with ctx.provider.session() as session:
                uow = KnowledgeBaseUnitOfWork.open(session, kb)
                job = await uow.find(IngestionJob, idempotency_key="dupc-1")
                assert job is not None
                job.state = "processing"
                await uow.commit()

            activities = _default_activities(ctx.provider, ctx.store)
            await activities.create_version_and_chunks(str(kb), str(job.id))

            after = await _counts(ctx.provider, kb)
            assert after["content_chunk"] == before["content_chunk"]  # idempotent (R7)
            assert after["content_version"] == before["content_version"]

    asyncio.run(run())


def test_cancellation_reaches_cancelled_and_keeps_committed_rows(
    db_url: str, fresh_schema: str
) -> None:
    async def run() -> None:
        seams: dict[str, asyncio.Event] = {}

        def build(provider: SessionProvider, store: InMemoryBlobStore) -> IngestionActivities:
            reached = asyncio.Event()
            pause = asyncio.Event()
            seams["reached"], seams["pause"] = reached, pause
            return IngestionActivities(
                db=provider,
                store=store,
                max_chunk_chars=4000,
                max_chunk_count=20000,
                create_reached=reached,
                pause_create=pause,
            )

        async with _spine(db_url, build_activities=build) as ctx:
            kb = await _make_kb(ctx.provider)
            await ctx.service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="cancel-1",
                data=b"will be cancelled mid-create",
                content_type="text/plain",
            )
            # Wait until the register activity has committed (artifact present) and
            # the create activity is blocked, then cancel through the service.
            await asyncio.wait_for(seams["reached"].wait(), timeout=10)
            handle = ctx.client.get_workflow_handle("cancel-1")
            state = await ctx.service.cancel_job(
                knowledge_base_id=str(kb), idempotency_key="cancel-1"
            )
            assert state == "cancelled"
            with pytest.raises(WorkflowFailureError):
                await handle.result()

            assert await _job_state(ctx.provider, kb, "cancel-1") == "cancelled"
            counts = await _counts(ctx.provider, kb)
            assert counts["artifact"] == 1  # committed-but-not-ready stays queryable
            assert counts["content_version"] == 0  # never made it to a version

    asyncio.run(run())


def test_start_failure_marks_failed_then_retry_reattempts(db_url: str, fresh_schema: str) -> None:
    class _FailingClient:
        def __init__(self) -> None:
            self.calls = 0

        async def start_workflow(self, *args: object, **kwargs: object) -> None:
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("temporal unavailable")

    async def run() -> None:
        async with _provider(db_url) as provider:
            store = InMemoryBlobStore()
            client = _FailingClient()
            service = IngestionService(
                db=provider,
                store=store,
                client=client,
                task_queue="unused",  # type: ignore[arg-type]
            )
            kb = await _make_kb(provider)
            with pytest.raises(StartFailedError):
                await service.stage_and_start(
                    knowledge_base_id=str(kb),
                    idempotency_key="fail-1",
                    data=b"never ingested",
                    content_type="text/plain",
                )
            # Start failed: job failed, only an unreferenced blob (no artifact row, R5).
            assert await _job_state(provider, kb, "fail-1") == "failed"
            async with provider.session() as session:
                artifacts = await session.scalar(
                    select(func.count())
                    .select_from(Artifact)
                    .where(Artifact.knowledge_base_id == kb)
                )
                assert artifacts == 0
            # A same-key retry of the failed row re-attempts the start.
            await service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="fail-1",
                data=b"never ingested",
                content_type="text/plain",
            )
            assert client.calls == 2

    asyncio.run(run())


def test_duplicate_idempotency_key_returns_existing_job(db_url: str, fresh_schema: str) -> None:
    async def run() -> None:
        async with _provider(db_url) as provider:
            store = InMemoryBlobStore()
            client = _NoopClient()
            service = IngestionService(
                db=provider,
                store=store,
                client=client,
                task_queue="q",  # type: ignore[arg-type]
            )
            kb = await _make_kb(provider)
            first = await service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="dup-key",
                data=b"body",
                content_type="text/plain",
            )
            second = await service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="dup-key",
                data=b"body",
                content_type="text/plain",
            )
            assert first.job_id == second.job_id  # the loser gets the existing job back
            async with provider.session() as session:
                jobs = await session.scalar(
                    select(func.count())
                    .select_from(IngestionJob)
                    .where(IngestionJob.knowledge_base_id == kb)
                )
                assert jobs == 1  # no second job row

    asyncio.run(run())


class _NoopClient:
    def __init__(self) -> None:
        self.calls = 0

    async def start_workflow(self, *args: object, **kwargs: object) -> None:
        self.calls += 1


def test_idempotency_key_length_is_validated(db_url: str, fresh_schema: str) -> None:
    async def run() -> None:
        async with _provider(db_url) as provider:
            store = InMemoryBlobStore()
            service = IngestionService(
                db=provider,
                store=store,
                client=_NoopClient(),
                task_queue="q",  # type: ignore[arg-type]
            )
            kb = await _make_kb(provider)
            with pytest.raises(InvalidIdempotencyKeyError):
                await service.stage_and_start(
                    knowledge_base_id=str(kb),
                    idempotency_key="",
                    data=b"x",
                    content_type="text/plain",
                )

    asyncio.run(run())
