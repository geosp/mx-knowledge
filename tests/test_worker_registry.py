"""Shared activity-registry guard (P03-R5-N8).

Both integration suites now build their worker/activity set from the single
``worker.activity_defs`` source (re-exported by ``conftest``). This offline test
pins that single source of truth so an activity cannot be dropped or renamed in
one place while another suite silently keeps running the old set.
"""

from __future__ import annotations

import conftest
from mx_knowledge.storage.memory import InMemoryBlobStore
from mx_knowledge.workers import ingestion_worker

_EXPECTED = {"register_artifact", "create_version_and_chunks", "finalize_failure"}


def test_suites_share_the_workers_activity_registry() -> None:
    # The suites do not keep their own copy of the list; they reuse the worker's.
    assert conftest.activity_defs is ingestion_worker.activity_defs


def test_activity_set_matches_the_worker_contract() -> None:
    activities = conftest.default_activities(None, InMemoryBlobStore())  # type: ignore[arg-type]
    names = {
        getattr(definition, "__name__", None)
        for definition in ingestion_worker.activity_defs(activities)
    }
    assert names == _EXPECTED, names
