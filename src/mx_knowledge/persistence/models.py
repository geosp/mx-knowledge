"""SQLAlchemy ORM models for the modality-independent domain (D6).

Six entities. Every non-``KnowledgeBase`` entity carries ``knowledge_base_id``
so knowledge-base isolation (R1) can be enforced at the data-access layer with a
mandatory KB filter. Unique keys follow notes.md#d9.

``ContentVersion`` here omits ``ingestion_job_id`` on purpose: that column and
the ``ingestion_job`` table it references land together in Phase 02 (d3/d6),
keeping Phase 01 self-contained and migrations forward-only. ``content_chunk``
carries a plain (non-generated) ``search_vector`` column: the ``tsvector`` and
its GIN index are created by migration 2.2 and populated on insert, since
``to_tsvector`` is STABLE and cannot back a generated column (d1).
"""

from __future__ import annotations

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Integer, Text, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from mx_knowledge.persistence.base import Base, TimestampMixin, UUIDPkMixin

# A text-search configuration is a plain name (e.g. "english"); it is chosen per
# knowledge base and copied onto each chunk row at write time (d1).
ARTIFACT_STATUSES = ("pending", "present")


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
        CheckConstraint(
            "status IN ('pending','present')",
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
    )

    artifact_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("artifact.id", ondelete="RESTRICT"), nullable=False
    )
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

    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("source.id", ondelete="RESTRICT"), nullable=False
    )
    modality: Mapped[str] = mapped_column(Text, nullable=False, default="text")


class ContentVersion(KnowledgeBaseScopedMixin, UUIDPkMixin, TimestampMixin, Base):
    """An immutable, checksummed version of an item's normalized text (R4, D6)."""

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
    )

    knowledge_item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("knowledge_item.id", ondelete="RESTRICT"), nullable=False
    )
    normalized_checksum: Mapped[str] = mapped_column(Text, nullable=False)
    processing_version: Mapped[str] = mapped_column(Text, nullable=False)
    config_hash: Mapped[str] = mapped_column(Text, nullable=False)


class ContentChunk(KnowledgeBaseScopedMixin, UUIDPkMixin, TimestampMixin, Base):
    """A span of a content version with a source span and its search vector (R3, D6)."""

    __tablename__ = "content_chunk"
    __table_args__ = (
        # A retried chunk insert is idempotent (notes.md#d9, R7).
        UniqueConstraint("content_version_id", "start_offset"),
        CheckConstraint("end_offset >= start_offset", name="chunk_offsets_ordered"),
    )

    content_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("content_version.id", ondelete="RESTRICT"), nullable=False
    )
    # Character span within the version's normalized text.
    start_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    end_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)

    # Populated on insert (trigger/writer), with the per-row regconfig stored;
    # NOT a generated column because to_tsvector is STABLE (d1, D6, R9).
    search_vector: Mapped[str | None] = mapped_column(TSVECTOR)
    regconfig: Mapped[str | None] = mapped_column(Text)

    # Optional native-unit span (page/timestamp/byte); never fabricated (R3).
    native_unit: Mapped[str | None] = mapped_column(Text)
    native_start: Mapped[int | None] = mapped_column(Integer)
    native_end: Mapped[int | None] = mapped_column(Integer)


__all__ = [
    "ARTIFACT_STATUSES",
    "Artifact",
    "Base",
    "ContentChunk",
    "ContentVersion",
    "KnowledgeBase",
    "KnowledgeBaseScopedMixin",
    "KnowledgeItem",
    "Source",
]
