"""Readiness service and the /ready failure branch (P03-M1, P03-N2).

The offline cases inject a session provider whose sessions raise, so the "unready"
branch is exercised without any network (D8: offline tests need no sockets). The
provider's error text deliberately embeds a fake DSN to prove the service scrubs
the driver message rather than echoing it. A separate integration-marked test
keeps real unreachable-socket coverage. The service is callable without FastAPI -
the whole point of the fix (D7, task 1.1).
"""

from __future__ import annotations

import asyncio
from typing import Any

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

# A fake DSN embedded in the injected failure: if the service ever raised
# ``ReadinessError(str(exc))`` instead of its static message, the scrub tests below
# would leak these fragments and fail.
_FAKE_DSN_TEXT = "connect failed for postgresql+asyncpg://nobody@127.0.0.1:5432/none"


class _FailingProvider:
    """A SessionProvider stand-in whose sessions raise without touching the network."""

    def session(self) -> _FailingSession:
        return _FailingSession()


class _FailingSession:
    async def __aenter__(self) -> Any:
        raise OSError(_FAKE_DSN_TEXT)

    async def __aexit__(self, *exc: object) -> bool:
        return False


def _failing_provider() -> Any:
    return _FailingProvider()


def test_readiness_service_probe_fails_without_network() -> None:
    async def run() -> None:
        with pytest.raises(ReadinessError) as caught:
            await ReadinessService(_failing_provider()).check()
        # Scrubbed: the static message, never the injected DSN text (D3/R7).
        assert str(caught.value) == "the system of record is unreachable"
        for fragment in ("127.0.0.1", ":5432", "nobody", "asyncpg", "postgresql"):
            assert fragment not in str(caught.value)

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
            db=_failing_provider(),  # type: ignore[arg-type]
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
            for secret in ("127.0.0.1", ":5432", "nobody", "asyncpg", "postgresql"):
                assert secret not in message
            # /health (pure liveness) stays up even when the DB is not.
            assert (await client.get("/health")).status_code == 200

    asyncio.run(run())


@pytest.mark.integration
def test_ready_probe_fails_on_a_real_unreachable_database() -> None:
    # Real refused socket, isolated to the integration tier so the offline suite
    # never opens a port (N7). Port 1 on loopback binds nothing in dev or CI.
    dead = SessionProvider.from_url("postgresql+asyncpg://nobody:nobody@127.0.0.1:1/none")

    async def run() -> None:
        with pytest.raises(ReadinessError):
            await ReadinessService(dead).check()

    asyncio.run(run())
