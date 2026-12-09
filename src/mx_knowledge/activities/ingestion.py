"""Ingestion Temporal activities (tasks 2.2/2.3, R3/R5/R6/R7/R8/R9).

The workflow carries only ids/refs; all I/O happens here. Every write is
effectively-once: the ``artifact`` and ``source`` rows converge on
``INSERT … ON CONFLICT``, the version-plus-chunks write is one transaction whose
chunk inserts use the ``(content_version_id, start_offset)`` key so a retried or
duplicate execution re-applies the same rows with no duplicates (R7). The job's
state is transitioned through the state machine (R9): the register activity moves
``queued``/``failed`` -> ``processing``, and the version activity moves
``processing`` -> ``ready`` in the same transaction that commits the content.

Cancellation is service-authoritative: ``IngestionService.cancel_job`` flips the job
to ``cancelled`` before asking Temporal to cancel the workflow, so a cancel that lands
mid-activity settles the job observably without compensation (R8). The activities
never *enter* a terminal state from a cancelled worker: the ``-> ready`` transition is
a conditional ``UPDATE ... WHERE state = 'processing'`` (and the register/failure
writes are likewise guarded), so a concurrent cancel wins and an in-flight activity
cannot overwrite ``cancelled`` or resurrect a ``ready`` job. Rows the activity already
committed stay committed; reconciling them is a later ops concern, mirroring the
deferred orphan-``queued`` reconciler (notes.md#d3).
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

from mx_knowledge.ingestion.artifact_registration import register_artifact_from_ref
from mx_knowledge.ingestion.chunking import Chunk, chunk_text
from mx_knowledge.ingestion.state import InvalidTransition, JobState, transition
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

# The processing pipeline version stamped on every version this code produces
# (R4). config_hash is derived from the chunking config so a reprocess with new
# settings is a distinct version rather than a collision.
PROCESSING_VERSION = "text-v1"


class JobNotFoundError(RuntimeError):
    """The ingestion job row was not present (a start raced its own commit)."""


class InvalidPayloadError(ValueError):
    """The staged artifact bytes could not be decoded as the ingestion text."""


def _apply_transition(job: IngestionJob, target: JobState) -> bool:
    """Move the job to ``target`` if the state machine allows it; return whether so."""
    try:
        transition(JobState(job.state), target)
    except InvalidTransition:
        return False
    job.state = target.value
    return True


@dataclass
class IngestionActivities:
    """The dependency holder the worker registers; methods are Temporal activities."""

    db: SessionProvider
    store: BlobStore
    max_chunk_chars: int
    max_chunk_count: int
    # Test-only seams (default off in production): ``create_reached`` is set when the
    # create activity starts its work, and ``pause_create`` - if provided - is awaited
    # there, so a test can drive a cancellation to land inside the running activity.
    create_reached: asyncio.Event | None = None
    pause_create: asyncio.Event | None = None

    @property
    def config_hash(self) -> str:
        raw = f"text-v1|{self.max_chunk_chars}|{self.max_chunk_count}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    async def _mark_failed(
        self, knowledge_base_id: str, ingestion_job_id: str, reason: str
    ) -> None:
        """Settle a failing job in its own session (R8, R9). No-op once terminal."""
        kb = uuid.UUID(knowledge_base_id)
        job_id = uuid.UUID(ingestion_job_id)
        async with self.db.session() as session:
            uow = KnowledgeBaseUnitOfWork.open(session, kb)
            job = await uow.get(IngestionJob, job_id)
            if job is None:
                return
            if _apply_transition(job, JobState.FAILED):
                job.error = reason[:2000]
            await uow.commit()

    async def _guard(self, knowledge_base_id: str, ingestion_job_id: str, body: Any) -> None:
        """Await the body, settling the job observably before re-raising.

        On an activity failure the job moves to ``failed`` with a reason (R8/R9) and
        the error propagates so Temporal still drives retries/failure. Cancellation is
        authoritative on the service side (``IngestionService.cancel_job`` marks the job
        ``cancelled`` and requests the Temporal cancel); the ready flip below is
        conditional so a cancel can never be overwritten, and there is nothing to do
        here for a cancel except propagate it (R8, no compensation)."""
        try:
            await body
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            with contextlib.suppress(BaseException):
                await self._mark_failed(
                    knowledge_base_id, ingestion_job_id, f"{type(exc).__name__}: {exc}"
                )
            raise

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
            _apply_transition(job, JobState.PROCESSING)  # recover queued/failed (d3)
            ref = BlobRef(key=job.storage_key, size_bytes=job.size_bytes)
            artifact = await register_artifact_from_ref(
                uow, self.store, ref=ref, content_type=job.content_type
            )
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
                _apply_transition(job, JobState.PROCESSING)  # tolerate a skipped register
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

            # Single transaction: source, item, version, chunks, ready.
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
            # Conditional ready flip: only succeeds if the job is still `processing`,
            # so a concurrent service cancel (which commits `cancelled`) is never
            # overwritten - cancelled is final (R8/R9). The row lock under READ
            # COMMITTED sees the latest committed state at write time.
            await session.execute(
                sa_update(IngestionJob)
                .where(
                    IngestionJob.id == job.id,
                    IngestionJob.knowledge_base_id == kb,
                    IngestionJob.state == JobState.PROCESSING.value,
                )
                .values(state=JobState.READY.value, knowledge_item_id=item_id)
            )
            await uow.commit()

    async def _base_language(self, session: Any, kb: uuid.UUID) -> str:
        # KnowledgeBase is not KB-scoped; read its language to set each chunk's
        # regconfig at write time (IN10, d1). Defaults to english if absent.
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
                )
                .on_conflict_do_nothing(index_elements=["content_version_id", "start_offset"])
            )
            await uow.execute_insert(stmt)


__all__ = ["IngestionActivities", "InvalidPayloadError", "JobNotFoundError", "PROCESSING_VERSION"]
