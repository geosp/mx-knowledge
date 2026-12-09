"""The ingestion-job state machine, owned by the job (R9, D3, D9).

One state vocabulary drives observable processing state. There is no separate
"indexing" state: the full-text ``tsvector`` is written with each chunk row, so a
version is searchable the moment it commits, and ``processing -> ready`` is a
single step (notes.md#d1, #d3).

Transition ownership (who may move the job):
- the stage-and-start service creates the row in ``queued``;
- the first activity moves ``queued``/``failed`` -> ``processing`` (recovering an
  ambiguous start whose response was lost, notes.md#d3);
- the last activity moves ``processing`` -> ``ready`` once the version and chunks
  commit and the version records its creating job;
- a start that returns an error marks the job ``failed``, and an activity/workflow
  failure during processing likewise;
- a Temporal cancellation handler moves the job to ``cancelled``.

``ready`` and ``cancelled`` are terminal; ``failed`` is recoverable because a
same-key retry re-attempts the start (``failed -> processing``).
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum


class JobState(StrEnum):
    """The one processing-state vocabulary for an ingestion job (R9)."""

    QUEUED = "queued"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"
    CANCELLED = "cancelled"


class InvalidTransition(ValueError):
    """A move between ingestion-job states that the state machine does not allow."""


TERMINAL_STATES: frozenset[JobState] = frozenset({JobState.READY, JobState.CANCELLED})

ALLOWED_TRANSITIONS: Mapping[JobState, frozenset[JobState]] = {
    JobState.QUEUED: frozenset({JobState.PROCESSING, JobState.FAILED, JobState.CANCELLED}),
    JobState.PROCESSING: frozenset({JobState.READY, JobState.FAILED, JobState.CANCELLED}),
    JobState.FAILED: frozenset({JobState.PROCESSING, JobState.CANCELLED}),
    JobState.READY: frozenset(),
    JobState.CANCELLED: frozenset(),
}


def is_terminal(state: JobState) -> bool:
    return state in TERMINAL_STATES


def is_ready(state: JobState | str | None) -> bool:
    """The ONE readiness predicate (R15/D6).

    Searchability is single-valued per version and keyed on its creating job
    being ``ready``; the SQL predicate in the search service and the API's
    ``searchable`` flag must both agree with this owner so a version can never
    be reported browsable-searchable yet never returned by search (P03-N1/N3).
    """
    if state is None:
        return False
    return (state if isinstance(state, str) else state.value) == JobState.READY.value


def can_transition(source: JobState, target: JobState) -> bool:
    return target in ALLOWED_TRANSITIONS[source]


def transition(source: JobState, target: JobState) -> JobState:
    """Return ``target`` if the move is legal, else raise InvalidTransition."""
    if not can_transition(source, target):
        raise InvalidTransition(f"illegal ingestion-job transition {source} -> {target}")
    return target


__all__ = [
    "ALLOWED_TRANSITIONS",
    "TERMINAL_STATES",
    "InvalidTransition",
    "JobState",
    "can_transition",
    "is_ready",
    "is_terminal",
    "transition",
]
