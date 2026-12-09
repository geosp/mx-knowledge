"""Health and readiness endpoints (unversioned liveness/ready surface)."""

from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import text

from mx_knowledge.api.deps import get_state
from mx_knowledge.api.errors import ApiError
from mx_knowledge.api.models import HealthRead

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthRead)
async def health() -> HealthRead:
    """Process liveness: no dependency checks (that is ``/ready``'s job)."""
    return HealthRead(status="ok")


@router.get("/ready", response_model=HealthRead)
async def ready(request: Request) -> HealthRead:
    """Readiness: a real round-trip to the system of record (Postgres, D1).

    The object store is deliberately not probed here: its failures are transient
    by contract and converge through ingestion retries (D2/R5), so gating
    ``/ready`` on it would flap the readiness signal without helping callers.
    """
    state = get_state(request)
    try:
        async with state.db.session() as session:
            await session.execute(text("SELECT 1"))
    except Exception as exc:
        raise ApiError(503, "not_ready", "the system of record is unreachable") from exc
    return HealthRead(status="ready")
