"""API contract tests over HTTP (Phase 03 task 1.2 verify, R10/R16/R6/R5/R8/R1/R12).

The full vertical slice runs together: FastAPI app + application services +
Temporal time-skipping environment + worker + Postgres + in-memory object
store - exercised through httpx's ASGI transport so requests travel the real
routing/validation stack (no live sockets, no lifespan: the Temporal client is
injected). One event loop per test, as everywhere in this suite.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from conftest import _make_kb, _NoopClient, _provider, activity_defs, default_activities
from mx_knowledge.activities.ingestion import IngestionActivities
from mx_knowledge.api.app import create_app
from mx_knowledge.api.deps import get_items_service
from mx_knowledge.config import (
    DatabaseSettings,
    IngestionSettings,
    ObjectStoreSettings,
    Settings,
    TemporalSettings,
)
from mx_knowledge.knowledge_items.service import KnowledgeItemService
from mx_knowledge.persistence.db import SessionProvider
from mx_knowledge.persistence.models import IngestionJob
from mx_knowledge.storage.memory import InMemoryBlobStore
from mx_knowledge.workers.ingestion_worker import WORKFLOWS

pytestmark = pytest.mark.integration


@dataclass
class _Ctx:
    client: httpx.AsyncClient
    provider: SessionProvider


@contextlib.asynccontextmanager
async def _api(
    db_url: str,
    *,
    max_body_bytes: int = 10 * 1024 * 1024,
    build_activities: Callable[
        [SessionProvider, InMemoryBlobStore], IngestionActivities
    ] = default_activities,
) -> AsyncIterator[_Ctx]:
    """App + spine in one loop; the Temporal client is injected (no lifespan needed)."""
    async with _provider(db_url) as provider:
        store = InMemoryBlobStore()
        env = await WorkflowEnvironment.start_time_skipping()
        try:
            activities = build_activities(provider, store)
            # The service derives its queue from settings, so point the prefix at
            # a per-test queue the worker listens on (mirrors d3's env-prefix rule).
            queue_prefix = f"api-{uuid.uuid4()}"
            worker = Worker(
                env.client,
                task_queue=f"{queue_prefix}-ingestion",
                workflows=WORKFLOWS,
                activities=activity_defs(activities),
            )
            settings = Settings(
                database=DatabaseSettings(),
                object_store=ObjectStoreSettings(),
                temporal=TemporalSettings(queue_prefix=queue_prefix),
                ingestion=IngestionSettings(max_request_body_bytes=max_body_bytes),
            )
            async with worker:
                app = create_app(
                    settings=settings, db=provider, store=store, temporal_client=env.client
                )
                transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
                async with httpx.AsyncClient(
                    transport=transport, base_url="http://api", timeout=60
                ) as client:
                    yield _Ctx(client=client, provider=provider)
        finally:
            await env.shutdown()


def _kb_header(kb: uuid.UUID | str) -> dict[str, str]:
    return {"X-Knowledge-Base": str(kb)}


async def _create_base(client: httpx.AsyncClient, name: str = "kb") -> uuid.UUID:
    response = await client.post("/v1/knowledge-bases", json={"name": name})
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["id"])


async def _post_ingestion(
    client: httpx.AsyncClient,
    kb: uuid.UUID,
    *,
    key: str,
    data: bytes,
    content_type: str = "text/plain",
) -> httpx.Response:
    return await client.post(
        "/v1/ingestions",
        headers={**_kb_header(kb), "Idempotency-Key": key, "Content-Type": content_type},
        content=data,
    )


async def _wait_state(
    client: httpx.AsyncClient, kb: uuid.UUID, job_id: str, wanted: str = "ready"
) -> dict[str, Any]:
    """Poll the status endpoint over HTTP until the job settles (progress is R9)."""
    deadline = asyncio.get_event_loop().time() + 90
    while asyncio.get_event_loop().time() < deadline:
        response = await client.get(f"/v1/ingestions/{job_id}", headers=_kb_header(kb))
        assert response.status_code == 200, response.text
        body = response.json()
        if body["state"] in {wanted, "failed", "cancelled"}:
            return body
        await asyncio.sleep(0.05)
    raise AssertionError(f"job {job_id} never reached {wanted}")


async def _job_count(provider: SessionProvider, kb: uuid.UUID) -> int:
    async with provider.session() as session:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(IngestionJob)
                .where(IngestionJob.knowledge_base_id == kb)
            )
            or 0
        )


def _error_code(response: httpx.Response) -> str:
    """Every failure body must use the one error shape (R10)."""
    assert set(response.json()) == {"error"}, response.text
    assert set(response.json()["error"]) == {"code", "message"}, response.text
    code: str = response.json()["error"]["code"]
    return code


def test_full_slice_import_browse_search_over_http(db_url: str, fresh_schema: str) -> None:
    payload = "# Notes\n\nPhotosynthesis converts light into sugar in the chloroplast stroma.\n"
    term = "chloroplast"

    async def run() -> None:
        async with _api(db_url) as ctx:
            kb = await _create_base(ctx.client, "slice")

            accepted = await _post_ingestion(
                ctx.client, kb, key="slice-1", data=payload.encode(), content_type="text/markdown"
            )
            assert accepted.status_code == 202, accepted.text
            job_id = accepted.json()["id"]
            assert accepted.json()["state"] in {"queued", "processing"}

            job = await _wait_state(ctx.client, kb, job_id, "ready")
            assert job["state"] == "ready"
            # R5 re-verified through the API: the first put's artifact registered.
            assert job["artifact_id"] is not None
            item_id = job["knowledge_item_id"]
            assert item_id is not None

            items = await ctx.client.get("/v1/knowledge-items", headers=_kb_header(kb))
            assert items.json()["total"] == 1

            versions = await ctx.client.get(
                f"/v1/knowledge-items/{item_id}/versions", headers=_kb_header(kb)
            )
            assert versions.status_code == 200
            version = versions.json()["items"][0]
            # R9/R15: the item's readiness state is visible and it is now searchable.
            assert version["searchable"] is True
            assert version["ingestion_job_state"] == "ready"

            chunks = await ctx.client.get(
                f"/v1/knowledge-items/{item_id}/versions/{version['id']}/chunks",
                headers=_kb_header(kb),
            )
            chunk = chunks.json()["items"][0]
            assert chunk["text"] == payload
            assert (chunk["start_offset"], chunk["end_offset"]) == (0, len(payload))
            # R3: no native precision was supplied, so all three native fields are absent.
            # A fabricated 0 offset in the projection would pass a native_unit-only check.
            assert chunk["native_unit"] is None
            assert chunk["native_start"] is None
            assert chunk["native_end"] is None

            # R15 via the concrete search service consumed through the API (task 2.2):
            # ranked hits carrying text + item/version ids + the source span.
            results = await ctx.client.get("/v1/search", params={"q": term}, headers=_kb_header(kb))
            assert results.status_code == 200
            body = results.json()
            assert len(body["results"]) == 1
            hit = body["results"][0]
            assert hit["chunk_id"] == chunk["id"]
            assert hit["knowledge_item_id"] == item_id
            assert hit["content_version_id"] == version["id"]
            assert term in hit["text"]
            # The hit's span is the same genuine whole-document span, never fabricated.
            assert (hit["start_offset"], hit["end_offset"]) == (0, len(payload))
            assert hit["native_unit"] is None
            assert hit["native_start"] is None
            assert hit["native_end"] is None

            # The chunk is also retrievable by id with its span (evidence loop). The
            # by-id projection must agree with the list projection field-for-field, so
            # dropping/altering any span or native field on one path would fail here.
            by_id = await ctx.client.get(f"/v1/chunks/{chunk['id']}", headers=_kb_header(kb))
            assert by_id.status_code == 200
            by_id_body = by_id.json()
            assert by_id_body == chunk

    asyncio.run(run())


def test_duplicate_post_returns_the_existing_job(db_url: str, fresh_schema: str) -> None:
    payload = b"identical submission returns the existing job"

    async def run() -> None:
        async with _api(db_url) as ctx:
            kb = await _create_base(ctx.client, "dup")
            first = await _post_ingestion(ctx.client, kb, key="dup", data=payload)
            assert first.status_code == 202
            second = await _post_ingestion(ctx.client, kb, key="dup", data=payload)
            # R6: 200 with the SAME job, never a second one.
            assert second.status_code == 200, second.text
            assert second.json()["id"] == first.json()["id"]

            job = await _wait_state(ctx.client, kb, first.json()["id"], "ready")
            assert job["artifact_id"] is not None  # R5 through the same path

            # A THIRD submission with a different key but identical bytes also yields
            # one item (effectively-once across keys, verified over HTTP).
            third = await _post_ingestion(ctx.client, kb, key="dup-other", data=payload)
            assert third.status_code == 202
            await _wait_state(ctx.client, kb, third.json()["id"], "ready")
            items = await ctx.client.get("/v1/knowledge-items", headers=_kb_header(kb))
            assert items.json()["total"] == 1
            assert await _job_count(ctx.provider, kb) == 2  # two jobs, one knowledge chain

            # Same key with DIFFERENT bytes is the 409 conflict (effectively-once).
            conflict = await _post_ingestion(
                ctx.client, kb, key="dup", data=b"different bytes under the same key"
            )
            assert conflict.status_code == 409
            assert _error_code(conflict) == "idempotency_key_conflict"

    asyncio.run(run())


def test_oversize_body_is_413_and_stages_nothing(db_url: str, fresh_schema: str) -> None:
    async def run() -> None:
        async with _api(db_url, max_body_bytes=64) as ctx:
            kb = await _create_base(ctx.client, "big")
            response = await _post_ingestion(ctx.client, kb, key="big-1", data=b"x" * 200)
            assert response.status_code == 413
            assert _error_code(response) == "payload_too_large"
            # R16: nothing was staged or queued.
            assert await _job_count(ctx.provider, kb) == 0

    asyncio.run(run())


def test_unsupported_media_types_are_415_before_any_side_effect(
    db_url: str, fresh_schema: str
) -> None:
    async def run() -> None:
        async with _api(db_url) as ctx:
            kb = await _create_base(ctx.client, "types")
            json_response = await _post_ingestion(
                ctx.client, kb, key="j", data=b"{}", content_type="application/json"
            )
            assert json_response.status_code == 415
            assert _error_code(json_response) == "unsupported_media_type"
            pdf = await _post_ingestion(
                ctx.client, kb, key="p", data=b"%PDF-1.4", content_type="application/pdf"
            )
            assert pdf.status_code == 415
            assert await _job_count(ctx.provider, kb) == 0

            # A text body that is not valid UTF-8 is also refused at the edge.
            bad = await _post_ingestion(ctx.client, kb, key="utf", data=b"\xff\xfe not utf8")
            assert bad.status_code == 415
            assert await _job_count(ctx.provider, kb) == 0

    asyncio.run(run())


def test_kb_context_rules_through_the_api(db_url: str, fresh_schema: str) -> None:
    async def run() -> None:
        async with _api(db_url) as ctx:
            missing = await ctx.client.get("/v1/knowledge-items")
            assert missing.status_code == 422
            assert _error_code(missing) == "invalid_request"

            malformed = await ctx.client.get(
                "/v1/knowledge-items", headers=_kb_header("not-a-uuid")
            )
            assert malformed.status_code == 400
            assert _error_code(malformed) == "invalid_knowledge_base"

            # R1: a nonexistent base is not-found, never an empty success.
            unknown = uuid.uuid4()
            for path in ("/v1/knowledge-items", "/v1/search?q=x"):
                response = await ctx.client.get(path, headers=_kb_header(unknown))
                assert response.status_code == 404, path
                assert _error_code(response) == "not_found"

            # The ingestion endpoint shares the same rules plus its own key rule.
            no_key = await ctx.client.post(
                "/v1/ingestions",
                headers=_kb_header(unknown),
                content=b"x",
            )
            assert no_key.status_code == 404  # base checked before the key
            kb = await _create_base(ctx.client, "keyless")
            no_key_2 = await ctx.client.post("/v1/ingestions", headers=_kb_header(kb), content=b"x")
            assert no_key_2.status_code == 400
            assert _error_code(no_key_2) == "missing_idempotency_key"

    asyncio.run(run())


def test_cross_base_reads_are_not_found_and_search_is_isolated(
    db_url: str, fresh_schema: str
) -> None:
    # R12 regression through the API: base A can never see base B's knowledge,
    # and a KB filter removed from any service path would turn a 404/empty into
    # a visible row.
    text_a = "orchards along the valley ripen in late summer"
    text_b = "glaciers along the valley grind granite slowly"

    async def run() -> None:
        async with _api(db_url) as ctx:
            kb_a = await _create_base(ctx.client, "a")
            kb_b = await _create_base(ctx.client, "b")
            job_a = (await _post_ingestion(ctx.client, kb_a, key="a1", data=text_a.encode())).json()
            job_b = (await _post_ingestion(ctx.client, kb_b, key="b1", data=text_b.encode())).json()
            await _wait_state(ctx.client, kb_a, job_a["id"])
            await _wait_state(ctx.client, kb_b, job_b["id"])

            item_a = (
                await ctx.client.get(f"/v1/ingestions/{job_a['id']}", headers=_kb_header(kb_a))
            ).json()["knowledge_item_id"]
            chunk_a = (
                await ctx.client.get(
                    "/v1/search", params={"q": "orchards"}, headers=_kb_header(kb_a)
                )
            ).json()["results"][0]["chunk_id"]
            job_a_uuid = job_a["id"]

            # Every scoped read for A's resources fails as not-found under B.
            assert (
                await ctx.client.get(f"/v1/ingestions/{job_a_uuid}", headers=_kb_header(kb_b))
            ).status_code == 404
            assert (
                await ctx.client.get(f"/v1/knowledge-items/{item_a}", headers=_kb_header(kb_b))
            ).status_code == 404
            assert (
                await ctx.client.get(
                    f"/v1/knowledge-items/{item_a}/versions", headers=_kb_header(kb_b)
                )
            ).status_code == 404
            assert (
                await ctx.client.get(f"/v1/chunks/{chunk_a}", headers=_kb_header(kb_b))
            ).status_code == 404
            assert (
                await ctx.client.post(
                    f"/v1/ingestions/{job_a_uuid}/cancel", headers=_kb_header(kb_b)
                )
            ).status_code == 404

            # Lists/searches under each base hold only that base's rows.
            items_b = (await ctx.client.get("/v1/knowledge-items", headers=_kb_header(kb_b))).json()
            assert [i["id"] for i in items_b["items"]] != [item_a]
            search_b_orchards = (
                await ctx.client.get(
                    "/v1/search", params={"q": "orchards"}, headers=_kb_header(kb_b)
                )
            ).json()
            assert search_b_orchards["results"] == []
            search_b_glaciers = (
                await ctx.client.get(
                    "/v1/search", params={"q": "glaciers"}, headers=_kb_header(kb_b)
                )
            ).json()
            assert len(search_b_glaciers["results"]) == 1
            search_a_glaciers = (
                await ctx.client.get(
                    "/v1/search", params={"q": "glaciers"}, headers=_kb_header(kb_a)
                )
            ).json()
            assert search_a_glaciers["results"] == []

    asyncio.run(run())


def test_pagination_is_bounded_and_paged(db_url: str, fresh_schema: str) -> None:
    async def run() -> None:
        async with _api(db_url) as ctx:
            kb = await _create_base(ctx.client, "paged")

            oversized = await ctx.client.get(
                "/v1/knowledge-items", params={"limit": 200}, headers=_kb_header(kb)
            )
            assert oversized.status_code == 422  # bounded counts (R10)

            for i in range(3):
                job = (
                    await _post_ingestion(
                        ctx.client,
                        kb,
                        key=f"p{i}",
                        data=f"page probe number {i} unique{i}".encode(),
                    )
                ).json()
                await _wait_state(ctx.client, kb, job["id"])

            page1 = (
                await ctx.client.get(
                    "/v1/knowledge-items", params={"limit": 1, "offset": 0}, headers=_kb_header(kb)
                )
            ).json()
            page2 = (
                await ctx.client.get(
                    "/v1/knowledge-items", params={"limit": 1, "offset": 1}, headers=_kb_header(kb)
                )
            ).json()
            assert page1["total"] == 3 and page1["limit"] == 1 and page1["offset"] == 0
            assert len(page1["items"]) == 1 and len(page2["items"]) == 1
            assert page1["items"][0]["id"] != page2["items"][0]["id"]

            negative = await ctx.client.get(
                "/v1/knowledge-items", params={"offset": -1}, headers=_kb_header(kb)
            )
            assert negative.status_code == 422

            # N3: the same bound applies on every list/search collection, not just items.
            item_id = page1["items"][0]["id"]
            versions_url = f"/v1/knowledge-items/{item_id}/versions"
            version_id = (await ctx.client.get(versions_url, headers=_kb_header(kb))).json()[
                "items"
            ][0]["id"]
            chunks_url = f"/v1/knowledge-items/{item_id}/versions/{version_id}/chunks"
            for url, params in (
                (versions_url, {"limit": 5000}),
                (versions_url, {"offset": -1}),
                (chunks_url, {"limit": 5000}),
                (chunks_url, {"offset": -1}),
                ("/v1/search", {"q": "probe", "limit": 5000}),
            ):
                bounded = await ctx.client.get(url, params=params, headers=_kb_header(kb))
                assert bounded.status_code == 422, (url, params, bounded.status_code)

    asyncio.run(run())


def test_wrong_item_version_is_not_found_over_http(db_url: str, fresh_schema: str) -> None:
    # N2/N3 through HTTP: a real version asked for under a DIFFERENT item is 404, and
    # a nested chunk collection pages disjointly and exhausts (bounds + offsets matter).
    long_a = " ".join(f"alpha{i} photosynthesis{i}" for i in range(600))  # > one chunk
    long_b = " ".join(f"beta{i} chlorophyll{i}" for i in range(3))  # one short item

    async def run() -> None:
        async with _api(db_url) as ctx:
            kb = await _create_base(ctx.client, "wrong-item")
            job_a = (await _post_ingestion(ctx.client, kb, key="wa", data=long_a.encode())).json()
            job_b = (await _post_ingestion(ctx.client, kb, key="wb", data=long_b.encode())).json()
            await _wait_state(ctx.client, kb, job_a["id"])
            await _wait_state(ctx.client, kb, job_b["id"])
            item_a = (
                await ctx.client.get(f"/v1/ingestions/{job_a['id']}", headers=_kb_header(kb))
            ).json()["knowledge_item_id"]
            item_b = (
                await ctx.client.get(f"/v1/ingestions/{job_b['id']}", headers=_kb_header(kb))
            ).json()["knowledge_item_id"]
            version_a = (
                await ctx.client.get(
                    f"/v1/knowledge-items/{item_a}/versions", headers=_kb_header(kb)
                )
            ).json()["items"][0]["id"]

            # A's version under B's item path is not-found (ownership enforced in the service).
            wrong = await ctx.client.get(
                f"/v1/knowledge-items/{item_b}/versions/{version_a}/chunks",
                headers=_kb_header(kb),
            )
            assert wrong.status_code == 404, wrong.text
            # A's own version pages disjointly and exhausts at offset == total.
            chunks_url = f"/v1/knowledge-items/{item_a}/versions/{version_a}/chunks"
            seen: list[str] = []
            offset = 0
            total = None
            while True:
                page = (
                    await ctx.client.get(
                        chunks_url, params={"limit": 1, "offset": offset}, headers=_kb_header(kb)
                    )
                ).json()
                total = page["total"]
                ids = [c["id"] for c in page["items"]]
                if not ids:
                    break
                assert offset < total, "returned a page at/after total"
                seen.extend(ids)
                offset += 1
            assert total is not None and len(seen) == total == len(set(seen))  # disjoint + complete
            # offset == total is a valid empty page, never an error.
            exhausted = (
                await ctx.client.get(
                    chunks_url, params={"limit": 1, "offset": total}, headers=_kb_header(kb)
                )
            ).json()
            assert exhausted["items"] == [] and exhausted["total"] == total

    asyncio.run(run())


def test_ready_endpoint_probes_the_system_of_record(db_url: str, fresh_schema: str) -> None:
    async def run() -> None:
        async with _api(db_url) as ctx:
            ready = await ctx.client.get("/ready")
            assert ready.status_code == 200
            assert ready.json() == {"status": "ready"}

    asyncio.run(run())


def test_cancellation_over_http_settles_cancelled(db_url: str, fresh_schema: str) -> None:
    # R8 through the API: the job reaches `cancelled` observably. The create
    # activity is paused at its seam so the cancel deterministically lands mid-
    # flight (the same test-only seam the spine uses; production ships None).
    async def run() -> None:
        seams: dict[str, asyncio.Event] = {}

        def build(provider: SessionProvider, store: InMemoryBlobStore) -> IngestionActivities:
            reached = asyncio.Event()
            pause = asyncio.Event()
            seams["reached"], seams["pause"] = reached, pause
            return IngestionActivities(
                db=provider,
                store=store,
                max_chunk_chars=4000,
                max_chunk_count=20000,
                create_reached=reached,
                pause_create=pause,
            )

        async with _api(db_url, build_activities=build) as ctx:
            kb = await _create_base(ctx.client, "cancel")
            job = (
                await _post_ingestion(
                    ctx.client, kb, key="c1", data=b"cancelled through the HTTP surface"
                )
            ).json()
            await asyncio.wait_for(seams["reached"].wait(), timeout=30)
            # status reports processing while the run is mid-flight (R9 via API)
            during = await ctx.client.get(f"/v1/ingestions/{job['id']}", headers=_kb_header(kb))
            assert during.json()["state"] == "processing"

            cancel = await ctx.client.post(
                f"/v1/ingestions/{job['id']}/cancel", headers=_kb_header(kb)
            )
            assert cancel.status_code == 200, cancel.text
            assert cancel.json()["state"] == "cancelled"
            seams["pause"].set()  # let the paused create unwind

            after = await ctx.client.get(f"/v1/ingestions/{job['id']}", headers=_kb_header(kb))
            assert after.json()["state"] == "cancelled"

    asyncio.run(run())


def test_failed_start_error_text_is_scrubbed_in_the_status_read(
    db_url: str, fresh_schema: str
) -> None:
    # D3/R7 scrub rule: a start/put failure surfaces as the scrubbed `start_failed`
    # 500, and the job's persisted `error` must NOT echo the driver text back through
    # GET /v1/ingestions/{id}. botocore's connection error embeds the object-store
    # endpoint, so storing str(exc) would leak infra coordinates to any caller.
    class _EndpointLeakingStore(InMemoryBlobStore):
        async def put(self, data: bytes) -> object:  # type: ignore[override]
            raise RuntimeError("Unable to connect to endpoint http://s3:8333/mx-knowledge")

    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)
            settings = Settings(
                database=DatabaseSettings(),
                object_store=ObjectStoreSettings(),
                temporal=TemporalSettings(),
                ingestion=IngestionSettings(),
            )
            app = create_app(
                settings=settings,
                db=provider,
                store=_EndpointLeakingStore(),
                temporal_client=_NoopClient(),  # never reached: put fails first
            )
            transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
            async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
                response = await _post_ingestion(client, kb, key="leak", data=b"hello text")
                assert response.status_code == 500, response.text
                assert _error_code(response) == "start_failed"
                # The POST body itself is static; capture the job id from the DB row.
                async with provider.session() as session:
                    row = (
                        (
                            await session.execute(
                                select(IngestionJob).where(IngestionJob.knowledge_base_id == kb)
                            )
                        )
                        .scalars()
                        .first()
                    )
                    assert row is not None and row.state == "failed"
                status = await client.get(f"/v1/ingestions/{row.id}", headers=_kb_header(kb))
                assert status.status_code == 200
                body = status.json()
                assert body["state"] == "failed"
                leaked = json.dumps(body).lower()
                for secret in ("8333", "s3:", "endpoint", "mx-knowledge", "traceback"):
                    assert secret not in leaked, f"status read leaked {secret!r}: {body}"

    asyncio.run(run())


def test_streamed_frames_are_counted_cumulatively(db_url: str, fresh_schema: str) -> None:
    # N11: the size cap is on the TOTAL streamed body, not per ASGI frame. Two 40-byte
    # frames against a 64-byte cap must 413 with nothing staged; a byte counter that
    # reset per frame would let each frame pass and accept the 80-byte body.
    async def _two_frames() -> AsyncIterator[bytes]:
        yield b"x" * 40
        yield b"y" * 40

    async def run() -> None:
        async with _api(db_url, max_body_bytes=64) as ctx:
            kb = await _create_base(ctx.client, "framed")
            response = await ctx.client.post(
                "/v1/ingestions",
                headers={
                    **_kb_header(kb),
                    "Idempotency-Key": "framed",
                    "Content-Type": "text/plain",
                },
                content=_two_frames(),
            )
            assert response.status_code == 413, response.text
            assert _error_code(response) == "payload_too_large"
            assert await _job_count(ctx.provider, kb) == 0

    asyncio.run(run())


def test_unexpected_service_failure_returns_a_scrubbed_500(db_url: str, fresh_schema: str) -> None:
    # N5: an unexpected (unmapped) exception in an application service must still
    # render the one scrubbed 500 envelope - not FastAPI's default detail body and
    # never the exception text (request payloads and infra coordinates are untrusted).
    # The catch-all handler runs in Starlette's ServerErrorMiddleware, which sends the
    # response THEN re-raises it; ASGITransport would surface the raise instead of the
    # body, so wrap the app to swallow the post-response re-raise (same loop, asyncpg ok).
    def _boom() -> KnowledgeItemService:
        raise RuntimeError("connection pool exhausted for postgres://u@db-host:5432/mxk")

    async def run() -> None:
        async with _provider(db_url) as provider:
            settings = Settings(
                database=DatabaseSettings(),
                object_store=ObjectStoreSettings(),
                temporal=TemporalSettings(),
                ingestion=IngestionSettings(),
            )
            app = create_app(
                settings=settings,
                db=provider,
                store=InMemoryBlobStore(),
                temporal_client=_NoopClient(),  # type: ignore[arg-type]
            )
            app.dependency_overrides[get_items_service] = _boom

            async def swallow(scope: Any, receive: Any, send: Any) -> None:
                # ServerErrorMiddleware already emitted the scrubbed 500, then re-raised.
                with contextlib.suppress(Exception):
                    await app(scope, receive, send)

            transport = httpx.ASGITransport(app=swallow)
            async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
                kb = await _create_base(client, "boom")
                response = await client.get("/v1/knowledge-items", headers=_kb_header(kb))
                assert response.status_code == 500, response.text
                assert set(response.json()) == {"error"}
                assert set(response.json()["error"]) == {"code", "message"}
                assert response.json()["error"]["code"] == "internal_error"
                leaked = json.dumps(response.json()).lower()
                for secret in ("5432", "db-host", "postgres", "pool", "traceback", "mxk"):
                    assert secret not in leaked, f"500 leaked {secret!r}: {leaked}"

    asyncio.run(run())


def test_failed_start_maps_to_500_start_failed_and_marks_the_job_failed(
    db_url: str, fresh_schema: str
) -> None:
    # P03-N4: the HTTP face of R8's start-failure rule. A Temporal start that
    # errors after the job row commits must surface as the `start_failed` code
    # (the retry-same-key contract) and leave the job observably `failed`.
    class _FailStartClient:
        async def start_workflow(self, *args: object, **kwargs: object) -> None:
            raise RuntimeError("temporal unreachable")

    async def run() -> None:
        async with _provider(db_url) as provider:
            kb = await _make_kb(provider)
            settings = Settings(
                database=DatabaseSettings(),
                object_store=ObjectStoreSettings(),
                temporal=TemporalSettings(),
                ingestion=IngestionSettings(),
            )
            app = create_app(
                settings=settings,
                db=provider,
                store=InMemoryBlobStore(),
                temporal_client=_FailStartClient(),  # type: ignore[arg-type]
            )
            transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
            async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
                response = await _post_ingestion(client, kb, key="boom", data=b"never runs")
                assert response.status_code == 500, response.text
                assert _error_code(response) == "start_failed"
                assert "idempotency key" in response.json()["error"]["message"]
                # The job the service recorded is `failed`, readable through the API.
                async with provider.session() as session:
                    row = (
                        (
                            await session.execute(
                                select(IngestionJob).where(IngestionJob.knowledge_base_id == kb)
                            )
                        )
                        .scalars()
                        .first()
                    )
                    assert row is not None and row.state == "failed"
                status = await client.get(f"/v1/ingestions/{row.id}", headers=_kb_header(kb))
                assert status.status_code == 200 and status.json()["state"] == "failed"

    asyncio.run(run())
