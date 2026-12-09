"""The FastAPI application (task 1.2): composition root for the REST API.

``create_app`` wires the deployable service (Postgres + S3 store + Temporal from
settings) and is also the seam the tests use to inject their own providers.
Route handlers hold no logic beyond HTTP mechanics; every operation goes
through an application service (D7).

Run in production with:
    uvicorn mx_knowledge.api.main:app --host 0.0.0.0 --port 8000
(the composition root that instantiates from environment settings lives in
``mx_knowledge.api.main``; this module is the factory and stays import-safe
without service credentials)
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from temporalio.client import Client

from mx_knowledge.api.deps import AppState
from mx_knowledge.api.errors import register_error_handlers
from mx_knowledge.api.routers import health, ingestions, knowledge_bases, knowledge_items, search
from mx_knowledge.config import Settings, get_settings
from mx_knowledge.persistence.db import SessionProvider
from mx_knowledge.storage.blobstore import BlobStore
from mx_knowledge.storage.s3 import S3BlobStore


def create_app(
    *,
    settings: Settings | None = None,
    db: SessionProvider | None = None,
    store: BlobStore | None = None,
    temporal_client: Client | None = None,
) -> FastAPI:
    """Build the API app; every argument is an injection seam for tests.

    When ``temporal_client`` is omitted the client is connected during startup
    (production); tests pass their own client (e.g. from the Temporal time-
    skipping environment) and never need the lifespan.
    """
    resolved = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        state: AppState = app.state.mxk
        if state.temporal_client is None:
            state.temporal_client = await Client.connect(
                resolved.temporal.host, namespace=resolved.temporal.namespace
            )
        yield

    app = FastAPI(
        title="mx-knowledge",
        version="0.1.0",
        description="Foundational knowledge API: import, observe, browse, and lexically search.",
        lifespan=lifespan,
    )
    app.state.mxk = AppState(
        settings=resolved,
        db=db or SessionProvider.from_url(resolved.database.url()),
        store=store or S3BlobStore.from_settings(resolved.object_store),
        temporal_client=temporal_client,
    )
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(knowledge_bases.router)
    app.include_router(ingestions.router)
    app.include_router(knowledge_items.router)
    app.include_router(search.router)
    return app


__all__ = ["create_app"]
