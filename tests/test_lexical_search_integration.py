"""Lexical search integration tests (Phase 03 tasks 2.1/2.2 verify).

English relevance fixtures check ordering + evidence fields; a fixture asserts a
version whose ingestion job is not ``ready`` returns no hits (R15); the result
count is bounded and rank ties are stably ordered on ``content_chunk.id``. All
readiness is exercised through data (the job row the version points at), so no
Temporal environment is needed here - the end-to-end spine path is covered in
``test_ingestion_spine_integration.py`` and, through the API, in
``test_api_integration.py``.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import update as sa_update

from conftest import _make_kb, _provider, _seed_searchable_item
from mx_knowledge.persistence.models import ContentChunk, IngestionJob
from mx_knowledge.persistence.repository import KnowledgeBaseUnitOfWork
from mx_knowledge.retrieval.lexical import LexicalSearchService

pytestmark = pytest.mark.integration

_HOT = ("Quantum entanglement is nonlocal. " * 12).strip()
_COLD = "A single distant mention of quantum entanglement appears here."


def test_ready_content_search_is_ranked_with_evidence(db_url: str, fresh_schema: str) -> None:
    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)
            hot = await _seed_searchable_item(provider, kb, _HOT, "cfg-hot")
            cold = await _seed_searchable_item(provider, kb, _COLD, "cfg-cold")
            svc = LexicalSearchService(provider)

            hits = await svc.search(knowledge_base_id=kb, query="quantum entanglement", limit=10)
            # Rank: the term-dense chunk must lead the single-mention chunk.
            assert [h.chunk_id for h in hits[:2]] == [hot["chunk"], cold["chunk"]]
            assert hits[0].score >= hits[1].score

            # Evidence (R15/R3): chunk text, owning ids, exact source span, and no
            # native-unit precision invented for a text import.
            hit = hits[0]
            assert hit.knowledge_item_id == hot["item"]
            assert hit.content_version_id == hot["version"]
            assert hit.text == _HOT
            assert (hit.start_offset, hit.end_offset) == (0, len(_HOT))
            assert hit.text[hit.start_offset : hit.end_offset] == _HOT
            assert hit.native_unit is None and hit.native_start is None and hit.native_end is None

    asyncio.run(run())


def test_versions_without_a_ready_job_return_no_hits(db_url: str, fresh_schema: str) -> None:
    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)
            ready = await _seed_searchable_item(
                provider, kb, "cartography of tidal currents", "cfg-ready", job_state="ready"
            )
            processing = await _seed_searchable_item(
                provider,
                kb,
                "cartography of wind currents",
                "cfg-processing",
                job_state="processing",
            )
            orphaned = await _seed_searchable_item(
                provider, kb, "cartography of storm currents", "cfg-orphan", job_state=None
            )
            svc = LexicalSearchService(provider)

            hits = await svc.search(knowledge_base_id=kb, query="cartography currents", limit=10)
            # R15: neither the not-yet-ready job's version nor a version no job owns.
            assert [h.chunk_id for h in hits] == [ready["chunk"]]

            # The same version becomes searchable the moment its job reaches ready.
            async with provider.session() as session:
                await session.execute(
                    sa_update(IngestionJob)
                    .where(IngestionJob.id == processing["job"])
                    .values(state="ready")
                )
                await session.commit()
            hits = await svc.search(knowledge_base_id=kb, query="cartography currents", limit=10)
            assert {h.chunk_id for h in hits} == {ready["chunk"], processing["chunk"]}
            assert orphaned["chunk"] not in {h.chunk_id for h in hits}

    asyncio.run(run())


@pytest.mark.parametrize("state", ["queued", "processing", "failed", "cancelled"])
def test_every_non_ready_job_state_is_not_searchable(
    db_url: str, fresh_schema: str, state: str
) -> None:
    # N10: the ready-only SQL predicate must exclude EVERY non-ready state, not just
    # the `processing` case the other fixture covers. A predicate that slipped to
    # include failed/cancelled/queued versions would turn one of these into a hit.
    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)
            ready = await _seed_searchable_item(
                provider, kb, "harbor currents chart alpha", "cfg-r", job_state="ready"
            )
            gated = await _seed_searchable_item(
                provider, kb, "harbor currents chart beta", "cfg-g", job_state=state
            )
            svc = LexicalSearchService(provider)

            hits = await svc.search(knowledge_base_id=kb, query="harbor currents chart", limit=10)
            # The query matches both rows (shared terms); only the ready one appears.
            assert [h.chunk_id for h in hits] == [ready["chunk"]]
            assert gated["chunk"] not in {h.chunk_id for h in hits}

    asyncio.run(run())


def test_results_are_bounded_and_stably_ordered(db_url: str, fresh_schema: str) -> None:
    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)
            same = "lighthouse keepers polish the great lens nightly"
            seed = await _seed_searchable_item(provider, kb, same, "cfg-1")
            # A second chunk row with the SAME text on the same version: the trigger
            # builds an identical search_vector, so the two rows are a guaranteed
            # ts_rank tie - the fixture the chunk-id tiebreaker exists for.
            async with provider.session() as session:
                uow = KnowledgeBaseUnitOfWork.open(session, kb)
                twin = ContentChunk(
                    content_version_id=seed["version"],
                    start_offset=len(same),
                    end_offset=len(same) + 1,
                    text=same,
                    regconfig="english",
                )
                await uow.add(twin)
                await session.commit()

            svc = LexicalSearchService(provider)
            run1 = await svc.search(knowledge_base_id=kb, query="lighthouse lens", limit=10)
            run2 = await svc.search(knowledge_base_id=kb, query="lighthouse lens", limit=10)
            # Identical rank → the order comes from the id tiebreaker and is stable.
            assert [h.chunk_id for h in run1] == [h.chunk_id for h in run2]
            assert {h.chunk_id for h in run1} == {seed["chunk"], twin.id}
            assert run1[0].score == run1[1].score
            assert run1[0].chunk_id == min(seed["chunk"], twin.id)

            bounded = await svc.search(knowledge_base_id=kb, query="lighthouse lens", limit=1)
            assert len(bounded) == 1

    asyncio.run(run())


def test_search_never_returns_another_bases_chunks(db_url: str, fresh_schema: str) -> None:
    # The repository-level half of R12; the API half is test_api_integration.py.
    text = "signal fires guide the harbor at night"

    async def run() -> None:
        async with _provider(db_url) as provider:
            kb_a = await _make_kb(provider)
            kb_b = await _make_kb(provider)
            a = await _seed_searchable_item(provider, kb_a, text, "cfg-a")
            b = await _seed_searchable_item(provider, kb_b, text, "cfg-b")
            svc = LexicalSearchService(provider)

            hits = await svc.search(knowledge_base_id=kb_a, query="signal harbor", limit=10)
            assert [h.chunk_id for h in hits] == [a["chunk"]]
            assert b["chunk"] not in [h.chunk_id for h in hits]

            # A base that was never created searches empty, leaking nothing (R1).
            assert (
                await svc.search(knowledge_base_id=uuid.uuid4(), query="signal harbor", limit=10)
                == []
            )

    asyncio.run(run())
