"""Application-service tests (Phase 03 task 1.1 verify: services callable without FastAPI).

These drive the services directly - no web server in the loop (D7) - against a
live Postgres. They prove the KB lifecycle service, the item/version/chunk
browsing service (scoped: cross-base reads read as missing, R1), and the
ingestion service's read + cancel-by-id operations (R8) all work below the API.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import update as sa_update

from conftest import _make_kb, _NoopClient, _provider, _seed_item
from mx_knowledge.ingestion.service import IngestionService
from mx_knowledge.knowledge_bases.service import KnowledgeBaseService
from mx_knowledge.knowledge_items.service import KnowledgeItemService
from mx_knowledge.persistence.models import IngestionJob
from mx_knowledge.persistence.repository import MissingKnowledgeBaseScope
from mx_knowledge.readiness import ReadinessService
from mx_knowledge.storage.memory import InMemoryBlobStore

pytestmark = pytest.mark.integration


def test_knowledge_base_service_lifecycle(db_url: str, fresh_schema: str) -> None:
    async def run() -> None:
        async with _provider(db_url) as provider:
            svc = KnowledgeBaseService(provider)
            kb = await svc.create(name="alpha", language="english")
            other = await svc.create(name="beta", language="spanish")

            fetched = await svc.get(kb.id)
            assert fetched is not None and fetched.name == "alpha"
            assert await svc.exists(kb.id) is True
            assert await svc.exists(uuid.uuid4()) is False

            page, total = await svc.list(limit=1, offset=0)
            assert len(page) == 1
            assert total >= 2
            # Page the whole table: stable, disjoint pages, both new bases in it.
            # (The suite shares one schema, so the total is the DB's, not this
            # test's - pagination consistency is what is being asserted.)
            seen: list[uuid.UUID] = []
            offset = 0
            while offset < total:
                rows, _ = await svc.list(limit=2, offset=offset)
                assert len(rows) >= 1
                seen.extend(r.id for r in rows)
                offset += 2
            assert len(seen) == total  # no dupes across pages
            assert {kb.id, other.id} <= set(seen)

    asyncio.run(run())


def test_item_browsing_service_is_kb_scoped(db_url: str, fresh_schema: str) -> None:
    async def run() -> None:
        async with _provider(db_url) as provider:
            kb_a = await _make_kb(provider)
            kb_b = await _make_kb(provider)
            a = await _seed_item(provider, kb_a, "alpha browsable content", "cfg-a")
            b = await _seed_item(provider, kb_b, "beta browsable content", "cfg-b")
            svc = KnowledgeItemService(provider)

            items, total = await svc.list_items(knowledge_base_id=kb_a, limit=10, offset=0)
            assert total == 1 and [i.id for i in items] == [a["item"]]

            assert await svc.get_item(knowledge_base_id=kb_a, item_id=a["item"]) is not None
            # R1/1.3: base B's item reads as MISSING from base A, never as found.
            assert await svc.get_item(knowledge_base_id=kb_a, item_id=b["item"]) is None

            versions, vtotal = await svc.list_versions(
                knowledge_base_id=kb_a, item_id=a["item"], limit=10, offset=0
            )
            assert versions is not None and vtotal == 1
            # No job owns this seeded version, so it reports no readiness state (R15 view).
            assert versions[0].id == a["version"] and versions[0].ingestion_job_state is None
            assert (
                await svc.list_versions(
                    knowledge_base_id=kb_a, item_id=b["item"], limit=10, offset=0
                )
                is None
            )

            chunks, ctotal = await svc.list_chunks(
                knowledge_base_id=kb_a,
                item_id=a["item"],
                version_id=a["version"],
                limit=10,
                offset=0,
            )
            assert chunks is not None and ctotal == 1
            assert chunks[0].knowledge_item_id == a["item"]
            text_a = "alpha browsable content"
            assert chunks[0].text == text_a
            assert chunks[0].start_offset == 0 and chunks[0].end_offset == len(text_a)
            # R3: precision the import never supplied stays absent.
            assert chunks[0].native_unit is None
            assert (
                await svc.list_chunks(
                    knowledge_base_id=kb_a,
                    item_id=a["item"],
                    version_id=b["version"],
                    limit=10,
                    offset=0,
                )
                is None
            )

            view = await svc.get_chunk(knowledge_base_id=kb_a, chunk_id=a["chunk"])
            assert view is not None and view.knowledge_item_id == a["item"]
            assert view.content_version_id == a["version"]
            assert await svc.get_chunk(knowledge_base_id=kb_a, chunk_id=b["chunk"]) is None

            with pytest.raises(MissingKnowledgeBaseScope):
                await svc.list_items(knowledge_base_id=None, limit=10, offset=0)

    asyncio.run(run())


def test_version_chunk_ownership_is_a_service_rule(db_url: str, fresh_schema: str) -> None:
    # N2/D7: the version->item relationship is enforced inside the service, so a
    # same-base version asked for under the WRONG item reads as missing on the service
    # seam itself (not only when a handler checks it).
    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)
            first = await _seed_item(provider, kb, "first item content", "cfg-1")
            second = await _seed_item(provider, kb, "second item content", "cfg-2")
            svc = KnowledgeItemService(provider)

            # get_version is a standalone primitive: the version resolves on its own.
            version = await svc.get_version(knowledge_base_id=kb, version_id=first["version"])
            assert version is not None and version.knowledge_item_id == first["item"]

            # Right item: chunks are present.
            ok, ok_total = await svc.list_chunks(
                knowledge_base_id=kb,
                item_id=first["item"],
                version_id=first["version"],
                limit=10,
                offset=0,
            )
            assert ok is not None and ok_total == 1
            # Same base, WRONG item: the service enforces the parent relationship.
            assert (
                await svc.list_chunks(
                    knowledge_base_id=kb,
                    item_id=second["item"],
                    version_id=first["version"],
                    limit=10,
                    offset=0,
                )
                is None
            )

    asyncio.run(run())


def test_ingestion_service_status_and_cancel_by_id(db_url: str, fresh_schema: str) -> None:
    async def run() -> None:
        async with _provider(db_url) as provider:
            service = IngestionService(
                db=provider,
                store=InMemoryBlobStore(),
                client=_NoopClient(),  # type: ignore[arg-type]
                task_queue="q",  # type: ignore[arg-type]
            )
            kb = await _make_kb(provider)
            outcome = await service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="svc-status",
                data=b"observable through the status service",
                content_type="text/plain",
            )
            job = await service.get_job(knowledge_base_id=str(kb), job_id=str(outcome.job_id))
            assert job is not None and job.state == "queued"

            # cancel addressed by the stable job id settles the job (R8) through the
            # one CAS path shared with cancel-by-key.
            reported = await service.cancel_job_by_id(
                knowledge_base_id=str(kb), job_id=str(outcome.job_id)
            )
            assert reported == "cancelled"
            job = await service.get_job(knowledge_base_id=str(kb), job_id=str(outcome.job_id))
            assert job is not None and job.state == "cancelled"

            assert (
                await service.cancel_job_by_id(knowledge_base_id=str(kb), job_id=str(uuid.uuid4()))
                is None
            )
            assert (
                await service.get_job(knowledge_base_id=str(uuid.uuid4()), job_id=str(job.id))
                is None
            )

    asyncio.run(run())


def test_cancel_by_id_shares_the_committed_state_cas(db_url: str, fresh_schema: str) -> None:
    # A job already `ready` cannot be cancelled by id either: the shared CAS loses
    # and the committed state is reported (P02-R3-M2 semantics, R8).
    async def run() -> None:
        async with _provider(db_url) as provider:
            service = IngestionService(
                db=provider,
                store=InMemoryBlobStore(),
                client=_NoopClient(),  # type: ignore[arg-type]
                task_queue="q",  # type: ignore[arg-type]
            )
            kb = await _make_kb(provider)
            outcome = await service.stage_and_start(
                knowledge_base_id=str(kb),
                idempotency_key="svc-race",
                data=b"already completed",
                content_type="text/plain",
            )
            async with provider.session() as session:
                await session.execute(
                    sa_update(IngestionJob)
                    .where(IngestionJob.id == outcome.job_id)
                    .values(state="ready")
                )
                await session.commit()
            reported = await service.cancel_job_by_id(
                knowledge_base_id=str(kb), job_id=str(outcome.job_id)
            )
            assert reported == "ready"

    asyncio.run(run())


def test_readiness_service_probe_succeeds_on_the_live_database(
    db_url: str, fresh_schema: str
) -> None:
    # P03-M1: the /ready probe lives in a service callable without FastAPI.
    async def run() -> None:
        async with _provider(db_url) as provider:
            await ReadinessService(provider).check()  # must not raise

    asyncio.run(run())
