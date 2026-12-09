"""Offline tests for mandatory knowledge-base scoping (task 2.3, R1).

The DB-backed two-base isolation test is 3.3 (integration). Here we prove the
API contract that no unscoped access is possible, with a fake session so it runs
in the ordinary offline suite (R13).
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
from sqlalchemy.dialects.postgresql import insert as pg_insert

from mx_knowledge.persistence.models import Artifact, Source
from mx_knowledge.persistence.repository import (
    KnowledgeBaseScope,
    KnowledgeBaseScopeMismatch,
    KnowledgeBaseUnitOfWork,
    MissingKnowledgeBaseScope,
)


class _FakeSession:
    def __init__(self) -> None:
        self.added: list[Any] = []
        self.executed: list[Any] = []

    def add(self, entity: Any) -> None:
        self.added.append(entity)

    async def execute(self, stmt: Any) -> None:
        self.executed.append(stmt)


def _kb_id() -> uuid.UUID:
    return uuid.uuid4()


def _artifact_insert(*, knowledge_base_id: uuid.UUID) -> Any:
    # The shape the convergent registration builds: a scoped artifact row with an
    # ON CONFLICT clause, passed straight to the session (bypassing add()).
    return (
        pg_insert(Artifact)
        .values(
            id=uuid.uuid4(),
            knowledge_base_id=knowledge_base_id,
            checksum="deadbeef",
            storage_key="sha256/deadbeef",
            content_type="text/plain",
            size_bytes=8,
            status="pending",
        )
        .on_conflict_do_nothing(index_elements=["knowledge_base_id", "checksum"])
    )


def test_open_without_scope_raises() -> None:
    with pytest.raises(MissingKnowledgeBaseScope):
        KnowledgeBaseUnitOfWork.open(_FakeSession(), None)  # type: ignore[arg-type]


def test_scope_parse_rejects_none_and_bad_types() -> None:
    with pytest.raises(MissingKnowledgeBaseScope):
        KnowledgeBaseScope.parse(None)
    with pytest.raises(MissingKnowledgeBaseScope):
        KnowledgeBaseScope.parse(123)  # type: ignore[arg-type]


def test_scope_parse_accepts_uuid_and_str() -> None:
    kb = _kb_id()
    assert KnowledgeBaseScope.parse(kb).knowledge_base_id == kb
    assert KnowledgeBaseScope.parse(str(kb)).knowledge_base_id == kb


def test_add_stamps_missing_kb_id_from_scope() -> None:
    kb = _kb_id()
    uow = KnowledgeBaseUnitOfWork(_FakeSession(), KnowledgeBaseScope(kb))
    source = Source()
    # add is async; run it with a tiny driver without a real session.
    asyncio.run(uow.add(source))
    assert source.knowledge_base_id == kb


def test_add_rejects_entity_from_another_base() -> None:
    uow = KnowledgeBaseUnitOfWork(_FakeSession(), KnowledgeBaseScope(_kb_id()))
    foreign = Artifact(knowledge_base_id=_kb_id())
    with pytest.raises(KnowledgeBaseScopeMismatch):
        asyncio.run(uow.add(foreign))


def test_open_accepts_a_real_base_id() -> None:
    # The unit of work is the only supported path and it demands a base id.
    uow = KnowledgeBaseUnitOfWork.open(_FakeSession(), _kb_id())
    assert uow.scope.knowledge_base_id is not None


def test_execute_insert_refuses_a_statement_for_another_base() -> None:
    # Round-2 IM (scope): the ON-CONFLICT write path must honour the same
    # mandatory KB filter as every other write — a statement whose
    # knowledge_base_id is not the active scope is refused before it reaches the
    # session, so "no query path can omit the scope" holds for writes too.
    scope = _kb_id()
    session = _FakeSession()
    uow = KnowledgeBaseUnitOfWork(session, KnowledgeBaseScope(scope))
    stmt = _artifact_insert(knowledge_base_id=_kb_id())  # a different base
    with pytest.raises(KnowledgeBaseScopeMismatch):
        asyncio.run(uow.execute_insert(stmt))
    assert session.executed == []  # never dispatched


def test_execute_insert_accepts_a_statement_in_scope() -> None:
    scope = _kb_id()
    session = _FakeSession()
    uow = KnowledgeBaseUnitOfWork(session, KnowledgeBaseScope(scope))
    asyncio.run(uow.execute_insert(_artifact_insert(knowledge_base_id=scope)))
    assert len(session.executed) == 1
