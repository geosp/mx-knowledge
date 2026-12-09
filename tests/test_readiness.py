"""Readiness service and the /ready failure branch (P03-M1, P03-N2).

Offline by construction: the "unready" case points at a port nothing listens
on, so the probe really fails without needing services down (a shared local
stack can't be stopped for one test). The service is also callable without
FastAPI - the whole point of the fix (D7, task 1.1).
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from mx_knowledge.api.app import create_app
from mx_knowledge.config import (
    DatabaseSettings,
    IngestionSettings,
    ObjectStoreSettings,
    Settings,
    TemporalSettings,
)
from mx_knowledge.persistence.db import SessionProvider
from mx_knowledge.readiness import ReadinessError, ReadinessService
from mx_knowledge.storage.memory import InMemoryBlobStore

# Port 1 on loopback: nothing binds it in the dev or CI container.
_DEAD_URL = "postgresql+asyncpg://nobody:nobody@127.0.0.1:1/none"


def _dead_provider() -> SessionProvider:
    return SessionProvider.from_url(_DEAD_URL)


def test_readiness_service_probe_fails_on_an_unreachable_database() -> None:
    async def run() -> None:
        with pytest.raises(ReadinessError):
            await ReadinessService(_dead_provider()).check()

    asyncio.run(run())


def test_ready_endpoint_reports_503_in_the_one_error_shape() -> None:
    async def run() -> None:
        settings = Settings(
            database=DatabaseSettings(),
            object_store=ObjectStoreSettings(),
            temporal=TemporalSettings(),
            ingestion=IngestionSettings(),
        )
        app = create_app(
            settings=settings,
            db=_dead_provider(),
            store=InMemoryBlobStore(),
            temporal_client=None,
        )
        transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
        async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
            response = await client.get("/ready")
            assert response.status_code == 503
            assert set(response.json()) == {"error"}
            assert response.json()["error"]["code"] == "not_ready"
            # The message is scrubbed: the driver's error text embeds the DSN's
            # user/host/port, which must never reach a client (P03-M1, D7).
            message = response.json()["error"]["message"]
            assert message == "the system of record is unreachable"
            for secret in ("127.0.0.1", ":1", "nobody", "asyncpg", "postgresql"):
                assert secret not in message
            # /health (pure liveness) stays up even when the DB is not.
            assert (await client.get("/health")).status_code == 200

    asyncio.run(run())
