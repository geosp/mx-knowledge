"""create the domain schema with tsvector + GIN full-text search

Revision ID: 0002_schema
Revises: 0001_baseline
Create Date: 2026-12-09 00:00:00.000000

Creates the six Phase 01 tables (task 2.1), a ``BEFORE INSERT OR UPDATE``
trigger that populates ``content_chunk.search_vector`` from the row's own
``regconfig`` and ``text`` (task 2.2), and a GIN index over ``search_vector``.

Each child table carries a composite foreign key
``(knowledge_base_id, parent_id) -> parent(knowledge_base_id, id)`` (with a
matching ``UNIQUE (knowledge_base_id, id)`` on the parent) so a row can only
reference a parent in the same knowledge base — the DB-side half of the R1
isolation the KB filter enforces in the data-access layer.

The vector is a plain column populated by the trigger, NOT a generated column:
``to_tsvector`` is STABLE, and a generated column's expression must be IMMUTABLE
(notes.md#d1). The per-row ``regconfig`` is stored so each chunk's search config
is fixed at write time and never reinterpreted after a base's language changes.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002_schema"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "knowledge_base",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_base")),
    )

    op.create_table(
        "artifact",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("knowledge_base_id", sa.Uuid(), nullable=False),
        sa.Column("checksum", sa.Text(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "status IN ('pending','present')",
            name=op.f("ck_artifact_artifact_status"),
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id"],
            ["knowledge_base.id"],
            name=op.f("fk_artifact_knowledge_base_id_knowledge_base"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_artifact")),
        sa.UniqueConstraint(
            "knowledge_base_id", "checksum", name=op.f("uq_artifact_knowledge_base_id_checksum")
        ),
        sa.UniqueConstraint(
            "knowledge_base_id", "id", name=op.f("uq_artifact_knowledge_base_id_id")
        ),
    )
    op.create_index(op.f("ix_artifact_knowledge_base_id"), "artifact", ["knowledge_base_id"])

    op.create_table(
        "source",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("knowledge_base_id", sa.Uuid(), nullable=False),
        sa.Column("artifact_id", sa.Uuid(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=True),
        sa.Column("native_refs", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id"],
            ["knowledge_base.id"],
            name=op.f("fk_source_knowledge_base_id_knowledge_base"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id", "artifact_id"],
            ["artifact.knowledge_base_id", "artifact.id"],
            name=op.f("fk_source_knowledge_base_id_artifact"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source")),
        sa.UniqueConstraint(
            "knowledge_base_id",
            "artifact_id",
            name=op.f("uq_source_knowledge_base_id_artifact_id"),
        ),
        sa.UniqueConstraint("knowledge_base_id", "id", name=op.f("uq_source_knowledge_base_id_id")),
    )
    op.create_index(op.f("ix_source_knowledge_base_id"), "source", ["knowledge_base_id"])

    op.create_table(
        "knowledge_item",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("knowledge_base_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("modality", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id"],
            ["knowledge_base.id"],
            name=op.f("fk_knowledge_item_knowledge_base_id_knowledge_base"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id", "source_id"],
            ["source.knowledge_base_id", "source.id"],
            name=op.f("fk_knowledge_item_knowledge_base_id_source"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_item")),
        sa.UniqueConstraint(
            "knowledge_base_id", "id", name=op.f("uq_knowledge_item_knowledge_base_id_id")
        ),
    )
    op.create_index(
        op.f("ix_knowledge_item_knowledge_base_id"), "knowledge_item", ["knowledge_base_id"]
    )

    op.create_table(
        "content_version",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("knowledge_base_id", sa.Uuid(), nullable=False),
        sa.Column("knowledge_item_id", sa.Uuid(), nullable=False),
        sa.Column("normalized_checksum", sa.Text(), nullable=False),
        sa.Column("processing_version", sa.Text(), nullable=False),
        sa.Column("config_hash", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id"],
            ["knowledge_base.id"],
            name=op.f("fk_content_version_knowledge_base_id_knowledge_base"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id", "knowledge_item_id"],
            ["knowledge_item.knowledge_base_id", "knowledge_item.id"],
            name=op.f("fk_content_version_knowledge_base_id_knowledge_item"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_content_version")),
        sa.UniqueConstraint(
            "knowledge_item_id",
            "normalized_checksum",
            "processing_version",
            "config_hash",
            name="uq_content_version_item_dedup",
        ),
        sa.UniqueConstraint(
            "knowledge_base_id", "id", name=op.f("uq_content_version_knowledge_base_id_id")
        ),
    )
    op.create_index(
        op.f("ix_content_version_knowledge_base_id"),
        "content_version",
        ["knowledge_base_id"],
    )

    op.create_table(
        "content_chunk",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("knowledge_base_id", sa.Uuid(), nullable=False),
        sa.Column("content_version_id", sa.Uuid(), nullable=False),
        sa.Column("start_offset", sa.Integer(), nullable=False),
        sa.Column("end_offset", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("search_vector", postgresql.TSVECTOR(), nullable=True),
        sa.Column("regconfig", sa.Text(), nullable=True),
        sa.Column("native_unit", sa.Text(), nullable=True),
        sa.Column("native_start", sa.Integer(), nullable=True),
        sa.Column("native_end", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "end_offset >= start_offset",
            name=op.f("ck_content_chunk_chunk_offsets_ordered"),
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id"],
            ["knowledge_base.id"],
            name=op.f("fk_content_chunk_knowledge_base_id_knowledge_base"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id", "content_version_id"],
            ["content_version.knowledge_base_id", "content_version.id"],
            name=op.f("fk_content_chunk_knowledge_base_id_content_version"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_content_chunk")),
        sa.UniqueConstraint(
            "content_version_id",
            "start_offset",
            name=op.f("uq_content_chunk_content_version_id_start_offset"),
        ),
    )
    op.create_index(
        op.f("ix_content_chunk_knowledge_base_id"), "content_chunk", ["knowledge_base_id"]
    )

    # Populate search_vector from the row's own regconfig + text at write time.
    op.execute(
        """
        CREATE FUNCTION mx_populate_search_vector() RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            NEW.search_vector :=
                to_tsvector(coalesce(NEW.regconfig, 'english')::regconfig, NEW.text);
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_content_chunk_search_vector
        BEFORE INSERT OR UPDATE ON content_chunk
        FOR EACH ROW EXECUTE FUNCTION mx_populate_search_vector();
        """
    )
    op.create_index(
        "ix_content_chunk_search_vector",
        "content_chunk",
        ["search_vector"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_content_chunk_search_vector", table_name="content_chunk")
    op.execute("DROP TRIGGER trg_content_chunk_search_vector ON content_chunk")
    op.execute("DROP FUNCTION mx_populate_search_vector()")
    op.drop_index(op.f("ix_content_chunk_knowledge_base_id"), table_name="content_chunk")
    op.drop_table("content_chunk")
    op.drop_index(op.f("ix_content_version_knowledge_base_id"), table_name="content_version")
    op.drop_table("content_version")
    op.drop_index(op.f("ix_knowledge_item_knowledge_base_id"), table_name="knowledge_item")
    op.drop_table("knowledge_item")
    op.drop_index(op.f("ix_source_knowledge_base_id"), table_name="source")
    op.drop_table("source")
    op.drop_index(op.f("ix_artifact_knowledge_base_id"), table_name="artifact")
    op.drop_table("artifact")
    op.drop_table("knowledge_base")
