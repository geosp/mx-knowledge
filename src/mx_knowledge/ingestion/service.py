"""The stage-and-start ingestion application service (task 2.4, R6/R8, D3/D7).

The service - not a route handler - records the durable job and stages the bytes,
then starts the durable workflow (D7). Order and guarantees (D3, d3):

1. ``INSERT ingestion_job … ON CONFLICT (knowledge_base_id, idempotency_key) DO
   NOTHING RETURNING id``. The row-insert winner holds the claim; a loser reads the
   existing job back. The key is per-base, so a conflict can never resolve to
   another base's job row (d9).
2. The staged bytes go to the content-addressed store with an idempotent ``put``
   (no artifact row is written here - that is the activity's job), so the workflow
   carries only the returned ref.
3. The workflow is started with the caller idempotency key as its workflow id and
   ``ALLOW_DUPLICATE_FAILED_ONLY``. A same-key retry of a still-``queued``/``failed``
   row re-attempts the start (idempotent through the reuse policy); a start that
   returns an error marks the job ``failed`` and leaves at most an unreferenced blob
   (R5). A ``WorkflowAlreadyStartedError`` is benign - an in-flight run owns the key.
"""

from __future__ import annotations

import contextlib
import uuid
from dataclasses import dataclass

from sqlalchemy.dialects.postgresql import insert as pg_insert
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError

from mx_knowledge.ingestion.state import JobState
from mx_knowledge.persistence.db import SessionProvider
from mx_knowledge.persistence.models import IngestionJob
from mx_knowledge.persistence.repository import KnowledgeBaseUnitOfWork
from mx_knowledge.storage.blobstore import BlobRef, BlobStore
from mx_knowledge.workflows.ingestion import IngestionWorkflow

# Temporal's workflow-id length limit. The caller's idempotency key becomes the
# workflow id, so it must fit.
WORKFLOW_ID_MAX_LEN = 1000


class InvalidIdempotencyKeyError(ValueError):
    """The caller's idempotency key is empty or too long to be a workflow id."""


class StartFailedError(RuntimeError):
    """The Temporal start returned an error after the job row was committed."""

    def __init__(self, job_id: uuid.UUID, message: str) -> None:
        super().__init__(message)
        self.job_id = job_id


@dataclass(frozen=True)
class StartOutcome:
    """What ``stage_and_start`` did for this submission."""

    job_id: uuid.UUID
    state: str
    started: bool


class IngestionService:
    def __init__(
        self,
        *,
        db: SessionProvider,
        store: BlobStore,
        client: Client,
        task_queue: str,
    ) -> None:
        self._db = db
        self._store = store
        self._client = client
        self._task_queue = task_queue

    async def stage_and_start(
        self, *, knowledge_base_id: str, idempotency_key: str, data: bytes, content_type: str
    ) -> StartOutcome:
        if not idempotency_key or len(idempotency_key) > WORKFLOW_ID_MAX_LEN:
            raise InvalidIdempotencyKeyError(
                f"idempotency key must be 1..{WORKFLOW_ID_MAX_LEN} characters"
            )
        kb = uuid.UUID(knowledge_base_id)
        job, created = await self._record_job(kb, idempotency_key, data, content_type)
        if not created and JobState(job.state) not in (JobState.QUEUED, JobState.FAILED):
            # An in-flight or settled run owns this key: hand back the existing job
            # without starting (only the winner/retry starts).
            return StartOutcome(job_id=job.id, state=job.state, started=False)
        await self._start(kb, job.id, idempotency_key, data)
        return StartOutcome(job_id=job.id, state=job.state, started=True)

    async def cancel_job(self, *, knowledge_base_id: str, idempotency_key: str) -> str:
        """Cancel a running/queued ingestion and record it observably (R8).

        The transition to ``cancelled`` is authoritative here (the durable record),
        and a Temporal cancel is then requested. A terminal job (``ready``/``cancelled``)
        is left untouched; committed-but-not-ready rows are never compensated (R8).
        The activity's ready flip is conditional on ``processing``, so this cancel can
        never be overwritten by a concurrent completion.
        """
        kb = uuid.UUID(knowledge_base_id)
        async with self._db.session() as session:
            uow = KnowledgeBaseUnitOfWork.open(session, kb)
            job = await uow.find(IngestionJob, idempotency_key=idempotency_key)
            state = "unknown"
            if job is not None:
                state = job.state
                if JobState(job.state) in (JobState.QUEUED, JobState.PROCESSING):
                    job.state = JobState.CANCELLED.value
                    await uow.commit()
                    state = job.state
        with contextlib.suppress(Exception):
            await self._client.get_workflow_handle(idempotency_key).cancel()
        return state

    async def _record_job(
        self, kb: uuid.UUID, idempotency_key: str, data: bytes, content_type: str
    ) -> tuple[IngestionJob, bool]:
        ref = BlobRef.from_bytes(data)
        async with self._db.session() as session:
            uow = KnowledgeBaseUnitOfWork.open(session, kb)
            stmt = (
                pg_insert(IngestionJob)
                .values(
                    id=uuid.uuid4(),
                    knowledge_base_id=kb,
                    idempotency_key=idempotency_key,
                    state=JobState.QUEUED.value,
                    content_type=content_type,
                    storage_key=ref.key,
                    checksum=ref.checksum,
                    size_bytes=ref.size_bytes,
                )
                .on_conflict_do_nothing(index_elements=["knowledge_base_id", "idempotency_key"])
                .returning(IngestionJob.id)
            )
            inserted_id = await uow.execute_insert_returning_value(stmt)
            await uow.commit()
            job = await uow.find(IngestionJob, idempotency_key=idempotency_key)
            if job is None:  # pragma: no cover - the conflict guarantees a row
                raise AssertionError("ingestion job vanished after insert")
            return job, inserted_id is not None

    async def _start(
        self, kb: uuid.UUID, job_id: uuid.UUID, idempotency_key: str, data: bytes
    ) -> None:
        # Content-addressed, idempotent; runs before the start (d2). A failed start
        # leaves at most an unreferenced blob (R5) - no artifact row was written.
        await self._store.put(data)
        try:
            await self._client.start_workflow(
                IngestionWorkflow.run,
                args=[str(kb), str(job_id)],
                id=idempotency_key,
                task_queue=self._task_queue,
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,
            )
        except WorkflowAlreadyStartedError:
            return  # benign: an in-flight run already owns this idempotency key
        except Exception as exc:
            await self._mark_start_failed(kb, job_id, str(exc))
            raise StartFailedError(job_id, f"workflow start failed: {exc}") from exc

    async def _mark_start_failed(self, kb: uuid.UUID, job_id: uuid.UUID, reason: str) -> None:
        async with self._db.session() as session:
            uow = KnowledgeBaseUnitOfWork.open(session, kb)
            job = await uow.get(IngestionJob, job_id)
            if job is None:  # pragma: no cover
                return
            if JobState(job.state) in (JobState.QUEUED, JobState.PROCESSING):
                job.state = JobState.FAILED.value
                job.error = reason[:2000]
                await uow.commit()


__all__ = [
    "InvalidIdempotencyKeyError",
    "StartFailedError",
    "IngestionService",
    "StartOutcome",
    "WORKFLOW_ID_MAX_LEN",
]
