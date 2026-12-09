"""Declarative base, naming convention, and shared column mixins.

The naming convention gives every constraint a stable, predictable name so
Alembic autogenerate and the hand-written migrations agree, and so a rename or
drop is unambiguous on PostgreSQL (which otherwise assigns opaque names).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import MetaData, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    # table-scoped so the knowledge_base_id index (present on five tables) and
    # other same-named columns never collide on PostgreSQL, where index names are
    # unique per schema.
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class UUIDPkMixin:
    """A UUID primary key, generated client-side so an id is known pre-flush."""

    id: Mapped[uuid.UUID] = mapped_column(default=uuid.uuid4, primary_key=True)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)


__all__ = ["Base", "NAMING_CONVENTION", "TimestampMixin", "UUIDPkMixin"]
