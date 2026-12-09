"""one knowledge item per source (effectively-once item creation, R6)

Revision ID: 0004_item_per_source
Revises: 0003_ingestion_job
Create Date: 2026-12-09 00:00:00.000000

Adds ``UNIQUE (knowledge_base_id, source_id)`` to ``knowledge_item`` so the item a
source produces is unique per base, enforced by the database. The ingestion activity
creates items with ``INSERT … ON CONFLICT`` so concurrent or retried runs converge on
one item - the DB-level half of "one artifact, one knowledge item" (R6/D9). A source
already existing with more than one item would fail the upgrade (there is none: this
runs before any ingestion writes).
"""

from __future__ import annotations

from alembic import op

revision = "0004_item_per_source"
down_revision = "0003_ingestion_job"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        op.f("uq_knowledge_item_knowledge_base_id_source_id"),
        "knowledge_item",
        ["knowledge_base_id", "source_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("uq_knowledge_item_knowledge_base_id_source_id"),
        "knowledge_item",
        type_="unique",
    )
