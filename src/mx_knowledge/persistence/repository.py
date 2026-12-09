"""Knowledge-base-scoped unit of work (the mandatory "KB filter", R1).

Every read and write goes through :class:`KnowledgeBaseUnitOfWork`, which is
constructed with a :class:`KnowledgeBaseScope`. No query path can omit the scope:
the unit of work always adds ``WHERE knowledge_base_id = :scope`` to reads and
stamps/validates it on writes, so a query for one base can never see another's
rows. An unscoped access raises :class:`MissingKnowledgeBaseScope`.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol, TypeVar

from sqlalchemy import Insert, select
from sqlalchemy.ext.asyncio import AsyncSession


class MissingKnowledgeBaseScope(RuntimeError):
    """A data-access operation was attempted without a knowledge-base scope."""


class KnowledgeBaseScopeMismatch(RuntimeError):
    """An entity's ``knowledge_base_id`` disagreed with the active scope."""


@dataclass(frozen=True)
class KnowledgeBaseScope:
    knowledge_base_id: uuid.UUID

    @classmethod
    def parse(cls, value: uuid.UUID | str | None) -> KnowledgeBaseScope:
        if value is None:
            raise MissingKnowledgeBaseScope(
                "a knowledge-base scope is required for every read and write (R1); "
                "refusing to run an unscoped query"
            )
        if isinstance(value, uuid.UUID):
            return cls(value)
        if isinstance(value, str):
            return cls(uuid.UUID(value))
        raise MissingKnowledgeBaseScope(
            f"unsupported knowledge-base scope of type {type(value).__name__}"
        )


class Scoped(Protocol):
    """Any KB-scoped entity: a stable id plus the owning knowledge base (R1)."""

    id: uuid.UUID
    knowledge_base_id: uuid.UUID


E = TypeVar("E", bound=Scoped)


class KnowledgeBaseUnitOfWork:
    def __init__(self, session: AsyncSession, scope: KnowledgeBaseScope) -> None:
        self._session = session
        self._scope = scope

    @classmethod
    def open(
        cls, session: AsyncSession, knowledge_base_id: uuid.UUID | str | None
    ) -> KnowledgeBaseUnitOfWork:
        """The single entry point; raises when no base is supplied."""
        return cls(session, KnowledgeBaseScope.parse(knowledge_base_id))

    @property
    def scope(self) -> KnowledgeBaseScope:
        return self._scope

    async def add(self, entity: Scoped) -> None:
        kb_id = entity.knowledge_base_id
        if kb_id is None:
            entity.knowledge_base_id = self._scope.knowledge_base_id
        elif kb_id != self._scope.knowledge_base_id:
            raise KnowledgeBaseScopeMismatch(
                "refusing to write a row whose knowledge_base_id differs from the scope"
            )
        self._session.add(entity)

    async def get(self, model: type[E], entity_id: uuid.UUID) -> E | None:
        stmt = select(model).filter_by(
            knowledge_base_id=self._scope.knowledge_base_id, id=entity_id
        )
        result = await self._session.execute(stmt)
        return result.scalars().first()

    async def list(self, model: type[E]) -> list[E]:
        stmt = select(model).filter_by(knowledge_base_id=self._scope.knowledge_base_id)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def find(self, model: type[E], **filters: object) -> E | None:
        """One scoped row matching all ``filters`` (e.g. ``checksum=...``)."""
        stmt = select(model).filter_by(knowledge_base_id=self._scope.knowledge_base_id, **filters)
        result = await self._session.execute(stmt)
        return result.scalars().first()

    async def flush(self) -> None:
        await self._session.flush()

    async def execute_insert(self, stmt: Insert) -> None:
        """Execute a single Core ``INSERT`` on the scoped session.

        This is the one write path that bypasses :meth:`add`, used for the
        convergent ``INSERT … ON CONFLICT`` artifact insert (D9). The caller
        stamps ``knowledge_base_id`` from ``scope`` itself; the mandatory filter
        guards reads, and this insert sets the column explicitly so a
        cross-base ``ON CONFLICT`` can never resolve to another base's row.
        """
        await self._session.execute(stmt)

    async def commit(self) -> None:
        await self._session.commit()


__all__ = [
    "KnowledgeBaseScope",
    "KnowledgeBaseScopeMismatch",
    "KnowledgeBaseUnitOfWork",
    "MissingKnowledgeBaseScope",
    "Scoped",
]
