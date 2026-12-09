"""empty baseline

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-08 00:00:00.000000

The baseline establishes the alembic version table on a fresh database with no
schema changes of its own. The domain tables, the tsvector column and the GIN
FTS index arrive in task 2.2 as the first real revision after this baseline.
"""

from __future__ import annotations

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
