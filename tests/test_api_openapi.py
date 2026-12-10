"""Offline OpenAPI contract guard (task 1.2 verify: OpenAPI generated).

Builds the app through its injection seam with no services configured (the
factory does not connect anything until a request or lifespan needs it) and
asserts every slice endpoint is documented with typed request/response models
and a consistent error schema path (R10).
"""

from __future__ import annotations

import asyncio

import httpx

from mx_knowledge.api.app import create_app
from mx_knowledge.config import (
    DatabaseSettings,
    IngestionSettings,
    ObjectStoreSettings,
    Settings,
    TemporalSettings,
)
from mx_knowledge.persistence.db import SessionProvider
from mx_knowledge.storage.memory import InMemoryBlobStore


def _stub_app() -> object:
    settings = Settings(
        database=DatabaseSettings(),
        object_store=ObjectStoreSettings(),
        temporal=TemporalSettings(),
        ingestion=IngestionSettings(),
    )
    return create_app(
        settings=settings,
        db=SessionProvider(None),  # type: ignore[arg-type]
        store=InMemoryBlobStore(),
        temporal_client=None,
    )


EXPECTED_PATHS = {
    "/v1/knowledge-bases",
    "/v1/knowledge-bases/{knowledge_base_id}",
    "/v1/ingestions",
    "/v1/ingestions/{job_id}",
    "/v1/ingestions/{job_id}/cancel",
    "/v1/knowledge-items",
    "/v1/knowledge-items/{item_id}",
    "/v1/knowledge-items/{item_id}/versions",
    "/v1/knowledge-items/{item_id}/versions/{version_id}/chunks",
    "/v1/chunks/{chunk_id}",
    "/v1/search",
    "/health",
    "/ready",
}


def test_openapi_documents_every_endpoint_with_typed_models() -> None:
    async def run() -> None:
        app = _stub_app()
        transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            response = await client.get("/openapi.json")
            assert response.status_code == 200
            spec = response.json()

        documented = set(spec["paths"])
        assert documented >= EXPECTED_PATHS, f"missing: {EXPECTED_PATHS - documented}"

        schemas = spec["components"]["schemas"]
        # Every endpoint carries typed response models (R10), not free-form JSON.
        for name in (
            "KnowledgeBaseRead",
            "KnowledgeBasePage",
            "IngestionRead",
            "JobStateRead",
            "KnowledgeItemRead",
            "KnowledgeItemPage",
            "VersionPage",
            "ChunkPage",
            "ChunkRead",
            "SearchResponse",
            "HealthRead",
        ):
            assert name in schemas, f"missing typed schema {name}"

        # Bounded pagination + typed search parameter are visible in the spec.
        limit_params = [
            parameter
            for path in ("/v1/knowledge-items", "/v1/search")
            for parameter in spec["paths"][path]["get"]["parameters"]
            if parameter["name"] == "limit"
        ]
        assert limit_params, "list/search endpoints must expose a limit parameter"
        for parameter in limit_params:
            schema = parameter["schema"]
            assert schema.get("maximum") == 100, "result counts must be bounded"
            assert schema.get("minimum") == 1

        # The required KB header is part of the contract on scoped routes.
        scoped = spec["paths"]["/v1/knowledge-items"]["get"]["parameters"]
        assert any(p["name"] == "X-Knowledge-Base" and p["required"] for p in scoped)

        # The ingestion POST documents its missing-key 400 (the header is required for
        # ingestion; enforcement is a domain 400, so the spec records the response).
        post = spec["paths"]["/v1/ingestions"]["post"]
        assert "400" in post["responses"], "missing-Idempotency-Key 400 must be documented"

    asyncio.run(run())


def _ref_name(response: dict) -> str:
    schema = response["content"]["application/json"]["schema"]
    return schema.get("$ref", "").split("/")[-1]


def test_ingestion_body_and_error_contract_are_generated() -> None:
    # M1: a client generated from this spec must be able to perform and type the
    # real ingestion call and every deliberate failure. Inspecting only path names
    # (the prior guard) stayed green while the requestBody was missing and the 422
    # advertised FastAPI's {"detail": ...} shape instead of the returned envelope.
    async def run() -> None:
        app = _stub_app()
        transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            spec = (await client.get("/openapi.json")).json()

        schemas = spec["components"]["schemas"]
        assert "ErrorEnvelope" in schemas and "ErrorDetail" in schemas
        # The default validation model must not survive: every 422 now documents
        # the one error shape, so a generated client never expects {"detail": ...}.
        assert "HTTPValidationError" not in schemas
        assert "ValidationError" not in schemas

        post = spec["paths"]["/v1/ingestions"]["post"]
        body = post["requestBody"]
        assert body["required"] is True
        assert set(body["content"]) == {"text/plain", "text/markdown"}

        # A present-but-blank key is a domain 400, so the wire key stays optional and
        # requiredness is asserted here instead.
        key = next(p for p in post["parameters"] if p["name"] == "Idempotency-Key")
        assert key["required"] is True

        # Duplicate success is a typed job, not a description-only 200.
        assert _ref_name(post["responses"]["200"]) == "JobStateRead"
        assert _ref_name(post["responses"]["202"]) == "JobStateRead"
        for status in ("400", "404", "409", "413", "415", "422", "500", "503"):
            assert status in post["responses"], f"post missing {status}"
            assert _ref_name(post["responses"][status]) == "ErrorEnvelope"

        # The one error shape holds on a scoped GET and on the operational /ready too.
        assert _ref_name(spec["paths"]["/v1/search"]["get"]["responses"]["422"]) == "ErrorEnvelope"
        assert _ref_name(spec["paths"]["/ready"]["get"]["responses"]["503"]) == "ErrorEnvelope"

    asyncio.run(run())


def test_health_is_reachable_without_any_services() -> None:
    async def run() -> None:
        app = _stub_app()
        transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            response = await client.get("/health")
            assert response.status_code == 200
            assert response.json() == {"status": "ok"}

    asyncio.run(run())


def test_validation_errors_use_the_one_error_shape() -> None:
    # An offline route failure (bad pagination bound) still renders the R10 shape.
    async def run() -> None:
        app = _stub_app()
        transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            response = await client.get("/v1/search", params={"q": "x", "limit": 5000})
            assert response.status_code == 422
            assert set(response.json()) == {"error"}
            assert set(response.json()["error"]) == {"code", "message"}

    asyncio.run(run())


def test_unknown_route_and_method_use_the_one_error_shape() -> None:
    async def run() -> None:
        app = _stub_app()
        transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            missing = await client.get("/nope")
            assert missing.status_code == 404
            assert missing.json()["error"]["code"] == "not_found"
            bad_method = await client.delete("/health")
            assert bad_method.status_code == 405
            assert bad_method.json()["error"]["code"] == "method_not_allowed"

    asyncio.run(run())
