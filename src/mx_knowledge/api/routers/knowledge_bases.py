"""``/v1/knowledge-bases`` routes (task 1.2).

Knowledge-base *management* is intentionally global: a base is the scope itself,
so it has no parent ``X-Knowledge-Base`` context, and ``/health``/``/ready`` are
operational endpoints outside any base (R1's mandatory context governs the
*owned* objects - items, versions, chunks, jobs - not base bootstrap or liveness).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from mx_knowledge.api.deps import get_knowledge_base_service
from mx_knowledge.api.errors import ERROR_RESPONSES, ApiError
from mx_knowledge.api.models import (
    KnowledgeBaseCreate,
    KnowledgeBasePage,
    KnowledgeBaseRead,
)
from mx_knowledge.knowledge_bases.service import KnowledgeBaseService

router = APIRouter(prefix="/v1/knowledge-bases", tags=["knowledge bases"])

LimitParam = Annotated[int, Query(ge=1, le=100)]
OffsetParam = Annotated[int, Query(ge=0)]


@router.post(
    "",
    response_model=KnowledgeBaseRead,
    status_code=status.HTTP_201_CREATED,
    responses=ERROR_RESPONSES,
)
async def create_knowledge_base(
    body: KnowledgeBaseCreate,
    service: Annotated[KnowledgeBaseService, Depends(get_knowledge_base_service)],
) -> KnowledgeBaseRead:
    kb = await service.create(name=body.name, language=body.language)
    return KnowledgeBaseRead.from_orm_model(kb)


@router.get("", response_model=KnowledgeBasePage, responses=ERROR_RESPONSES)
async def list_knowledge_bases(
    service: Annotated[KnowledgeBaseService, Depends(get_knowledge_base_service)],
    limit: LimitParam = 20,
    offset: OffsetParam = 0,
) -> KnowledgeBasePage:
    rows, total = await service.list(limit=limit, offset=offset)
    return KnowledgeBasePage(
        items=[KnowledgeBaseRead.from_orm_model(kb) for kb in rows],
        limit=limit,
        offset=offset,
        total=total,
    )


@router.get("/{knowledge_base_id}", response_model=KnowledgeBaseRead, responses=ERROR_RESPONSES)
async def get_knowledge_base(
    knowledge_base_id: uuid.UUID,
    service: Annotated[KnowledgeBaseService, Depends(get_knowledge_base_service)],
) -> KnowledgeBaseRead:
    kb = await service.get(knowledge_base_id)
    if kb is None:
        raise ApiError(404, "not_found", "knowledge base not found")
    return KnowledgeBaseRead.from_orm_model(kb)
