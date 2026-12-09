"""Offline checks for the Phase 01 domain model (task 2.1).

These assert the schema contract on SQLAlchemy metadata alone — no database —
so they run in the ordinary offline unit suite (R13). The migration and the
``tsvector``/GIN objects are exercised against a live DB in later tasks.
"""

from __future__ import annotations

from sqlalchemy.schema import CheckConstraint, UniqueConstraint

from mx_knowledge.persistence import models
from mx_knowledge.persistence.base import Base


def _unique_key_columns(table_name: str) -> set[frozenset[str]]:
    table = Base.metadata.tables[table_name]
    return {
        frozenset(c.name for c in uc.columns)
        for uc in table.constraints
        if isinstance(uc, UniqueConstraint)
    }


def _fk_columns(table_name: str) -> set[str]:
    table = Base.metadata.tables[table_name]
    return {fk.parent.name for fk in table.foreign_keys}


def test_all_entities_are_mapped() -> None:
    mapped = set(Base.metadata.tables)
    assert {
        "knowledge_base",
        "artifact",
        "source",
        "knowledge_item",
        "content_version",
        "content_chunk",
        "ingestion_job",
    } <= mapped


def test_every_non_kb_entity_carries_knowledge_base_id() -> None:
    for name in (
        "artifact",
        "source",
        "knowledge_item",
        "content_version",
        "content_chunk",
        "ingestion_job",
    ):
        assert "knowledge_base_id" in Base.metadata.tables[name].columns, name


def test_unique_keys_per_notes_d9() -> None:
    assert frozenset({"knowledge_base_id", "checksum"}) in _unique_key_columns("artifact")
    assert frozenset({"knowledge_base_id", "artifact_id"}) in _unique_key_columns("source")
    assert frozenset(
        {"knowledge_item_id", "normalized_checksum", "processing_version", "config_hash"}
    ) in _unique_key_columns("content_version")
    assert frozenset({"content_version_id", "start_offset"}) in _unique_key_columns("content_chunk")
    # Phase 02 (R6/D9): duplicate-submission dedup per base, and one item per source.
    assert frozenset({"knowledge_base_id", "idempotency_key"}) in _unique_key_columns(
        "ingestion_job"
    )
    assert frozenset({"knowledge_base_id", "source_id"}) in _unique_key_columns("knowledge_item")


def test_ingestion_job_id_foreign_key_present() -> None:
    # R15: a version records the job that made it ready (single-valued readiness).
    assert "ingestion_job_id" in _fk_columns("content_version")
    assert "knowledge_base_id" in _fk_columns("ingestion_job")


def test_foreign_keys_present() -> None:
    assert "knowledge_base_id" in _fk_columns("artifact")
    assert "artifact_id" in _fk_columns("source")
    assert "source_id" in _fk_columns("knowledge_item")
    assert "knowledge_item_id" in _fk_columns("content_version")
    assert "content_version_id" in _fk_columns("content_chunk")


def test_search_vector_is_a_plain_nullable_column() -> None:
    # d1: a plain column populated on insert, never a DB generated column.
    col = Base.metadata.tables["content_chunk"].c["search_vector"]
    assert col.nullable
    assert getattr(col, "computed", None) is None


def test_artifact_status_constraint_tracks_the_constant() -> None:
    # IN8: the status CHECK constraint is derived from ARTIFACT_STATUSES, so the
    # constraint and the constant cannot drift. This guard fails if the constraint
    # is replaced by a literal that no longer enumerates the statuses.
    checks = [
        c
        for c in Base.metadata.tables["artifact"].constraints
        if isinstance(c, CheckConstraint) and c.name.endswith("artifact_status")
    ]
    assert len(checks) == 1
    constraint_sql = str(checks[0].sqltext)
    for status in models.ARTIFACT_STATUSES:
        assert f"'{status}'" in constraint_sql


def test_ingestion_job_state_constraint_tracks_the_constant() -> None:
    # N-2 (R9): like artifact_status, the ingestion-job state CHECK is derived from
    # JOB_STATES (the state machine's vocabulary), so they cannot drift.
    checks = [
        c
        for c in Base.metadata.tables["ingestion_job"].constraints
        if isinstance(c, CheckConstraint) and c.name.endswith("state")
    ]
    assert len(checks) == 1
    constraint_sql = str(checks[0].sqltext)
    for state in models.JOB_STATES:
        assert f"'{state}'" in constraint_sql


def test_inspectable_metadata_has_expected_constraint_names() -> None:
    # The naming convention yields stable, predictable constraint identifiers.
    names = {
        uc.name
        for uc in Base.metadata.tables["content_chunk"].constraints
        if isinstance(uc, UniqueConstraint)
    }
    assert "uq_content_chunk_content_version_id_start_offset" in names
