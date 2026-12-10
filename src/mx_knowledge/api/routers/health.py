"""Health and readiness endpoints (unversioned liveness/ready surface)."""

from __future__ import annotations

from fastapi import APIRouter, Request

from mx_knowledge.api.deps import get_state
from mx_knowledge.api.errors import ERROR_RESPONSES, ApiError
from mx_knowledge.api.models import HealthRead
from mx_knowledge.readiness import ReadinessError, ReadinessService

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthRead, responses=ERROR_RESPONSES)
async def health() -> HealthRead:
    """Process liveness: no dependency checks (that is ``/ready``'s job)."""
    return HealthRead(status="ok")


@router.get("/ready", response_model=HealthRead, responses=ERROR_RESPONSES)
async def ready(request: Request) -> HealthRead:
    """Readiness via the readiness service - no SQL in a handler (D7, P03-M1).

    The object store is deliberately not probed: its failures are transient by
    contract and converge through ingestion retries (D2/R5), so gating
    ``/ready`` on it would flap the readiness signal without helping callers.
    """
    try:
        await ReadinessService(get_state(request).db).check()
    except ReadinessError as exc:
        raise ApiError(503, "not_ready", "the system of record is unreachable") from exc
    return HealthRead(status="ready")
