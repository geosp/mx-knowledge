"""Knowledge-base application service (Phase 03 task 1.1, R1, D7).

Business logic lives here, not in route handlers (D7): the service is callable
without FastAPI. ``knowledge_base`` rows are the bases themselves - they carry no
``knowledge_base_id`` column, so this service is the one that legitimately runs
unscoped queries (the same precedent as the worker's base-language read); every
base-SCOPED operation still goes through the KB-filtered unit of work.

Existence checks back the API's not-found rule (R1): a request naming a
nonexistent base fails as not-found rather than returning an empty success.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select

from mx_knowledge.persistence.db import SessionProvider
from mx_knowledge.persistence.models import KnowledgeBase

DEFAULT_LANGUAGE = "english"


class KnowledgeBaseService:
    def __init__(self, db: SessionProvider) -> None:
        self._db = db

    async def create(self, *, name: str, language: str = DEFAULT_LANGUAGE) -> KnowledgeBase:
        async with self._db.session() as session:
            kb = KnowledgeBase(name=name, language=language)
            session.add(kb)
            await session.commit()
            return kb

    async def get(self, knowledge_base_id: uuid.UUID) -> KnowledgeBase | None:
        async with self._db.session() as session:
            return await session.get(KnowledgeBase, knowledge_base_id)

    async def exists(self, knowledge_base_id: uuid.UUID) -> bool:
        return await self.get(knowledge_base_id) is not None

    async def list(self, *, limit: int, offset: int) -> tuple[list[KnowledgeBase], int]:
        """One page of bases (stable order) and the total count."""
        async with self._db.session() as session:
            rows = list(
                await session.scalars(
                    select(KnowledgeBase)
                    .order_by(KnowledgeBase.created_at, KnowledgeBase.id)
                    .limit(limit)
                    .offset(offset)
                )
            )
            total = await session.scalar(select(func.count()).select_from(KnowledgeBase))
            return rows, int(total or 0)


__all__ = ["DEFAULT_LANGUAGE", "KnowledgeBaseService"]
