"""Compare-and-set job-state transitions (R8/R9, D3).

Every ingestion-job state change is a conditional ``UPDATE … WHERE id AND
knowledge_base_id AND state IN (allowed sources)`` executed through the scoped
unit of work, and the caller checks the returned row count. A state write only
lands if the row is still in one of the legal source states at commit time, so a
concurrent completion or cancellation can never be clobbered and a terminal
(``ready``/``cancelled``) job is never resurrected (the design decision-log records
on 2026-12-09). The KB filter is enforced by the repository write path (R1), so
this is the single place state is mutated and it cannot bypass the scope.
"""

from __future__ import annotations

import uuid

from sqlalchemy import update as sa_update

from mx_knowledge.ingestion.state import JobState, can_transition
from mx_knowledge.persistence.models import IngestionJob
from mx_knowledge.persistence.repository import KnowledgeBaseUnitOfWork

MAX_ERROR_LEN = 2000


async def set_job_state(
    uow: KnowledgeBaseUnitOfWork,
    *,
    job_id: uuid.UUID,
    from_states: frozenset[JobState],
    to_state: JobState,
    error: str | None = None,
    knowledge_item_id: uuid.UUID | None = None,
) -> bool:
    """Move the job to ``to_state`` only from a legal source state; report success.

    Returns ``True`` when exactly one row moved (the compare-and-set won), and
    ``False`` when the row had already left every legal source state - which means
    a concurrent transition won and this caller must not overwrite it. Only edges
    the state machine allows are applied.
    """
    sources = [s for s in from_states if can_transition(s, to_state)]
    if not sources:
        raise ValueError(f"no legal transition into {to_state.value} from {sorted(from_states)}")
    # `error` mirrors "the job is failed, and why": only failure-setters pass a
    # reason, so every other transition clears it - a recovered (failed -> ... ->
    # ready) job never carries a stale failure reason (R9).
    values: dict[str, object] = {
        "state": to_state.value,
        "error": error[:MAX_ERROR_LEN] if error is not None else None,
    }
    if knowledge_item_id is not None:
        values["knowledge_item_id"] = knowledge_item_id
    stmt = (
        sa_update(IngestionJob)
        .where(
            IngestionJob.id == job_id,
            IngestionJob.knowledge_base_id == uow.scope.knowledge_base_id,
            IngestionJob.state.in_([s.value for s in sources]),
        )
        .values(**values)
    )
    rowcount = await uow.execute_update(stmt)
    return rowcount == 1


__all__ = ["MAX_ERROR_LEN", "set_job_state"]
