"""Shared pytest fixtures and integration helpers.

Offline tests use no fixtures that touch a service. Integration-marked tests get
a Postgres URL from config and a freshly migrated schema (task 5.2 wires the
matching CI service containers). Each test builds its own async engine inside a
single ``asyncio.run`` and disposes it, because asyncpg connections are bound to
the event loop that created them.

The ``_provider`` / ``_make_kb`` / ``_sha`` / ``_seed_item`` helpers are shared by
the integration tests (IN9); they were duplicated across the integration files and
reimplemented ``content_key`` inline. Import them with ``from conftest import ...``
(pytest puts this directory on ``sys.path``).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config

from mx_knowledge.config import get_settings
from mx_knowledge.persistence.db import SessionProvider, make_engine, make_session_factory
from mx_knowledge.persistence.models import (
    Artifact,
    ContentChunk,
    ContentVersion,
    KnowledgeBase,
    KnowledgeItem,
    Source,
)
from mx_knowledge.persistence.repository import KnowledgeBaseUnitOfWork
from mx_knowledge.storage.blobstore import BlobRef

REPO_ROOT = Path(__file__).resolve().parent.parent


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


@pytest.fixture(scope="session")
def db_url() -> str:
    return get_settings().database.url()


@pytest.fixture(scope="session")
def fresh_schema(db_url: str) -> Iterator[str]:
    """Reset the schema to a clean head once per integration session."""
    cfg = _alembic_config()
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield db_url


# --- shared integration helpers (IN9) ---


@asynccontextmanager
async def _provider(db_url: str) -> AsyncIterator[SessionProvider]:
    """Yield a SessionProvider on a dedicated engine, disposed at exit."""
    engine = make_engine(db_url)
    try:
        yield SessionProvider(make_session_factory(engine))
    finally:
        await engine.dispose()


def _sha(data: bytes) -> str:
    """The content-addressed checksum, via the blob-store contract (IN9)."""
    return BlobRef.from_bytes(data).checksum


async def _make_kb(provider: SessionProvider, language: str = "english") -> uuid.UUID:
    async with provider.session() as session:
        kb = KnowledgeBase(name=f"kb-{uuid.uuid4()}", language=language)
        session.add(kb)
        await session.commit()
        return kb.id


async def _seed_item(
    provider: SessionProvider, kb_id: uuid.UUID, text: str, config_hash: str
) -> dict[str, Any]:
    """Seed a full artifact→source→item→version→chunk chain in one base."""
    ref = BlobRef.from_bytes(text.encode())
    async with provider.session() as session:
        uow = KnowledgeBaseUnitOfWork.open(session, kb_id)
        artifact = Artifact(
            checksum=ref.checksum,
            storage_key=ref.key,
            content_type="text/plain",
            size_bytes=ref.size_bytes,
            status="present",
        )
        await uow.add(artifact)
        await session.flush()
        source = Source(artifact_id=artifact.id, origin="direct")
        await uow.add(source)
        await session.flush()
        item = KnowledgeItem(source_id=source.id, modality="text")
        await uow.add(item)
        await session.flush()
        version = ContentVersion(
            knowledge_item_id=item.id,
            normalized_checksum=ref.checksum,
            processing_version="v1",
            config_hash=config_hash,
        )
        await uow.add(version)
        await session.flush()
        chunk = ContentChunk(
            content_version_id=version.id,
            start_offset=0,
            end_offset=len(text),
            text=text,
            regconfig="english",
        )
        await uow.add(chunk)
        await session.commit()
        return {
            "artifact": artifact.id,
            "source": source.id,
            "item": item.id,
            "version": version.id,
            "chunk": chunk.id,
        }
