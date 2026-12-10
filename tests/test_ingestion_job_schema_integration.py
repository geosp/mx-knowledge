"""Ingestion-job schema integration tests (task 1.3). Run under -m integration.

Prove the migration's contract, not just that it applies: the caller idempotency
key is UNIQUE per base (not merely indexed), the same key is reusable across bases,
a repeat within one base is refused, and content_version carries the FK to the job
that produced it (R15's ready-searchability source).
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from conftest import _make_kb, _provider
from mx_knowledge.persistence.models import IngestionJob
from mx_knowledge.persistence.repository import KnowledgeBaseUnitOfWork

pytestmark = pytest.mark.integration


async def _add_job(provider, kb: uuid.UUID, key: str, *, expect_error: bool = False) -> None:
    async with provider.session() as session:
        uow = KnowledgeBaseUnitOfWork.open(session, kb)
        job = IngestionJob(
            idempotency_key=key,
            content_type="text/markdown",
            storage_key="sha256/abc",
            checksum="abc",
            size_bytes=3,
        )
        await uow.add(job)
        try:
            await uow.commit()
        except IntegrityError:
            if not expect_error:
                raise


def test_idempotency_key_unique_per_base_is_not_merely_indexed(
    db_url: str, fresh_schema: str
) -> None:
    async def run() -> None:
        async with _provider(db_url) as provider:
            # A UNIQUE index must cover both columns (an ordinary index would fail).
            unique_cols = await _unique_index_covers(provider, "ingestion_job")
            assert unique_cols is not None, "no UNIQUE index on the idempotency key"
            covered = set(unique_cols)
            assert {"knowledge_base_id", "idempotency_key"} <= covered

            # The same key in two bases is fine; a repeat in one base is refused.
            kb_a = await _make_kb(provider)
            kb_b = await _make_kb(provider)
            await _add_job(provider, kb_a, "dup-key")
            await _add_job(provider, kb_b, "dup-key")  # different base -> allowed
            await _add_job(provider, kb_a, "dup-key", expect_error=True)  # same base -> refused

            async with provider.session() as session:
                total = await session.scalar(
                    select(func.count())
                    .select_from(IngestionJob)
                    .where(IngestionJob.knowledge_base_id.in_([kb_a, kb_b]))
                )
                assert total == 2

    asyncio.run(run())


async def _unique_index_covers(provider, table: str) -> tuple[str, ...] | None:
    async with provider.session() as session:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT i.indkey::text, ix.relname
                    FROM pg_index i
                    JOIN pg_class t ON t.oid = i.indrelid
                    JOIN pg_class ix ON ix.oid = i.indexrelid
                    WHERE t.relname = :table AND i.indisunique
                    """
                ),
                {"table": table},
            )
        ).all()
    # Find the unique index whose columns include both knowledge_base_id and
    # idempotency_key by resolving the attnums against pg_attribute.
    for _indkey, index_name in rows:
        cols = await _columns_for_index(provider, index_name)
        if {"knowledge_base_id", "idempotency_key"} <= set(cols):
            return cols
    return None


async def _columns_for_index(provider, index_name: str) -> list[str]:
    async with provider.session() as session:
        result = await session.execute(
            text(
                """
                SELECT a.attname
                FROM pg_index i
                JOIN pg_class ix ON ix.oid = i.indexrelid
                JOIN pg_attribute a ON a.attrelid = i.indrelid
                     AND a.attnum = ANY (i.indkey::int[])
                WHERE ix.relname = :index_name
                """
            ),
            {"index_name": index_name},
        )
        return [row[0] for row in result]


def test_content_version_records_its_ingestion_job_fk(db_url: str, fresh_schema: str) -> None:
    async def run() -> None:
        async with _provider(db_url) as provider, provider.session() as session:
            fk_count = await session.scalar(
                text(
                    """
                    SELECT count(*)
                    FROM pg_constraint c
                    JOIN pg_attribute a
                      ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey)
                    WHERE c.contype = 'f'
                      AND c.conrelid = 'content_version'::regclass
                      AND a.attname = 'ingestion_job_id'
                    """
                )
            )
            assert fk_count and fk_count >= 1

    asyncio.run(run())
