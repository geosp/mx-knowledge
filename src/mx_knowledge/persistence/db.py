"""Async engine and session-factory plumbing.

The engine is built from the config DB URL (asyncpg). Nothing here opens a
connection on import; callers build a factory per process and pass sessions to
the knowledge-base-scoped unit of work in :mod:`mx_knowledge.persistence.repository`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from mx_knowledge.config import get_settings


def make_engine(url: str | None = None) -> AsyncEngine:
    return create_async_engine(url if url is not None else get_settings().database.url())


def make_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


class SessionProvider:
    """Yields an :class:`AsyncSession` from a configured factory."""

    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        self._factory = factory

    @classmethod
    def from_url(cls, url: str | None = None) -> SessionProvider:
        return cls(make_session_factory(make_engine(url)))

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self._factory() as session:
            yield session
