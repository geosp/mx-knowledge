"""Shared pytest fixtures.

Offline tests use no fixtures that touch a service. Integration-marked tests get
a Postgres URL from config and a freshly migrated schema (task 5.2 wires the
matching CI service containers). Each test builds its own async engine inside a
single ``asyncio.run`` and disposes it, because asyncpg connections are bound to
the event loop that created them.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from mx_knowledge.config import get_settings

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
