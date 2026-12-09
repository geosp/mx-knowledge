"""add the durable ingestion_job table and content_version.ingestion_job_id

Revision ID: 0003_ingestion_job
Revises: 0002_schema
Create Date: 2026-12-09 00:00:00.000000

Creates the ``ingestion_job`` table (task 1.3): the durable, observable record of
one import (R8, R9) - its state, the caller idempotency key UNIQUE per base, the
content-addressed artifact ref the workflow was started with, and the nullable
``artifact_id`` / ``knowledge_item_id`` refs set by the activities. Adds a nullable
``content_version.ingestion_job_id`` FK recording which job produced each version,
the single-valued source of a version's ready-searchability (R15, D6).

The state CHECK mirrors the ingestion state machine (ingestion/state.py); keep it
in step with ``JOB_STATES`` if a state is ever added. The job's composite FKs and
the ``content_version`` -> ``ingestion_job`` FK are knowledge-base-scoped, so a
reference can never cross bases (R1).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_ingestion_job"
down_revision = "0002_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ingestion_job",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("knowledge_base_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("checksum", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("artifact_id", sa.Uuid(), nullable=True),
        sa.Column("knowledge_item_id", sa.Uuid(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "state IN ('queued','processing','ready','failed','cancelled')",
            name=op.f("ck_ingestion_job_state"),
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id"],
            ["knowledge_base.id"],
            name=op.f("fk_ingestion_job_knowledge_base_id_knowledge_base"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id", "artifact_id"],
            ["artifact.knowledge_base_id", "artifact.id"],
            name=op.f("fk_ingestion_job_knowledge_base_id_artifact"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id", "knowledge_item_id"],
            ["knowledge_item.knowledge_base_id", "knowledge_item.id"],
            name=op.f("fk_ingestion_job_knowledge_base_id_knowledge_item"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ingestion_job")),
        sa.UniqueConstraint(
            "knowledge_base_id",
            "idempotency_key",
            name=op.f("uq_ingestion_job_knowledge_base_id_idempotency_key"),
        ),
        sa.UniqueConstraint(
            "knowledge_base_id", "id", name=op.f("uq_ingestion_job_knowledge_base_id_id")
        ),
    )
    op.create_index(
        op.f("ix_ingestion_job_knowledge_base_id"), "ingestion_job", ["knowledge_base_id"]
    )

    # The creating job each version records (R15's ready-searchability source).
    op.add_column(
        "content_version",
        sa.Column("ingestion_job_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_content_version_knowledge_base_id_ingestion_job"),
        "content_version",
        "ingestion_job",
        ["knowledge_base_id", "ingestion_job_id"],
        ["knowledge_base_id", "id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_content_version_knowledge_base_id_ingestion_job"),
        "content_version",
        type_="foreignkey",
    )
    op.drop_column("content_version", "ingestion_job_id")
    op.drop_index(op.f("ix_ingestion_job_knowledge_base_id"), table_name="ingestion_job")
    op.drop_table("ingestion_job")
