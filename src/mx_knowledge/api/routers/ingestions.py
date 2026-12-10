"""``/v1/ingestions`` routes (task 1.2, R5/R6/R8/R9/R10/R16, D7).

The handler is deliberately thin, but it owns the two HTTP-level bounds R16
places on the endpoint - the content-type refusal and the streamed body-size
cap - because both must fail BEFORE the application service is reached (no job
row, no staged bytes). Everything else delegates: the duplicate-POST existing
job (R6) is the service's ``INSERT … ON CONFLICT`` winner/loser logic surfacing
as a 200, and the first ``put`` registering the artifact (R5) is proven by the
ready job's ``artifact_id`` on the status read.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse

from mx_knowledge.api.deps import (
    AppState,
    KnowledgeBaseId,
    ensure_accepted_media_type,
    get_ingestion_service,
    get_state,
    read_limited_body,
)
from mx_knowledge.api.errors import ERROR_RESPONSES, INGESTION_BODY, ApiError
from mx_knowledge.api.models import IngestionRead, JobStateRead
from mx_knowledge.ingestion.service import IngestionService

router = APIRouter(prefix="/v1/ingestions", tags=["ingestion"])

IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key")]


@router.post(
    "",
    response_model=JobStateRead,
    status_code=202,
    openapi_extra=INGESTION_BODY,
    responses={
        **ERROR_RESPONSES,
        200: {
            "model": JobStateRead,
            "description": "duplicate submission: the existing job is returned (R6)",
        },
    },
)
async def create_ingestion(
    request: Request,
    knowledge_base_id: KnowledgeBaseId,
    service: Annotated[IngestionService, Depends(get_ingestion_service)],
    idempotency_key: IdempotencyKey = None,
) -> JSONResponse:
    if idempotency_key is None or not idempotency_key.strip():
        raise ApiError(
            400, "missing_idempotency_key", "the Idempotency-Key header is required for ingestion"
        )
    state: AppState = get_state(request)
    content_type = ensure_accepted_media_type(
        request.headers.get("content-type", ""),
        list(state.settings.ingestion.accepted_content_types),
    )
    data = await read_limited_body(request, state.settings.ingestion.max_request_body_bytes)

    outcome = await service.stage_and_start(
        knowledge_base_id=str(knowledge_base_id),
        idempotency_key=idempotency_key,
        data=data,
        content_type=content_type,
    )
    # R6: a duplicate submission returns the EXISTING job (200), never a second one;
    # a freshly accepted (or re-attempted) start is 202 Accepted.
    status_code = 202 if outcome.started else 200
    body = JobStateRead(id=outcome.job_id, state=outcome.state)
    return JSONResponse(status_code=status_code, content=body.model_dump(mode="json"))


@router.get("/{job_id}", response_model=IngestionRead, responses=ERROR_RESPONSES)
async def get_ingestion(
    job_id: uuid.UUID,
    knowledge_base_id: KnowledgeBaseId,
    service: Annotated[IngestionService, Depends(get_ingestion_service)],
) -> IngestionRead:
    job = await service.get_job(knowledge_base_id=str(knowledge_base_id), job_id=str(job_id))
    if job is None:
        raise ApiError(404, "not_found", "ingestion job not found")
    return IngestionRead.from_job(job)


@router.post("/{job_id}/cancel", response_model=JobStateRead, responses=ERROR_RESPONSES)
async def cancel_ingestion(
    job_id: uuid.UUID,
    knowledge_base_id: KnowledgeBaseId,
    service: Annotated[IngestionService, Depends(get_ingestion_service)],
) -> JobStateRead:
    state = await service.cancel_job_by_id(
        knowledge_base_id=str(knowledge_base_id), job_id=str(job_id)
    )
    if state is None:
        raise ApiError(404, "not_found", "ingestion job not found")
    return JobStateRead(id=job_id, state=state)
