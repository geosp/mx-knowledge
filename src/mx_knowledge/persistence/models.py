"""SQLAlchemy ORM models for the modality-independent domain (D6).

Six entities. Every non-``KnowledgeBase`` entity carries ``knowledge_base_id``
so knowledge-base isolation (R1) can be enforced at the data-access layer with a
mandatory KB filter. Unique keys follow notes.md#d9.

``ContentChunk`` carries a plain (non-generated) ``search_vector`` column: the
``tsvector`` and its GIN index are created by migration 2.2 and populated on
insert, since ``to_tsvector`` is STABLE and cannot back a generated column (d1).

Phase 02 adds the durable ``IngestionJob`` table and the
``content_version.ingestion_job_id`` FK that makes a version's readiness
single-valued (R15); both land together in migration 0003 (d3/d6).
"""

from __future__ import annotations

import uuid

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from mx_knowledge.ingestion.state import JobState
from mx_knowledge.persistence.base import Base, TimestampMixin, UUIDPkMixin

# The artifact lifecycle states: the single source of truth for the ORM's status
# CHECK below (IN8). Migration 0002 carries an equivalent hand-written copy of
# the literal (migrations are self-contained point-in-time snapshots); if a state
# is ever added here, the migration and `alembic check` must be updated to match.
ARTIFACT_STATUSES = ("pending", "present")
_STATUS_CHECK = "status IN (" + ",".join(f"'{s}'" for s in ARTIFACT_STATUSES) + ")"

# The ingestion-job state vocabulary, sourced from the state machine that owns it
# (ingestion/state.py, R9). Migration 0003 carries the matching literal.
JOB_STATES = tuple(state.value for state in JobState)
_STATE_CHECK = "state IN (" + ",".join(f"'{s}'" for s in JOB_STATES) + ")"


class KnowledgeBase(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "knowledge_base"

    name: Mapped[str] = mapped_column(Text, nullable=False)
    # Language preference drives the tsvector regconfig for this base's chunks.
    language: Mapped[str] = mapped_column(Text, nullable=False, default="english")


class KnowledgeBaseScopedMixin:
    """Every stored object belongs to exactly one knowledge base (R1)."""

    knowledge_base_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("knowledge_base.id", ondelete="RESTRICT"), nullable=False, index=True
    )


class Artifact(KnowledgeBaseScopedMixin, UUIDPkMixin, TimestampMixin, Base):
    """Stored bytes in the object store, content-addressed (D2, R5)."""

    __tablename__ = "artifact"
    __table_args__ = (
        # Identical bytes dedup within a base, and never across bases (notes.md#d9).
        UniqueConstraint("knowledge_base_id", "checksum"),
        # Parent target for the KB-scoped composite FK on source (IM2/R1): a child
        # may only reference an artifact in the same base.
        UniqueConstraint("knowledge_base_id", "id"),
        CheckConstraint(
            _STATUS_CHECK,
            name="artifact_status",
        ),
    )

    checksum: Mapped[str] = mapped_column(Text, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")


class Source(KnowledgeBaseScopedMixin, UUIDPkMixin, TimestampMixin, Base):
    """An original artifact plus its provenance (D6)."""

    __tablename__ = "source"
    __table_args__ = (
        # Overlapping runs cannot both create one knowledge item (notes.md#d9).
        UniqueConstraint("knowledge_base_id", "artifact_id"),
        # Parent target for the KB-scoped composite FK on knowledge_item (IM2/R1).
        UniqueConstraint("knowledge_base_id", "id"),
        # A source may only point at an artifact in its own base (IM2/R1): the
        # composite FK ties (knowledge_base_id, artifact_id) to artifact in the
        # same base, so a cross-base reference is refused at the DB.
        ForeignKeyConstraint(
            ["knowledge_base_id", "artifact_id"],
            ["artifact.knowledge_base_id", "artifact.id"],
            ondelete="RESTRICT",
        ),
    )

    artifact_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    origin: Mapped[str | None] = mapped_column(Text)
    # Native references the provider supplied (page/timestamp/byte anchors);
    # precision is never invented (R3), so this stays nullable.
    native_refs: Mapped[dict[str, object] | None] = mapped_column(JSONB)


class KnowledgeItem(KnowledgeBaseScopedMixin, UUIDPkMixin, TimestampMixin, Base):
    """A modality-independent unit of information with a stable id (R2).

    The id is stable for the item's whole life: reprocessing adds a new
    ``ContentVersion`` but never a new item, so the primary key is the stable id.
    """

    __tablename__ = "knowledge_item"
    __table_args__ = (
        # Parent target for the KB-scoped composite FK on content_version (IM2/R1).
        UniqueConstraint("knowledge_base_id", "id"),
        # One knowledge item per source, enforced at the DB (R6): a concurrent or
        # retried create converges on one item via INSERT … ON CONFLICT, the same
        # effectively-once mechanism as artifact/source. Reprocessing adds a new
        # *version* to this item (R4), never a second item for the source.
        UniqueConstraint("knowledge_base_id", "source_id"),
        # An item may only point at a source in its own base (IM2/R1).
        ForeignKeyConstraint(
            ["knowledge_base_id", "source_id"],
            ["source.knowledge_base_id", "source.id"],
            ondelete="RESTRICT",
        ),
    )

    source_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    modality: Mapped[str] = mapped_column(Text, nullable=False, default="text")


class ContentVersion(KnowledgeBaseScopedMixin, UUIDPkMixin, TimestampMixin, Base):
    """An immutable, checksummed version of an item's normalized text (R4, D6).

    The Phase 02 writer creates versions and re-points ``ingestion_job_id`` when a
    same-content re-import becomes ready, so that column records the *latest ready
    owner*, not strictly the producing job (R15 readiness keys on it; round-2 N5
    accepted). No other column of a committed version is written after its creating
    transaction: content and checksums are insert-only by construction.
    """

    __tablename__ = "content_version"
    __table_args__ = (
        # A reprocess with new settings is a *new* version, never a collision,
        # and never the R6 duplicate-submission dedup (notes.md#d9). Named
        # explicitly because the column-based convention name exceeds
        # PostgreSQL's 63-byte identifier limit.
        UniqueConstraint(
            "knowledge_item_id",
            "normalized_checksum",
            "processing_version",
            "config_hash",
            name="uq_content_version_item_dedup",
        ),
        # Parent target for the KB-scoped composite FK on content_chunk (IM2/R1).
        UniqueConstraint("knowledge_base_id", "id"),
        # A version may only point at an item in its own base (IM2/R1).
        ForeignKeyConstraint(
            ["knowledge_base_id", "knowledge_item_id"],
            ["knowledge_item.knowledge_base_id", "knowledge_item.id"],
            ondelete="RESTRICT",
        ),
        # The job that produced this version, in the same base (R15's single-valued
        # ready-searchability source; D6/d6). Nullable until the creating activity
        # records it.
        ForeignKeyConstraint(
            ["knowledge_base_id", "ingestion_job_id"],
            ["ingestion_job.knowledge_base_id", "ingestion_job.id"],
            ondelete="RESTRICT",
        ),
    )

    knowledge_item_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    normalized_checksum: Mapped[str] = mapped_column(Text, nullable=False)
    processing_version: Mapped[str] = mapped_column(Text, nullable=False)
    config_hash: Mapped[str] = mapped_column(Text, nullable=False)
    # The ingestion job that produced this version; set by the creating activity.
    # Its state is the single source of truth for whether this version is searchable
    # (R15, d6).
    ingestion_job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class IngestionJob(KnowledgeBaseScopedMixin, UUIDPkMixin, TimestampMixin, Base):
    """The durable record of one import and its observable state (R8, R9, D9).

    The stage-and-start service creates the row (state ``queued``) and stages the
    artifact bytes, recording the content-addressed ref; the first activity then
    registers the ``artifact`` row (``artifact_id``) and the creating activity sets
    ``knowledge_item_id``. The ``state`` column holds the ingestion state machine
    owned by ``ingestion/state.py``. The idempotency key is UNIQUE per base, so a
    duplicate submission can never resolve to another base's job row (notes.md#d9).
    """

    __tablename__ = "ingestion_job"
    __table_args__ = (
        # Duplicate submission dedup, scoped per base (R6, D9).
        UniqueConstraint("knowledge_base_id", "idempotency_key"),
        # Parent target for the KB-scoped composite FK on content_version (R15).
        UniqueConstraint("knowledge_base_id", "id"),
        CheckConstraint(
            _STATE_CHECK,
            name="state",
        ),
        # The registered artifact, once the first activity has created it (R5).
        ForeignKeyConstraint(
            ["knowledge_base_id", "artifact_id"],
            ["artifact.knowledge_base_id", "artifact.id"],
            ondelete="RESTRICT",
        ),
        # The knowledge item the creating activity produced (R2/R6).
        ForeignKeyConstraint(
            ["knowledge_base_id", "knowledge_item_id"],
            ["knowledge_item.knowledge_base_id", "knowledge_item.id"],
            ondelete="RESTRICT",
        ),
    )

    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False, default=JobState.QUEUED.value)
    content_type: Mapped[str] = mapped_column(Text, nullable=False)
    # The content-addressed artifact ref staged by the service (D2): the workflow
    # carries only these ids/refs, never the bytes (D3).
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    checksum: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(nullable=False)
    artifact_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    knowledge_item_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # A short failure reason for observability when the job reaches `failed` (R8).
    error: Mapped[str | None] = mapped_column(Text)


class ContentChunk(KnowledgeBaseScopedMixin, UUIDPkMixin, TimestampMixin, Base):
    """A span of a content version with a source span and its search vector (R3, D6)."""

    __tablename__ = "content_chunk"
    __table_args__ = (
        # A retried chunk insert is idempotent (notes.md#d9, R7).
        UniqueConstraint("content_version_id", "start_offset"),
        CheckConstraint("end_offset >= start_offset", name="chunk_offsets_ordered"),
        # A chunk may only point at a version in its own base (IM2/R1).
        ForeignKeyConstraint(
            ["knowledge_base_id", "content_version_id"],
            ["content_version.knowledge_base_id", "content_version.id"],
            ondelete="RESTRICT",
        ),
        # GIN FTS index over the trigger-populated search_vector (migration 2.2);
        # declared here so ``alembic check`` sees no drift against the DB.
        Index("ix_content_chunk_search_vector", "search_vector", postgresql_using="gin"),
    )

    content_version_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    # Character span within the version's normalized text.
    start_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    end_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)

    # Populated on insert (trigger/writer), with the per-row regconfig stored;
    # NOT a generated column because to_tsvector is STABLE (d1, D6, R9).
    search_vector: Mapped[str | None] = mapped_column(TSVECTOR)
    # A text-search configuration is a plain name (e.g. "english"); it is chosen
    # per knowledge base and copied onto each chunk row at write time (d1). The
    # trigger reads this column (coalescing to 'english') to build the vector.
    # follow-up (Phase 02 writer, d1): the writer will set this from the base's
    # language; until then the caller supplies it and the trigger defaults to
    # 'english' when it is null.
    regconfig: Mapped[str | None] = mapped_column(Text)

    # Optional native-unit span (page/timestamp/byte); never fabricated (R3).
    native_unit: Mapped[str | None] = mapped_column(Text)
    native_start: Mapped[int | None] = mapped_column(Integer)
    native_end: Mapped[int | None] = mapped_column(Integer)


__all__ = [
    "ARTIFACT_STATUSES",
    "JOB_STATES",
    "Artifact",
    "Base",
    "ContentChunk",
    "ContentVersion",
    "IngestionJob",
    "KnowledgeBase",
    "KnowledgeBaseScopedMixin",
    "KnowledgeItem",
    "Source",
]
