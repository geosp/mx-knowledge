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
from sqlalchemy import update as sa_update
from temporalio.client import WorkflowFailureError
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker

from conftest import _make_kb, _provider
from mx_knowledge.activities.ingestion import IngestionActivities
from mx_knowledge.config import IngestionSettings
from mx_knowledge.ingestion.contract import (
    ReservedProviderError,
    UnsupportedContentType,
)
from mx_knowledge.ingestion.service import (
    IdempotencyKeyConflictError,
    IngestionService,
    InvalidIdempotencyKeyError,
    StartFailedError,
    workflow_id,
)
from mx_knowledge.persistence.db import SessionProvider
from mx_knowledge.persistence.models import (
    Artifact,
    ContentChunk,
    ContentVersion,
    IngestionJob,
    KnowledgeItem,
)
from mx_knowledge.persistence.repository import KnowledgeBaseUnitOfWork
from mx_knowledge.storage.blobstore import UnavailableError
from mx_knowledge.storage.memory import InMemoryBlobStore
from mx_knowledge.workers.ingestion_worker import WORKFLOWS, make_activities
from mx_knowledge.workflows.ingestion import IngestionWorkflow

pytestmark = pytest.mark.integration

_MAX_ATTEMPTS = 20


@dataclass
class _Ctx:
    service: IngestionService
    provider: SessionProvider
    store: InMemoryBlobStore
    client: Any


def _default_activities(provider: SessionProvider, store: InMemoryBlobStore) -> IngestionActivities:
    return make_activities(provider, store, IngestionSettings())


def _activity_defs(activities: IngestionActivities) -> list[Any]:
    return [
        activities.register_artifact,
        activities.create_version_and_chunks,
        activities.finalize_failure,
    ]


@contextlib.asynccontextmanager
async def _spine(
    db_url: str,
    build_activities: Callable[
        [SessionProvider, InMemoryBlobStore], IngestionActivities
    ] = _default_activities,
    accepted_content_types: list[str] | None = None,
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
                activities=_activity_defs(activities),
            )
            async with worker:
                service = IngestionService(
                    db=provider,
                    store=store,
                    client=env.client,
                    task_queue=queue,
                    accepted_content_types=accepted_content_types,
                )
                yield _Ctx(service=service, provider=provider, store=store, client=env.client)
        finally:
            await env.shutdown()


async def _await_workflow(client: Any, kb: uuid.UUID, key: str) -> None:
    await client.get_workflow_handle(workflow_id(kb, key)).result()


async def _counts(provider: SessionProvider, kb: uuid.UUID) -> dict[str, int]:
    async with provider.session() as session:
        out: dict[str, int] = {}
        for model in (Artifact, ContentChunk, ContentVersion, KnowledgeItem):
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


async def _job_error(provider: SessionProvider, kb: uuid.UUID, key: str) -> str | None:
    async with provider.session() as session:
        uow = KnowledgeBaseUnitOfWork.open(session, kb)
        job = await uow.find(IngestionJob, idempotency_key=key)
        assert job is not None
        return job.error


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
            await _await_workflow(ctx.client, kb, "e2e-1")

            state = await _job_state(ctx.provider, kb, "e2e-1")
            assert state == "ready"
            counts = await _counts(ctx.provider, kb)
            assert counts["artifact"] == 1
            assert counts["knowledge_item"] == 1
            assert counts["content_version"] == 1
            assert counts["content_chunk"] >= 1

            async with ctx.provider.session() as session:
                # R15: the version records its creating job, and that job is ready.
                ver = await session.scalars(
                    select(ContentVersion.ingestion_job_id).where(
                        ContentVersion.knowledge_base_id == kb
                    )
                )
                owner = next(iter(ver), None)
                assert owner is not None
                owner_state = await session.scalar(
                    select(IngestionJob.state).where(IngestionJob.id == owner)
                )
                assert owner_state == "ready"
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
                rows = await session.scalars(
                    select(ContentChunk).where(ContentChunk.knowledge_base_id == kb)
                )
                chunks = list(rows)
                # Offsets exact + R3: no native-unit precision is invented for text.
                assert (
                    "".join(c.text for c in sorted(chunks, key=lambda c: c.start_offset)) == payload
                )
                assert all(
                    c.native_unit is None and c.native_start is None and c.native_end is None
                    for c in chunks
                )

    asyncio.run(run())


def test_duplicate_submission_makes_one_artifact_and_one_item(
    db_url: str, fresh_schema: str
) -> None:
    payload = b"identical bytes for dedup"

    async def run() -> None:
        async with _spine(db_url) as ctx:
            kb = await _make_kb(ctx.provider)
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
            # Run both concurrently to force the INSERT … ON CONFLICT overlap (M14/R6).
            await asyncio.gather(
                _await_workflow(ctx.client, kb, "d1"),
                _await_workflow(ctx.client, kb, "d2"),
            )
            counts = await _counts(ctx.provider, kb)
            assert counts["artifact"] == 1
            assert counts["knowledge_item"] == 1
            assert counts["content_version"] == 1
            assert await _job_state(ctx.provider, kb, "d1") == "ready"
            assert await _job_state(ctx.provider, kb, "d2") == "ready"

    asyncio.run(run())


def test_committed_but_cancelled_version_is_never_owned_by_the_cancelled_job(
    db_url: str, fresh_schema: str
) -> None:
    # M3: a cancel mid-create must leave NO committed version owned by a cancelled
    # job, and a later same-content re-import must make the content searchable.
    payload = b"content cancelled then re-imported"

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
                idempotency_key="A",
                data=payload,
                content_type="text/plain",
            )
            await asyncio.wait_for(seams["reached"].wait(), timeout=10)
            state = await ctx.service.cancel_job(knowledge_base_id=str(kb), idempotency_key="A")
            assert state == "cancelled"
            seams["pause"].set()  # let the blocked create unwind
            with pytest.raises(WorkflowFailureError):
                await ctx.client.get_workflow_handle(workflow_id(kb, "A")).result()
            assert await _job_state(ctx.provider, kb, "A") == "cancelled"
            # No version is owned by the cancelled job (content rolled back / never made).
            counts = await _counts(ctx.provider, kb)
            assert counts["content_version"] == 0

            # Re-import the SAME content under a new key: now it is ready + searchable.
            await ctx.service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="B",
                data=payload,
                content_type="text/plain",
            )
            await _await_workflow(ctx.client, kb, "B")
            assert await _job_state(ctx.provider, kb, "B") == "ready"
            async with ctx.provider.session() as session:
                ver_owner = await session.scalar(
                    select(ContentVersion.ingestion_job_id).where(
                        ContentVersion.knowledge_base_id == kb
                    )
                )
                owner_state = await session.scalar(
                    select(IngestionJob.state).where(IngestionJob.id == ver_owner)
                )
                assert owner_state == "ready"

    asyncio.run(run())


def test_workflow_history_stays_under_the_64kib_cap(db_url: str, fresh_schema: str) -> None:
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
            handle = ctx.client.get_workflow_handle(workflow_id(kb, "hist-1"))
            await handle.result()
            history = await handle.fetch_history()
            total = sum(len(e.SerializeToString()) for e in history.events)
            assert total < 64 * 1024, f"workflow history {total} bytes exceeds the 64 KiB cap"

    asyncio.run(run())


def test_activity_failure_message_carries_no_payload(db_url: str, fresh_schema: str) -> None:
    # M6/R7/D3: an activity failure reaches Temporal as a content-free
    # ApplicationError - a store error whose message embeds bytes must never leak
    # them into workflow history - while still preserving the retryable error type.
    class _SentinelStore(InMemoryBlobStore):
        async def stat(self, ref: Any) -> Any:
            raise UnavailableError("store stat boom SENTINEL-must-not-reach-history")

    async def run() -> None:
        async with _provider(db_url) as provider:
            store = _SentinelStore()
            service = IngestionService(
                db=provider,
                store=store,
                client=_NoopClient(),
                task_queue="q",  # type: ignore[arg-type]
            )
            kb = await _make_kb(provider)
            outcome = await service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="scrub-1",
                data=b"payload whose bytes must stay out of history",
                content_type="text/plain",
            )
            activities = _default_activities(provider, store)
            with pytest.raises(ApplicationError) as excinfo:
                await activities.register_artifact(str(kb), str(outcome.job_id))
            err = excinfo.value
            assert "SENTINEL" not in str(err)
            assert "payload whose bytes" not in str(err)
            # The retryable type is preserved for the workflow's non-retryable list.
            assert err.type == "mx_knowledge.storage.blobstore.UnavailableError"
            assert err.non_retryable is False

    asyncio.run(run())


def test_single_retriable_activity_error_leaves_job_processing(
    db_url: str, fresh_schema: str
) -> None:
    # M-A/R9: a single RETRIABLE activity error must not flip the observable job to
    # `failed`. A transient store `stat` failure during register leaves the job
    # `processing` (register's CAS committed) with no stale `error`; only a terminal
    # workflow failure (finalize_failure) settles `failed`, so a job that will succeed
    # on retry never misreports failure nor strands a reason on an eventual `ready`.
    class _FlakyStatStore(InMemoryBlobStore):
        def __init__(self) -> None:
            super().__init__()
            self.stat_calls = 0

        async def stat(self, ref: Any) -> Any:
            self.stat_calls += 1
            if self.stat_calls == 1:
                raise UnavailableError("stat transient")
            return await super().stat(ref)

    async def run() -> None:
        async with _provider(db_url) as provider:
            store = _FlakyStatStore()
            service = IngestionService(
                db=provider,
                store=store,
                client=_NoopClient(),
                task_queue="q",  # type: ignore[arg-type]
            )
            kb = await _make_kb(provider)
            outcome = await service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="retriable-1",
                data=b"single retriable error content",
                content_type="text/plain",
            )
            activities = _default_activities(provider, store)
            with pytest.raises(ApplicationError) as excinfo:
                await activities.register_artifact(str(kb), str(outcome.job_id))
            err = excinfo.value
            assert err.non_retryable is False  # a transient store error is retriable
            assert await _job_state(provider, kb, "retriable-1") == "processing"
            assert await _job_error(provider, kb, "retriable-1") is None

    asyncio.run(run())


def test_history_replay_is_deterministic(db_url: str, fresh_schema: str) -> None:
    # M7/R7/D8: a committed history replays without non-determinism (no now/random).
    payload = b"deterministic replay probe\nsecond line\n"

    async def run() -> None:
        async with _spine(db_url) as ctx:
            kb = await _make_kb(ctx.provider)
            await ctx.service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="replay-1",
                data=payload,
                content_type="text/plain",
            )
            handle = ctx.client.get_workflow_handle(workflow_id(kb, "replay-1"))
            await handle.result()
            history = await handle.fetch_history()

        replayer = Replayer(workflows=[IngestionWorkflow])
        await replayer.replay_workflow(history)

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
            await _await_workflow(ctx.client, kb, "dupc-1")
            before = await _counts(ctx.provider, kb)

            async with ctx.provider.session() as session:
                uow = KnowledgeBaseUnitOfWork.open(session, kb)
                job = await uow.find(IngestionJob, idempotency_key="dupc-1")
                assert job is not None
                await session.execute(
                    __import__("sqlalchemy")
                    .update(IngestionJob)
                    .where(IngestionJob.id == job.id)
                    .values(state="processing")
                )
                await uow.commit()
                job_id = job.id

            activities = _default_activities(ctx.provider, ctx.store)
            await activities.create_version_and_chunks(str(kb), str(job_id))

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
            await asyncio.wait_for(seams["reached"].wait(), timeout=10)
            handle = ctx.client.get_workflow_handle(workflow_id(kb, "cancel-1"))
            state = await ctx.service.cancel_job(
                knowledge_base_id=str(kb), idempotency_key="cancel-1"
            )
            assert state == "cancelled"
            seams["pause"].set()
            with pytest.raises(WorkflowFailureError):
                await handle.result()

            assert await _job_state(ctx.provider, kb, "cancel-1") == "cancelled"
            counts = await _counts(ctx.provider, kb)
            assert counts["artifact"] == 1  # committed-but-not-ready stays queryable
            assert counts["content_version"] == 0

    asyncio.run(run())


def test_cancel_during_failed_retry_registration_settles_cancelled(
    db_url: str, fresh_schema: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # P02-R3-M1: a same-key retry re-attempts a `failed` row, and the retried run's
    # register commits `processing` via its CAS. A cancel whose row read happened
    # BEFORE that commit must still settle the job: the cancellation CAS is
    # evaluated against the committed row - never the stale pre-read - so it wins
    # from `processing`, and the Temporal cancel still interrupts the retried run.
    # Pre-fix this stranded the job: the pre-read said `failed`, the DB transition
    # was skipped, and the fired Temporal cancel left `processing` with no run and
    # no finalizer (CancelledError never runs finalize_failure).
    class _FirstStartFailingClient(_NoopClient):
        def __init__(self) -> None:
            super().__init__()
            self.start_calls = 0

        async def start_workflow(self, *args: object, **kwargs: object) -> None:
            self.start_calls += 1
            if self.start_calls == 1:
                raise RuntimeError("temporal unavailable")

    async def run() -> None:
        async with _provider(db_url) as provider:
            client = _FirstStartFailingClient()
            service = IngestionService(
                db=provider,
                store=InMemoryBlobStore(),
                client=client,  # type: ignore[arg-type]
                task_queue="q",  # type: ignore[arg-type]
            )
            kb = await _make_kb(provider)
            with pytest.raises(StartFailedError):
                await service.stage_and_start(
                    knowledge_base_id=str(kb),
                    idempotency_key="mretry",
                    data=b"failed then retried then cancelled",
                    content_type="text/plain",
                )
            assert await _job_state(provider, kb, "mretry") == "failed"

            # Interleave: the retry's register CAS commits `processing` after the
            # cancel path read the row, between that read and its own CAS.
            real_find = KnowledgeBaseUnitOfWork.find
            interleaved = False

            async def find_then_retry_wins(self: Any, model: Any, **filters: Any) -> Any:
                nonlocal interleaved
                row = await real_find(self, model, **filters)
                if not interleaved and row is not None:
                    interleaved = True
                    async with provider.session() as sesh:
                        await sesh.execute(
                            sa_update(IngestionJob)
                            .where(IngestionJob.id == row.id)
                            .values(state="processing")
                        )
                        await sesh.commit()
                return row

            monkeypatch.setattr(KnowledgeBaseUnitOfWork, "find", find_then_retry_wins)
            state = await service.cancel_job(knowledge_base_id=str(kb), idempotency_key="mretry")
            monkeypatch.undo()

            assert state == "cancelled"
            assert await _job_state(provider, kb, "mretry") == "cancelled"  # settled, not stranded
            assert client.cancels == 1  # and the retried run is interrupted too

    asyncio.run(run())


def test_cancel_losing_the_ready_race_reports_the_committed_state(
    db_url: str, fresh_schema: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # P02-R3-M2: the activity can commit its content and flip `processing -> ready`
    # between the cancel path's row read and its compare-and-set. The CAS then
    # matches zero rows - and SQLAlchemy's evaluate synchronization has rewritten
    # the identity-mapped entity to the `cancelled` it tried to write - so the
    # response must come from a fresh read of the committed row, and no Temporal
    # cancel may be sent for a run this call did not settle.
    async def run() -> None:
        async with _provider(db_url) as provider:
            client = _NoopClient()
            service = IngestionService(
                db=provider,
                store=InMemoryBlobStore(),
                client=client,  # type: ignore[arg-type]
                task_queue="q",  # type: ignore[arg-type]
            )
            kb = await _make_kb(provider)
            outcome = await service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="mready",
                data=b"completes under a racing cancel",
                content_type="text/plain",
            )
            # The run reached processing (register's CAS committed it).
            async with provider.session() as sesh:
                await sesh.execute(
                    sa_update(IngestionJob)
                    .where(IngestionJob.id == outcome.job_id)
                    .values(state="processing")
                )
                await sesh.commit()

            real_find = KnowledgeBaseUnitOfWork.find
            raced = False

            async def find_then_completion_wins(self: Any, model: Any, **filters: Any) -> Any:
                nonlocal raced
                row = await real_find(self, model, **filters)
                if not raced and row is not None:
                    raced = True
                    async with provider.session() as sesh:
                        await sesh.execute(
                            sa_update(IngestionJob)
                            .where(IngestionJob.id == row.id)
                            .values(state="ready")
                        )
                        await sesh.commit()
                return row

            monkeypatch.setattr(KnowledgeBaseUnitOfWork, "find", find_then_completion_wins)
            reported = await service.cancel_job(knowledge_base_id=str(kb), idempotency_key="mready")
            monkeypatch.undo()

            assert reported == "ready"  # the committed truth, not the zero-row CAS's lie
            assert await _job_state(provider, kb, "mready") == "ready"  # never overwritten
            assert client.cancels == 0  # a settled run is not interrupted

    asyncio.run(run())


def test_cancel_between_content_inserts_and_ready_flip_rolls_the_content_back(
    db_url: str, fresh_schema: str
) -> None:
    # P02-N13: the cancel/re-import test can pass by cancelling BEFORE any content
    # write, so it never proves the commit gate. This test pauses create AFTER the
    # version/chunk inserts (uncommitted) and commits a cancellation there, so
    # create must reach its zero-row ready CAS: CreateLostRace rolls the inserts
    # back and the stored state stays `cancelled` - no version is ever committed
    # under a cancelled job (R8/R15).
    payload = b"content inserted then rolled back"

    async def run() -> None:
        async with _provider(db_url) as provider:
            store = InMemoryBlobStore()
            client = _NoopClient()
            service = IngestionService(
                db=provider,
                store=store,
                client=client,  # type: ignore[arg-type]
                task_queue="q",  # type: ignore[arg-type]
            )
            kb = await _make_kb(provider)
            outcome = await service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="mflip",
                data=payload,
                content_type="text/plain",
            )
            written = asyncio.Event()
            hold_flip = asyncio.Event()
            activities = IngestionActivities(
                db=provider,
                store=store,
                max_chunk_chars=4000,
                max_chunk_count=20000,
                content_written=written,
                pause_before_flip=hold_flip,
            )
            await activities.register_artifact(str(kb), str(outcome.job_id))

            create = asyncio.create_task(
                activities.create_version_and_chunks(str(kb), str(outcome.job_id))
            )
            await asyncio.wait_for(written.wait(), timeout=10)
            # The cancellation commits while create's content inserts are in flight.
            reported = await service.cancel_job(knowledge_base_id=str(kb), idempotency_key="mflip")
            assert reported == "cancelled"
            assert client.cancels == 1
            hold_flip.set()  # let create reach its ready CAS

            with pytest.raises(ApplicationError) as excinfo:
                await create
            assert excinfo.value.type == "mx_knowledge.activities.ingestion.CreateLostRace"

            # The zero-row flip rolled the transaction back: no committed content,
            # and the cancellation survives untouched.
            assert await _job_state(provider, kb, "mflip") == "cancelled"
            counts = await _counts(provider, kb)
            assert counts["content_version"] == 0
            assert counts["content_chunk"] == 0
            assert counts["artifact"] == 1  # the separately committed artifact stays

    asyncio.run(run())


def test_processing_state_is_observable(db_url: str, fresh_schema: str) -> None:
    # M15/R9: a live job reports `processing` between the register and ready stages.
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
                idempotency_key="proc-1",
                data=b"observe processing here",
                content_type="text/plain",
            )
            await asyncio.wait_for(seams["reached"].wait(), timeout=10)
            assert await _job_state(ctx.provider, kb, "proc-1") == "processing"
            seams["pause"].set()
            await _await_workflow(ctx.client, kb, "proc-1")
            assert await _job_state(ctx.provider, kb, "proc-1") == "ready"

    asyncio.run(run())


def test_finalize_settles_a_processing_job_to_failed(db_url: str, fresh_schema: str) -> None:
    # M9/R9: when the workflow gives up on a job (retries exhausted / a timeout), the
    # finalize activity settles a `processing` job to `failed` - it is never stranded.
    # The end-to-end workflow-failure path is exercised by the over-cap test; this
    # pins the settle activity directly and deterministically.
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
            outcome = await service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="fin-1",
                data=b"worker died mid-flight",
                content_type="text/plain",
            )
            # Simulate a job that reached processing then whose worker was lost.
            async with provider.session() as session:
                await session.execute(
                    sa_update(IngestionJob)
                    .where(IngestionJob.id == outcome.job_id)
                    .values(state="processing")
                )
                await session.commit()

            activities = _default_activities(provider, store)
            await activities.finalize_failure(str(kb), str(outcome.job_id))

            assert await _job_state(provider, kb, "fin-1") == "failed"
            assert (await _counts(provider, kb))["content_version"] == 0

    asyncio.run(run())


def test_over_cap_import_fails_without_partial_version(db_url: str, fresh_schema: str) -> None:
    # M17/R16: exceeding the chunk cap fails the job with no partial version.
    def build(provider: SessionProvider, store: InMemoryBlobStore) -> IngestionActivities:
        return IngestionActivities(db=provider, store=store, max_chunk_chars=8, max_chunk_count=2)

    async def run() -> None:
        async with _spine(db_url, build_activities=build) as ctx:
            kb = await _make_kb(ctx.provider)
            payload = ("aa bb cc dd ee ff\n" * 20).encode()
            await ctx.service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="cap-1",
                data=payload,
                content_type="text/plain",
            )
            handle = ctx.client.get_workflow_handle(workflow_id(kb, "cap-1"))
            with pytest.raises(WorkflowFailureError):
                await asyncio.wait_for(handle.result(), timeout=120)
            assert await _job_state(ctx.provider, kb, "cap-1") == "failed"
            assert (await _counts(ctx.provider, kb))["content_version"] == 0

    asyncio.run(run())


def test_store_stat_failure_converges_on_retry(db_url: str, fresh_schema: str) -> None:
    # M16/R5: a transient store `stat` failure in the production register path
    # converges on retry to one present artifact (the job is not lost).
    payload = b"transient stat failure content"

    class _FlakyStore(InMemoryBlobStore):
        def __init__(self) -> None:
            super().__init__()
            self.stat_calls = 0

        async def stat(self, ref: Any) -> Any:
            self.stat_calls += 1
            if self.stat_calls == 1:
                raise UnavailableError("stat transient")
            return await super().stat(ref)

    async def run() -> None:
        async with _provider(db_url) as provider:
            store = _FlakyStore()
            env = await WorkflowEnvironment.start_time_skipping()
            try:
                activities = IngestionActivities(
                    db=provider, store=store, max_chunk_chars=4000, max_chunk_count=20000
                )
                queue = f"test-{uuid.uuid4()}"
                worker = Worker(
                    env.client,
                    task_queue=queue,
                    workflows=WORKFLOWS,
                    activities=_activity_defs(activities),
                )
                async with worker:
                    service = IngestionService(
                        db=provider, store=store, client=env.client, task_queue=queue
                    )
                    kb = await _make_kb(provider)
                    await service.stage_and_start(
                        knowledge_base_id=str(kb),
                        idempotency_key="flaky-1",
                        data=payload,
                        content_type="text/plain",
                    )
                    await service._client.get_workflow_handle(workflow_id(kb, "flaky-1")).result()
                    assert await _job_state(provider, kb, "flaky-1") == "ready"
                    # M-A: a recovered job must not carry a stale failure reason.
                    assert await _job_error(provider, kb, "flaky-1") is None
                    counts = await _counts(provider, kb)
                    assert counts["artifact"] == 1  # converged, single present row
            finally:
                await env.shutdown()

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
            assert await _job_state(provider, kb, "fail-1") == "failed"
            async with provider.session() as session:
                artifacts = await session.scalar(
                    select(func.count())
                    .select_from(Artifact)
                    .where(Artifact.knowledge_base_id == kb)
                )
                assert artifacts == 0
            await service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="fail-1",
                data=b"never ingested",
                content_type="text/plain",
            )
            assert client.calls == 2  # same-key retry of a failed row re-attempts

    asyncio.run(run())


def test_register_recovers_a_failed_row_to_processing(db_url: str, fresh_schema: str) -> None:
    # C4-6/S4-1 (R8/D3/notes-d3): the FIRST activity recovers a lost or failed start
    # by compare-and-setting `failed -> processing`. Drive it on a genuinely `failed`
    # row at the activity boundary - previously the recovery was exercised only in the
    # state-machine unit and via a simulated raw UPDATE, never through the register
    # activity's own CAS.
    class _StartFailsOnce:
        async def start_workflow(self, *args: object, **kwargs: object) -> None:
            raise RuntimeError("start lost")

    async def run() -> None:
        async with _provider(db_url) as provider:
            store = InMemoryBlobStore()
            service = IngestionService(
                db=provider,
                store=store,
                client=_StartFailsOnce(),  # type: ignore[arg-type]
                task_queue="q",  # type: ignore[arg-type]
            )
            kb = await _make_kb(provider)
            with pytest.raises(StartFailedError) as excinfo:
                await service.stage_and_start(
                    knowledge_base_id=str(kb),
                    idempotency_key="recover",
                    data=b"recovered by the first activity",
                    content_type="text/plain",
                )
            assert await _job_state(provider, kb, "recover") == "failed"

            activities = _default_activities(provider, store)
            await activities.register_artifact(str(kb), str(excinfo.value.job_id))

            # The activity's CAS moved the real failed row, and the staged artifact
            # (put before the lost start) registered against it.
            assert await _job_state(provider, kb, "recover") == "processing"
            assert (await _counts(provider, kb))["artifact"] == 1

    asyncio.run(run())


def test_transient_put_failure_marks_failed_and_retry_reattempts(
    db_url: str, fresh_schema: str
) -> None:
    # M-B/R5/R8/D3: a transient `store.put` failure during stage-and-start is treated
    # like a start error - the still-`queued` job is marked `failed` and StartFailedError
    # is raised - so a same-key retry re-attempts the put rather than stranding a
    # `queued` row with no blob and no workflow.
    class _FlakyPutStore(InMemoryBlobStore):
        def __init__(self) -> None:
            super().__init__()
            self.put_calls = 0

        async def put(self, data: bytes) -> Any:
            self.put_calls += 1
            if self.put_calls == 1:
                raise UnavailableError("put transient")
            return await super().put(data)

    async def run() -> None:
        async with _provider(db_url) as provider:
            store = _FlakyPutStore()
            client = _NoopClient()
            service = IngestionService(
                db=provider,
                store=store,
                client=client,
                task_queue="q",  # type: ignore[arg-type]
            )
            kb = await _make_kb(provider)
            with pytest.raises(StartFailedError):
                await service.stage_and_start(
                    knowledge_base_id=str(kb),
                    idempotency_key="putfail-1",
                    data=b"content staged on retry",
                    content_type="text/plain",
                )
            assert await _job_state(provider, kb, "putfail-1") == "failed"
            assert store.put_calls == 1
            # Same-key retry re-attempts: put succeeds on attempt 2 and the workflow starts.
            second = await service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="putfail-1",
                data=b"content staged on retry",
                content_type="text/plain",
            )
            assert second.started is True
            assert store.put_calls == 2
            assert client.calls == 1  # launched on the retry, not the failed first call

    asyncio.run(run())


def test_stale_queued_claim_is_resurrected_by_same_key_retry(
    db_url: str, fresh_schema: str
) -> None:
    # F-1/R8/D3: a crash-before-start `queued` row (older than the staleness window)
    # is resurrected by a same-key retry that re-attempts the start.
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
                idempotency_key="orphan",
                data=b"crashed before start",
                content_type="text/plain",
            )
            assert first.started is True
            assert client.calls == 1
            # Backdate the row past STALE_START_WINDOW to simulate a lost start.
            async with provider.session() as session:
                await session.execute(
                    text(
                        "UPDATE ingestion_job SET created_at = now() - interval '10 minutes' "
                        "WHERE id = :id"
                    ).bindparams(id=first.job_id)
                )
                await session.commit()
            second = await service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="orphan",
                data=b"crashed before start",
                content_type="text/plain",
            )
            assert second.started is True  # the stale claim was resurrected
            assert client.calls == 2

    asyncio.run(run())


def test_duplicate_idempotency_key_returns_existing_job_without_restarting(
    db_url: str, fresh_schema: str
) -> None:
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
            assert first.job_id == second.job_id
            assert first.started is True
            assert second.started is False  # loser never re-starts (M2)
            assert client.calls == 1  # the loser did not re-put/re-start
            async with provider.session() as session:
                jobs = await session.scalar(
                    select(func.count())
                    .select_from(IngestionJob)
                    .where(IngestionJob.knowledge_base_id == kb)
                )
                assert jobs == 1

    asyncio.run(run())


def test_same_key_different_bytes_is_refused(db_url: str, fresh_schema: str) -> None:
    # F2: a same-key re-submission carrying different content is refused, and the
    # second submission stages nothing (no silent wrong-content ingestion).
    class _CountingStore(InMemoryBlobStore):
        def __init__(self) -> None:
            super().__init__()
            self.puts = 0

        async def put(self, data: bytes) -> Any:
            self.puts += 1
            return await super().put(data)

    async def run() -> None:
        async with _provider(db_url) as provider:
            store = _CountingStore()
            service = IngestionService(
                db=provider,
                store=store,
                client=_NoopClient(),
                task_queue="q",  # type: ignore[arg-type]
            )
            kb = await _make_kb(provider)
            await service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="ck",
                data=b"first content",
                content_type="text/plain",
            )
            with pytest.raises(IdempotencyKeyConflictError):
                await service.stage_and_start(
                    knowledge_base_id=str(kb),
                    idempotency_key="ck",
                    data=b"different content",
                    content_type="text/plain",
                )
            assert store.puts == 1  # the second submission staged no bytes

    asyncio.run(run())


def test_reserved_content_type_creates_no_job(db_url: str, fresh_schema: str) -> None:
    # M5/D5/R7: a reserved media type refuses at the edge before any side effect.
    async def run() -> None:
        async with _provider(db_url) as provider:
            service = IngestionService(
                db=provider,
                store=InMemoryBlobStore(),
                client=_NoopClient(),
                task_queue="q",  # type: ignore[arg-type]
            )
            kb = await _make_kb(provider)
            with pytest.raises(ReservedProviderError):
                await service.stage_and_start(
                    knowledge_base_id=str(kb),
                    idempotency_key="rsv",
                    data=b"%PDF-1.4 fake",
                    content_type="application/pdf",
                )
            assert (await _job_count(provider, kb)) == 0

    asyncio.run(run())


def test_unknown_and_narrowed_content_types_are_refused(db_url: str, fresh_schema: str) -> None:
    # M5: an unknown media type is refused; narrowing the accepted text types makes a
    # now-unaccepted text type refused too.
    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)
            plain = IngestionService(
                db=provider,
                store=InMemoryBlobStore(),
                client=_NoopClient(),
                task_queue="q",  # type: ignore[arg-type]
            )
            with pytest.raises(UnsupportedContentType):
                await plain.stage_and_start(
                    knowledge_base_id=str(kb),
                    idempotency_key="unk",
                    data=b"{}",
                    content_type="application/json",
                )
            narrow = IngestionService(
                db=provider,
                store=InMemoryBlobStore(),
                client=_NoopClient(),
                task_queue="q",
                accepted_content_types=["text/plain"],  # type: ignore[arg-type]
            )
            with pytest.raises(UnsupportedContentType):
                await narrow.stage_and_start(
                    knowledge_base_id=str(kb),
                    idempotency_key="narrow",
                    data=b"# md",
                    content_type="text/markdown",
                )
            assert (await _job_count(provider, kb)) == 0

    asyncio.run(run())


def test_same_key_across_bases_does_not_collide(db_url: str, fresh_schema: str) -> None:
    # M4: the same per-base idempotency key in two bases is namespaced into distinct
    # workflow ids, so each base ingests independently.
    payload = b"same key different bases"

    async def run() -> None:
        async with _spine(db_url) as ctx:
            kb_a = await _make_kb(ctx.provider)
            kb_b = await _make_kb(ctx.provider)
            for kb in (kb_a, kb_b):
                await ctx.service.stage_and_start(
                    knowledge_base_id=str(kb),
                    idempotency_key="shared",
                    data=payload,
                    content_type="text/plain",
                )
            await asyncio.gather(
                _await_workflow(ctx.client, kb_a, "shared"),
                _await_workflow(ctx.client, kb_b, "shared"),
            )
            assert await _job_state(ctx.provider, kb_a, "shared") == "ready"
            assert await _job_state(ctx.provider, kb_b, "shared") == "ready"
            assert (await _counts(ctx.provider, kb_a))["knowledge_item"] == 1
            assert (await _counts(ctx.provider, kb_b))["knowledge_item"] == 1

    asyncio.run(run())


def test_idempotency_key_length_is_validated(db_url: str, fresh_schema: str) -> None:
    # D3/M4: the namespaced workflow id (base + key) must fit Temporal's 1000 chars.
    async def run() -> None:
        async with _provider(db_url) as provider:
            service = IngestionService(
                db=provider,
                store=InMemoryBlobStore(),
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
            # 963-char key + "36-char-uuid:" = exactly 1000 -> accepted.
            await service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="k" * 963,
                data=b"x",
                content_type="text/plain",
            )
            # one char over -> refused.
            with pytest.raises(InvalidIdempotencyKeyError):
                await service.stage_and_start(
                    knowledge_base_id=str(kb),
                    idempotency_key="k" * 964,
                    data=b"x",
                    content_type="text/plain",
                )

    asyncio.run(run())


class _NoopClient:
    """Counts starts; a workflow handle's ``cancel`` is counted (P02-R3-M1/M2)."""

    def __init__(self) -> None:
        self.calls = 0
        self.cancels = 0

    async def start_workflow(self, *args: object, **kwargs: object) -> None:
        self.calls += 1

    def get_workflow_handle(self, wid: str) -> _NoopClient:
        return self

    async def cancel(self) -> None:
        self.cancels += 1


async def _job_count(provider: SessionProvider, kb: uuid.UUID) -> int:
    async with provider.session() as session:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(IngestionJob)
                .where(IngestionJob.knowledge_base_id == kb)
            )
            or 0
        )
