"""Ingestion Temporal activities (tasks 2.2/2.3, R3/R5/R6/R7/R8/R9).

The workflow carries only ids/refs; all I/O happens here. Every write is
effectively-once: the ``artifact`` and ``source`` rows converge on
``INSERT … ON CONFLICT``, the version-plus-chunks write is one transaction whose
chunk inserts use the ``(content_version_id, start_offset)`` key so a retried or
duplicate execution re-applies the same rows with no duplicates (R7).

Job state is changed only through compare-and-set transitions
(:func:`mx_knowledge.ingestion.job_transitions.set_job_state`): every state write is
a conditional ``UPDATE … WHERE state IN (legal sources)`` and the caller checks the
row count, so a concurrent cancel or completion is never clobbered and a terminal
job is never resurrected (R8/R9, decision-log 2026-12-09). The creating activity
commits its content **only** in the same transaction that wins the ``processing ->
ready`` flip, so a committed version is always owned by a job that reached ``ready``
- a cancelled job leaves no half-written, permanently-unsearchable version (R8,
R15).

Cancellation is service-authoritative (``IngestionService.cancel_job`` flips the job
``cancelled`` then asks Temporal to cancel); the activities never enter a terminal
state from a cancelled worker, and the ready flip is a compare-and-set so a cancel
always wins. A workflow that fails for any other reason (activity retries exhausted,
a timeout, a deterministic failure) runs the ``finalize_failure`` activity so the job
settles to ``failed`` rather than stranding ``processing`` (R9). Activity failures are
reported to Temporal as content-free :class:`ApplicationError`s so request payload
never reaches workflow history (R7, D3).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy import update as sa_update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from temporalio import activity
from temporalio.exceptions import ApplicationError

from mx_knowledge.ingestion.artifact_registration import register_artifact_from_ref
from mx_knowledge.ingestion.chunking import Chunk, chunk_text
from mx_knowledge.ingestion.job_transitions import set_job_state
from mx_knowledge.ingestion.state import JobState
from mx_knowledge.persistence.db import SessionProvider
from mx_knowledge.persistence.models import (
    ContentChunk,
    ContentVersion,
    IngestionJob,
    KnowledgeBase,
    KnowledgeItem,
    Source,
)
from mx_knowledge.persistence.repository import KnowledgeBaseUnitOfWork
from mx_knowledge.storage.blobstore import BlobRef, BlobStore
from mx_knowledge.workflows.ingestion import NON_RETRYABLE_ERROR_TYPES

# The processing pipeline version stamped on every version this code produces
# (R4). config_hash is derived from the chunking config so a reprocess with new
# settings is a distinct version rather than a collision.
PROCESSING_VERSION = "text-v1"


class JobNotFoundError(RuntimeError):
    """The ingestion job row was not present (a start raced its own commit)."""


class InvalidPayloadError(ValueError):
    """The staged artifact bytes could not be decoded as the ingestion text."""


class CreateLostRace(RuntimeError):
    """The create activity lost its compare-and-set to ``ready``; content rolled back.

    Raised to roll back the version/chunks write when the job had already moved out
    of ``processing`` (cancelled, or completed by a concurrent duplicate), so a
    committed version is never owned by a non-``ready`` job (R8/R15).
    """


@dataclass
class IngestionActivities:
    """The dependency holder the worker registers; methods are Temporal activities."""

    db: SessionProvider
    store: BlobStore
    max_chunk_chars: int
    max_chunk_count: int
    # Test-only seams (default off in production): ``create_reached`` is set when the
    # create activity starts its work, and ``pause_create`` - if provided - is awaited
    # there, so a test can drive a cancellation or a timeout to land inside it.
    create_reached: asyncio.Event | None = None
    pause_create: asyncio.Event | None = None

    @property
    def config_hash(self) -> str:
        raw = f"{PROCESSING_VERSION}|{self.max_chunk_chars}|{self.max_chunk_count}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    async def _mark_failed(
        self, knowledge_base_id: str, ingestion_job_id: str, reason: str
    ) -> None:
        """Settle a failing job by compare-and-set (R8, R9). No-op once terminal."""
        kb = uuid.UUID(knowledge_base_id)
        job_id = uuid.UUID(ingestion_job_id)
        async with self.db.session() as session:
            uow = KnowledgeBaseUnitOfWork.open(session, kb)
            # CAS from queued/processing only, so a concurrent cancel/ready wins.
            await set_job_state(
                uow,
                job_id=job_id,
                from_states=frozenset({JobState.QUEUED, JobState.PROCESSING}),
                to_state=JobState.FAILED,
                error=reason,
            )
            await uow.commit()

    async def _guard(self, knowledge_base_id: str, ingestion_job_id: str, body: Any) -> None:
        """Await the body, settling the job observably before re-raising.

        On an activity failure the job moves to ``failed`` with a short reason (R8/R9)
        and a content-free :class:`ApplicationError` is raised so the payload never
        enters workflow history (R7, D3); the error carries the original type name as
        its ``type`` so the workflow's non-retryable list still matches it. A
        cancellation (a Temporal cancel of the workflow) propagates untouched - the
        service has already recorded ``cancelled`` - and is left for the worker to
        unwind.
        """
        try:
            await body
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            qualname = f"{type(exc).__module__}.{type(exc).__qualname__}"
            with contextlib.suppress(Exception):
                await self._mark_failed(knowledge_base_id, ingestion_job_id, type(exc).__name__)
            # Do not chain the original (its message may carry payload bytes); record
            # only the type name, and preserve retryability via the error type.
            raise ApplicationError(
                type(exc).__name__,
                type=qualname,
                non_retryable=qualname in NON_RETRYABLE_ERROR_TYPES,
            ) from None

    @activity.defn
    async def register_artifact(self, knowledge_base_id: str, ingestion_job_id: str) -> None:
        await self._guard(
            knowledge_base_id, ingestion_job_id, self._register(knowledge_base_id, ingestion_job_id)
        )

    async def _register(self, knowledge_base_id: str, ingestion_job_id: str) -> None:
        kb = uuid.UUID(knowledge_base_id)
        job_id = uuid.UUID(ingestion_job_id)
        async with self.db.session() as session:
            uow = KnowledgeBaseUnitOfWork.open(session, kb)
            job = await uow.get(IngestionJob, job_id)
            if job is None:
                raise JobNotFoundError(f"ingestion job {ingestion_job_id} not found")
            if JobState(job.state) in (JobState.READY, JobState.CANCELLED):
                return  # already settled; idempotent no-op
            # CAS queued/failed -> processing (recovering an ambiguous start, d3). If
            # it does not land the row left every source state (a concurrent cancel or
            # completion won); respect that rather than continue on a stale state.
            await set_job_state(
                uow,
                job_id=job_id,
                from_states=frozenset({JobState.QUEUED, JobState.FAILED}),
                to_state=JobState.PROCESSING,
            )
            await uow.commit()
            job = await uow.get(IngestionJob, job_id)
            if job is None or JobState(job.state) in (JobState.READY, JobState.CANCELLED):
                return  # respect a cancel/completion that raced us
            ref = BlobRef(key=job.storage_key, size_bytes=job.size_bytes)
            artifact = await register_artifact_from_ref(
                uow, self.store, ref=ref, content_type=job.content_type
            )
            # artifact_id is a plain column write; it never touches `state`, so a
            # concurrent cancel's `cancelled` cannot be clobbered here.
            job.artifact_id = artifact.id
            await uow.commit()

    @activity.defn
    async def create_version_and_chunks(
        self, knowledge_base_id: str, ingestion_job_id: str
    ) -> None:
        await self._guard(
            knowledge_base_id,
            ingestion_job_id,
            self._create(knowledge_base_id, ingestion_job_id),
        )

    async def _create(self, knowledge_base_id: str, ingestion_job_id: str) -> None:
        kb = uuid.UUID(knowledge_base_id)
        job_id = uuid.UUID(ingestion_job_id)
        async with self.db.session() as session:
            uow = KnowledgeBaseUnitOfWork.open(session, kb)
            job = await uow.get(IngestionJob, job_id)
            if job is None:
                raise JobNotFoundError(f"ingestion job {ingestion_job_id} not found")
            if JobState(job.state) in (JobState.READY, JobState.CANCELLED):
                return  # idempotent after commit; respect a cancel
            if job.state in (JobState.QUEUED.value, JobState.FAILED.value):
                await set_job_state(
                    uow,
                    job_id=job_id,
                    from_states=frozenset({JobState.QUEUED, JobState.FAILED}),
                    to_state=JobState.PROCESSING,
                )
                await uow.commit()
                job = await uow.get(IngestionJob, job_id)
                if job is None or JobState(job.state) in (JobState.READY, JobState.CANCELLED):
                    return
            if job.artifact_id is None:
                raise AssertionError("create ran before the artifact was registered")

            if self.create_reached is not None:
                self.create_reached.set()
            if self.pause_create is not None:
                await self.pause_create.wait()

            data = await self.store.get(BlobRef(key=job.storage_key, size_bytes=job.size_bytes))
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise InvalidPayloadError(f"artifact {job.checksum} is not valid UTF-8") from exc
            language = await self._base_language(session, kb)

            # Content write + ready flip are ONE transaction; the flip is the commit
            # gate: we roll back the content if it does not land (a lost race), so a
            # committed version is always owned by a job that reached ready.
            source_id = await self._ensure_source(uow, artifact_id=job.artifact_id)
            item_id = await self._ensure_item(uow, source_id=source_id)

            chunks = chunk_text(
                text, max_chunk_chars=self.max_chunk_chars, max_chunks=self.max_chunk_count
            )
            checksum = BlobRef.from_bytes(text.encode()).checksum
            version_id = await self._ensure_version(
                uow, job_id=job.id, item_id=item_id, checksum=checksum
            )
            await self._insert_chunks(uow, version_id=version_id, chunks=chunks, regconfig=language)

            won = await set_job_state(
                uow,
                job_id=job.id,
                from_states=frozenset({JobState.PROCESSING}),
                to_state=JobState.READY,
                knowledge_item_id=item_id,
            )
            if not won:
                # The job left processing (a concurrent cancel, or another job already
                # made this content ready). Roll the content back: never commit a
                # version owned by a non-ready job.
                raise CreateLostRace(
                    f"job {ingestion_job_id} was no longer processing; content rolled back"
                )
            # Adopt the version under this (now-ready) job so a version previously
            # orphaned on a cancelled job becomes searchable (R15).
            await uow.execute_update(
                sa_update(ContentVersion)
                .where(
                    ContentVersion.id == version_id,
                    ContentVersion.knowledge_base_id == uow.scope.knowledge_base_id,
                )
                .values(ingestion_job_id=job.id)
            )
            await uow.commit()

    @activity.defn
    async def finalize_failure(self, knowledge_base_id: str, ingestion_job_id: str) -> None:
        """Settle a job that the workflow gave up on to ``failed`` (R9).

        Runs after the workflow's activity failures exhaust (retries, a timeout, or a
        deterministic error). Compare-and-set only, so it never overwrites a ``ready``
        or ``cancelled`` outcome.
        """
        kb = uuid.UUID(knowledge_base_id)
        job_id = uuid.UUID(ingestion_job_id)
        async with self.db.session() as session:
            uow = KnowledgeBaseUnitOfWork.open(session, kb)
            await set_job_state(
                uow,
                job_id=job_id,
                from_states=frozenset({JobState.QUEUED, JobState.PROCESSING}),
                to_state=JobState.FAILED,
                error="workflow failed",
            )
            await uow.commit()

    async def _base_language(self, session: Any, kb: uuid.UUID) -> str:
        # KnowledgeBase is the base itself (it has no knowledge_base_id column, so it
        # is not routed through the scoped filter); read its language by primary key to
        # set each chunk's regconfig at write time (IN10, d1). Defaults to english.
        result = await session.scalar(select(KnowledgeBase.language).where(KnowledgeBase.id == kb))
        return result or "english"

    async def _ensure_source(
        self, uow: KnowledgeBaseUnitOfWork, *, artifact_id: uuid.UUID
    ) -> uuid.UUID:
        stmt = (
            pg_insert(Source)
            .values(
                id=uuid.uuid4(),
                knowledge_base_id=uow.scope.knowledge_base_id,
                artifact_id=artifact_id,
                origin="direct",
            )
            .on_conflict_do_nothing(index_elements=["knowledge_base_id", "artifact_id"])
        )
        await uow.execute_insert(stmt)
        source = await uow.find(Source, artifact_id=artifact_id)
        if source is None:  # pragma: no cover
            raise AssertionError("source vanished after convergent insert")
        return source.id

    async def _ensure_item(
        self, uow: KnowledgeBaseUnitOfWork, *, source_id: uuid.UUID
    ) -> uuid.UUID:
        # One item per source, converged by the DB unique key (R6/D9).
        stmt = (
            pg_insert(KnowledgeItem)
            .values(
                id=uuid.uuid4(),
                knowledge_base_id=uow.scope.knowledge_base_id,
                source_id=source_id,
                modality="text",
            )
            .on_conflict_do_nothing(index_elements=["knowledge_base_id", "source_id"])
        )
        await uow.execute_insert(stmt)
        item = await uow.find(KnowledgeItem, source_id=source_id)
        if item is None:  # pragma: no cover
            raise AssertionError("item vanished after convergent insert")
        return item.id

    async def _ensure_version(
        self, uow: KnowledgeBaseUnitOfWork, *, job_id: uuid.UUID, item_id: uuid.UUID, checksum: str
    ) -> uuid.UUID:
        stmt = (
            pg_insert(ContentVersion)
            .values(
                id=uuid.uuid4(),
                knowledge_base_id=uow.scope.knowledge_base_id,
                knowledge_item_id=item_id,
                normalized_checksum=checksum,
                processing_version=PROCESSING_VERSION,
                config_hash=self.config_hash,
                ingestion_job_id=job_id,
            )
            .on_conflict_do_nothing(constraint="uq_content_version_item_dedup")
        )
        await uow.execute_insert(stmt)
        version = await uow.find(
            ContentVersion,
            knowledge_item_id=item_id,
            normalized_checksum=checksum,
            processing_version=PROCESSING_VERSION,
            config_hash=self.config_hash,
        )
        if version is None:  # pragma: no cover
            raise AssertionError("version vanished after convergent insert")
        return version.id

    async def _insert_chunks(
        self,
        uow: KnowledgeBaseUnitOfWork,
        *,
        version_id: uuid.UUID,
        chunks: list[Chunk],
        regconfig: str,
    ) -> None:
        for chunk in chunks:
            stmt = (
                pg_insert(ContentChunk)
                .values(
                    id=uuid.uuid4(),
                    knowledge_base_id=uow.scope.knowledge_base_id,
                    content_version_id=version_id,
                    start_offset=chunk.start_offset,
                    end_offset=chunk.end_offset,
                    text=chunk.text,
                    regconfig=regconfig,
                    # R3: native spans are never invented for a text import.
                    native_unit=None,
                    native_start=None,
                    native_end=None,
                )
                .on_conflict_do_nothing(index_elements=["content_version_id", "start_offset"])
            )
            await uow.execute_insert(stmt)


__all__ = [
    "CreateLostRace",
    "IngestionActivities",
    "InvalidPayloadError",
    "JobNotFoundError",
    "PROCESSING_VERSION",
]
