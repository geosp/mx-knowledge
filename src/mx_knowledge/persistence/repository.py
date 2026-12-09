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
from typing import Any, Protocol, TypeVar

from sqlalchemy import Insert, Update, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute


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

    async def find_column(
        self, column: InstrumentedAttribute[Any], **filters: object
    ) -> object | None:
        """Read one scoped scalar value, bypassing the identity-mapped entity.

        Reads the column directly (``SELECT column …``) rather than loading the ORM
        object, so the value is the one the database actually holds. A compare-and-set
        that loses still runs ``UPDATE … WHERE state IN (…)`` and matches zero rows, but
        SQLAlchemy's automatic *evaluate* synchronization has already rewritten any
        identity-mapped object to the value that update tried to write (with the factory's
        ``expire_on_commit=False`` it survives the commit). A follow-up ``find`` would
        then return that stale object; a scalar read returns the committed truth. Used by
        ``cancel_job`` to report the real state after it loses the race (P02-R3-M2).
        """
        stmt = (
            select(column)
            .filter_by(knowledge_base_id=self._scope.knowledge_base_id, **filters)
            .limit(1)
        )
        result = await self._session.execute(stmt)
        return result.scalars().first()

    async def flush(self) -> None:
        await self._session.flush()

    def _assert_write_scope(self, stmt: Insert | Update) -> dict[str, Any]:
        """Return the statement's bound params, refusing a write outside the scope.

        The mandatory KB filter (R1) applies to writes as well as reads: the
        statement must bind ``knowledge_base_id`` equal to this scope, checked
        before it reaches the session. Shared by every Core write path so the
        guard is a single implementation (it must not drift between insert and
        update paths).
        """
        # SQLAlchemy's PG dialect factory is an untyped boundary; compile only to
        # read the bound knowledge_base_id value. An INSERT binds it as
        # ``knowledge_base_id``; an UPDATE's WHERE clause may bind it under a suffix
        # (``knowledge_base_id_1``), so every bound knowledge_base_id value must be
        # the scope (and at least one must be present).
        params = stmt.compile(dialect=postgresql.dialect()).params  # type: ignore[no-untyped-call]
        if not isinstance(params, dict):
            raise KnowledgeBaseScopeMismatch("refusing a write with no readable scope binding")
        kb_keys = [
            key
            for key in params
            if key == "knowledge_base_id" or key.startswith("knowledge_base_id_")
        ]
        if not kb_keys or any(params[key] != self._scope.knowledge_base_id for key in kb_keys):
            raise KnowledgeBaseScopeMismatch(
                "refusing a write whose knowledge_base_id does not match the scope"
            )
        return params

    async def execute_insert(self, stmt: Insert) -> None:
        """Execute a single-row Core ``INSERT`` on the scoped session.

        This is the write path used for the convergent ``INSERT … ON CONFLICT``
        artifact insert (D9), which cannot go through :meth:`add` because that
        would lose the ``ON CONFLICT`` clause. The mandatory KB filter for writes
        (R1 / Task 2.3) is enforced by :meth:`_assert_write_scope`.
        """
        self._assert_write_scope(stmt)
        await self._session.execute(stmt)

    async def execute_insert_returning_value(self, stmt: Insert) -> object | None:
        """Like :meth:`execute_insert` but return the first ``RETURNING`` value.

        Used by the ``INSERT … ON CONFLICT DO NOTHING RETURNING id`` job insert to
        tell the row-insert winner (a value is returned) from a loser (no row). The
        same mandatory KB filter applies before the statement reaches the session.
        """
        self._assert_write_scope(stmt)
        result = await self._session.execute(stmt)
        row = result.first()
        return row[0] if row is not None else None

    async def execute_update(self, stmt: Update) -> int:
        """Execute a Core ``UPDATE`` on the scoped session; return the row count.

        The KB filter (R1) is enforced the same way as the insert path, so no write
        path bypasses the scope. Used for the compare-and-set job-state transitions,
        which return a row count the caller checks to detect a concurrent change.
        """
        self._assert_write_scope(stmt)
        result = await self._session.execute(stmt)
        # Core UPDATE/DELETE returns a CursorResult with a row count; the async
        # execute is typed as the generic Result, so read rowcount defensively.
        return int(getattr(result, "rowcount", 0) or 0)

    async def commit(self) -> None:
        await self._session.commit()


__all__ = [
    "KnowledgeBaseScope",
    "KnowledgeBaseScopeMismatch",
    "KnowledgeBaseUnitOfWork",
    "MissingKnowledgeBaseScope",
    "Scoped",
]
