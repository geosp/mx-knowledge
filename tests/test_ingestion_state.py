"""Offline tests for the ingestion-job state machine (1.2, R9)."""

from __future__ import annotations

import pytest

from mx_knowledge.ingestion.state import (
    ALLOWED_TRANSITIONS,
    TERMINAL_STATES,
    InvalidTransition,
    JobState,
    can_transition,
    is_ready,
    is_terminal,
    transition,
)

ALL_STATES = set(JobState)


def test_is_ready_is_the_single_readiness_predicate() -> None:
    # R15/D6: searchability keys on the creating job being ready; every consumer
    # (the SQL predicate and the API's `searchable` flag) shares this one owner.
    assert is_ready("ready") is True
    assert is_ready(JobState.READY) is True
    assert is_ready("queued") is False
    assert is_ready("processing") is False
    assert is_ready("failed") is False
    assert is_ready("cancelled") is False
    assert is_ready(None) is False


def test_state_vocabulary_has_no_indexing_state() -> None:
    # Exactly five states; no separate "indexing" state, because the tsvector is a
    # plain column written with the chunk row (R9, notes.md#d1).
    expected = {
        JobState.QUEUED,
        JobState.PROCESSING,
        JobState.READY,
        JobState.FAILED,
        JobState.CANCELLED,
    }
    assert expected == ALL_STATES
    assert not any("index" in s.value for s in JobState)


def test_reachable_transitions_are_allowed() -> None:
    assert can_transition(JobState.QUEUED, JobState.PROCESSING)  # first activity
    assert can_transition(JobState.FAILED, JobState.PROCESSING)  # recover a lost start
    assert can_transition(JobState.PROCESSING, JobState.READY)  # last activity commits
    assert can_transition(JobState.QUEUED, JobState.FAILED)  # start returned an error
    assert can_transition(JobState.PROCESSING, JobState.FAILED)  # activity failed
    assert can_transition(JobState.QUEUED, JobState.CANCELLED)
    assert can_transition(JobState.PROCESSING, JobState.CANCELLED)


def test_terminal_states_have_no_successors() -> None:
    assert is_terminal(JobState.READY)
    assert is_terminal(JobState.CANCELLED)
    expected_terminal = {JobState.READY, JobState.CANCELLED}
    assert expected_terminal == TERMINAL_STATES
    for terminal in TERMINAL_STATES:
        assert ALLOWED_TRANSITIONS[terminal] == frozenset()


@pytest.mark.parametrize(
    ("source", "target"),
    [
        (JobState.READY, JobState.PROCESSING),
        (JobState.QUEUED, JobState.READY),  # cannot skip processing
        (JobState.FAILED, JobState.READY),  # must recover through processing
        (JobState.CANCELLED, JobState.PROCESSING),  # cancelled is terminal
        (JobState.QUEUED, JobState.QUEUED),  # no self-move
    ],
)
def test_illegal_transitions_raise(source: JobState, target: JobState) -> None:
    assert not can_transition(source, target)
    with pytest.raises(InvalidTransition):
        transition(source, target)


def test_transition_returns_target_when_legal() -> None:
    assert transition(JobState.QUEUED, JobState.PROCESSING) is JobState.PROCESSING
    assert transition(JobState.FAILED, JobState.PROCESSING) is JobState.PROCESSING
    assert transition(JobState.PROCESSING, JobState.READY) is JobState.READY


def test_failed_is_not_terminal_but_cancelled_is() -> None:
    # A failed job can be revived by a same-key retry, so it is not terminal.
    assert not is_terminal(JobState.FAILED)
    assert can_transition(JobState.FAILED, JobState.PROCESSING)
