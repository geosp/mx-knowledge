"""The stage-and-start ingestion application service (task 2.4, R6/R8, D3/D7).

The service - not a route handler - normalizes the submission at the edge, records
the durable job and stages the bytes, then starts the durable workflow (D7). Order
and guarantees (D3, d3):

1. **Edge contract** (M5): the media type is routed/refused by the ingestion
   contract before any side effect, so only a runnable text/Markdown payload can
   create a job or stage bytes.
2. ``INSERT ingestion_job … ON CONFLICT (knowledge_base_id, idempotency_key) DO
   NOTHING RETURNING id``. The row-insert **winner** holds the claim and is the only
   caller that stages bytes and starts (task 2.4). A loser gets the existing job
   back; the key is per-base, so a conflict never resolves to another base's row.
3. A content-addressed idempotent ``put`` (no artifact row - that is the activity's
   job), then a Temporal start whose workflow id is namespaced by the base
   (``<base>:<key>``) so a per-base key cannot collide across bases (M4), with
   ``ALLOW_DUPLICATE_FAILED_ONLY``.
4. A start error marks the (still-``queued``) job ``failed`` and leaves at most an
   unreferenced blob (R5). ``WorkflowAlreadyStartedError`` is benign.

Cancellation and every job-state change go through the compare-and-set helper, so a
concurrent completion can never be overwritten (R8/R9, decision-log 2026-12-09). The
cancellation compare-and-set covers every nonterminal source (``queued``/``processing``/
``failed``) and is evaluated against the committed row, not the pre-read; the Temporal
cancel is requested only when the compare-and-set won, and a lost one reports the
committed state through a fresh scalar read (round 3, P02-R3-M1/M2).
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.dialects.postgresql import insert as pg_insert
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError

from mx_knowledge.ingestion.contract import ensure_runnable, normalize_ingestion
from mx_knowledge.ingestion.job_transitions import set_job_state
from mx_knowledge.ingestion.state import JobState
from mx_knowledge.persistence.db import SessionProvider
from mx_knowledge.persistence.models import IngestionJob
from mx_knowledge.persistence.repository import KnowledgeBaseUnitOfWork
from mx_knowledge.storage.blobstore import BlobRef, BlobStore
from mx_knowledge.workflows.ingestion import IngestionWorkflow

# The activity start path (put + start_workflow) is short; a ``queued`` row older
# than this is treated as an abandoned claim (crash before start), so a same-key
# re-submission re-attempts it rather than returning it untouched. A recent ``queued``
# row is a genuine duplicate and is handed back without side effects (task 2.4).
STALE_START_WINDOW = timedelta(seconds=300)


class InvalidIdempotencyKeyError(ValueError):
    """The caller's idempotency key is empty or too long to be a workflow id."""


class IdempotencyKeyConflictError(ValueError):
    """The same idempotency key was reused for different content (R6 effectively-once).

    The key is bound to the checksum of its first submission; a re-submission must
    carry the same bytes, or it would silently ingest the wrong content.
    """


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


def workflow_id(knowledge_base_id: uuid.UUID, idempotency_key: str) -> str:
    """The Temporal workflow id for a base + caller key.

    Temporal workflow ids are namespace-global, but idempotency keys are scoped per
    base, so the base id is namespaced in to stop the same key in two bases colliding
    (R1). The result must fit Temporal's 1000-char limit.
    """
    return f"{knowledge_base_id}:{idempotency_key}"


class IngestionService:
    def __init__(
        self,
        *,
        db: SessionProvider,
        store: BlobStore,
        client: Client,
        task_queue: str,
        accepted_content_types: Sequence[str] | None = None,
    ) -> None:
        self._db = db
        self._store = store
        self._client = client
        self._task_queue = task_queue
        self._accepted = accepted_content_types

    async def stage_and_start(
        self, *, knowledge_base_id: str, idempotency_key: str, data: bytes, content_type: str
    ) -> StartOutcome:
        kb = uuid.UUID(knowledge_base_id)
        wid = workflow_id(kb, idempotency_key)
        if not idempotency_key or not idempotency_key.strip() or len(wid) > 1000:
            raise InvalidIdempotencyKeyError(
                "idempotency key must be non-empty and its namespaced workflow id "
                "must fit Temporal's 1000-character limit"
            )
        # Edge contract (M5): route/refuse by media type before any side effect, so a
        # non-runnable payload creates no job row and stages no bytes (D5, R7).
        ensure_runnable(
            normalize_ingestion(content_type, data, accepted_text_types=self._accepted).provider
        )

        job, created = await self._record_job(kb, idempotency_key, data, content_type)
        if created:
            launched = await self._start(kb, job.id, idempotency_key, data)
            return StartOutcome(job_id=job.id, state=job.state, started=launched)

        # A loser: the key already exists. It must carry the same bytes (R6).
        self._assert_same_content(job, data)
        state = JobState(job.state)
        if state is JobState.FAILED:
            # Explicit retry of a recorded failure re-attempts the start (idempotent
            # via the reuse policy).
            launched = await self._start(kb, job.id, idempotency_key, data)
            return StartOutcome(job_id=job.id, state=job.state, started=launched)
        if state is JobState.QUEUED and self._claim_is_stale(job):
            # A stale `queued` row is an abandoned claim (crash before start); a
            # same-key re-submission resurrects it (d3). A recent `queued` row is a
            # duplicate whose start is in flight or owned elsewhere.
            launched = await self._start(kb, job.id, idempotency_key, data)
            return StartOutcome(job_id=job.id, state=job.state, started=launched)
        return StartOutcome(job_id=job.id, state=job.state, started=False)

    async def get_job(self, *, knowledge_base_id: str, job_id: str) -> IngestionJob | None:
        """One scoped job row by id, or ``None`` if absent from this base (R1, task 1.1)."""
        kb = uuid.UUID(knowledge_base_id)
        async with self._db.session() as session:
            uow = KnowledgeBaseUnitOfWork.open(session, kb)
            return await uow.get(IngestionJob, uuid.UUID(job_id))

    async def cancel_job_by_id(self, *, knowledge_base_id: str, job_id: str) -> str | None:
        """Cancel a job addressed by its stable id (the API's resource id), or ``None``.

        The durable cancellation is keyed on the job's idempotency key (that is the
        workflow id's namespace), so the row is looked up first inside the scope;
        cancellation then runs through :meth:`cancel_job`, the one CAS path (R8).
        """
        job = await self.get_job(knowledge_base_id=knowledge_base_id, job_id=job_id)
        if job is None:
            return None
        return await self.cancel_job(
            knowledge_base_id=knowledge_base_id, idempotency_key=job.idempotency_key
        )

    async def cancel_job(self, *, knowledge_base_id: str, idempotency_key: str) -> str:
        """Cancel a queued/processing/failed ingestion and record it observably (R8).

        The transition to ``cancelled`` is one compare-and-set from every legal
        nonterminal source (``queued``/``processing``/``failed``), evaluated against
        the **committed** row at UPDATE time - never the pre-read. A same-key retry
        that moves ``failed -> processing`` mid-cancel therefore cannot slip between
        the read and the write: whichever transition commits first wins, and the job
        always settles terminal (P02-R3-M1). A ``failed`` job that is cancelled with
        no retry running also settles ``cancelled`` - cancel means "abort everything
        under this key" (decision-log 2026-12-09).

        If the compare-and-set loses, the committed row left every source state (a
        concurrent completion won); the response reports that committed state through
        a fresh scoped scalar read, because a zero-row update still rewrites the
        identity-mapped entity to the value it tried to write (P02-R3-M2). The
        Temporal cancel is requested **only when the CAS won**: losing means the run
        settled (``ready``) or a concurrent cancel owns the outcome, and a cancel
        request must never interrupt a run this call did not settle. The DB is
        authoritative either way: the activity commits its content only when it wins
        its own ``processing -> ready`` flip, so a cancelled run cannot publish
        searchable content (R8/R15).
        """
        kb = uuid.UUID(knowledge_base_id)
        async with self._db.session() as session:
            uow = KnowledgeBaseUnitOfWork.open(session, kb)
            job = await uow.find(IngestionJob, idempotency_key=idempotency_key)
            if job is None:
                return "unknown"
            won = await set_job_state(
                uow,
                job_id=job.id,
                from_states=frozenset({JobState.QUEUED, JobState.PROCESSING, JobState.FAILED}),
                to_state=JobState.CANCELLED,
            )
            await uow.commit()
            if won:
                reported = JobState.CANCELLED.value
            else:
                # Lost the compare-and-set: report the committed state, read past the
                # identity map (the zero-row update dirtied the cached entity).
                committed = await uow.find_column(
                    IngestionJob.state, idempotency_key=idempotency_key
                )
                reported = committed if isinstance(committed, str) else job.state
        if won:
            # Best-effort Temporal cancel (namespaced id), only for the run this call
            # settled: its workflow raises CancelledError and never finalizes, so this
            # is the only force that stops a mid-flight or just-re-registered run.
            with contextlib.suppress(Exception):
                await self._client.get_workflow_handle(workflow_id(kb, idempotency_key)).cancel()
        return reported

    @staticmethod
    def _assert_same_content(job: IngestionJob, data: bytes) -> None:
        if BlobRef.from_bytes(data).checksum != job.checksum:
            raise IdempotencyKeyConflictError(
                "idempotency key is already bound to different content"
            )

    @staticmethod
    def _claim_is_stale(job: IngestionJob) -> bool:
        # ``created_at`` is a naive ``now()`` timestamp in the containers' UTC; treat a
        # naive value as UTC for this coarse staleness window.
        created = job.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        return datetime.now(UTC) - created > STALE_START_WINDOW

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
    ) -> bool:
        """Stage the bytes and start the workflow; report whether it launched.

        Returns ``False`` when the start no-ops because a run already owns the id.
        A failure of either the ``put`` or the start marks the still-``queued`` job
        ``failed`` and raises :class:`StartFailedError`, so a same-key retry of the
        failed row re-attempts rather than stranding a ``queued`` row with no blob.
        """
        try:
            # Content-addressed, idempotent; a failed put or start leaves at most an
            # unreferenced blob (R5) - no artifact row was written.
            await self._store.put(data)
            await self._client.start_workflow(
                IngestionWorkflow.run,
                args=[str(kb), str(job_id)],
                id=workflow_id(kb, idempotency_key),
                task_queue=self._task_queue,
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,
            )
            return True
        except WorkflowAlreadyStartedError:
            return False  # benign: an in-flight run already owns this idempotency key
        except Exception as exc:
            # Persist a content-free reason, never str(exc): the store/driver error text
            # embeds infra coordinates (e.g. the object-store endpoint), and the job's
            # `error` is echoed back by the status read - the same D3/R7 scrub the API
            # error handlers apply. The full exception still raises as StartFailedError
            # (server-side/logs), and finalize_failure persists only a static reason.
            await self._mark_start_failed(kb, job_id, "workflow start failed")
            raise StartFailedError(job_id, f"workflow start failed: {exc}") from exc

    async def _mark_start_failed(self, kb: uuid.UUID, job_id: uuid.UUID, reason: str) -> None:
        """CAS ``queued -> failed`` after a start error (R5/R8).

        ``queued`` only: if the job already moved to ``processing`` the start actually
        launched (the error was an ambiguous/lost response), so we must not downgrade
        a running job (d3 - "an ambiguous start that actually launched still finishes
        correctly")."""
        async with self._db.session() as session:
            uow = KnowledgeBaseUnitOfWork.open(session, kb)
            await set_job_state(
                uow,
                job_id=job_id,
                from_states=frozenset({JobState.QUEUED}),
                to_state=JobState.FAILED,
                error=reason,
            )
            await uow.commit()


__all__ = [
    "IdempotencyKeyConflictError",
    "InvalidIdempotencyKeyError",
    "STALE_START_WINDOW",
    "StartFailedError",
    "IngestionService",
    "StartOutcome",
    "workflow_id",
]
