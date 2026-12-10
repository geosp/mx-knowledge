"""``/v1/knowledge-items`` (+ ``/versions``, version ``/chunks``) and ``/v1/chunks/{id}``.

Browsing over HTTP: every read is scoped by the ``X-Knowledge-Base`` header
(R1) and every response carries the source span (R3). Pagination is bounded
(``limit <= 100``) and totalled.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from mx_knowledge.api.deps import KnowledgeBaseId, get_items_service
from mx_knowledge.api.errors import ERROR_RESPONSES, ApiError
from mx_knowledge.api.models import (
    ChunkPage,
    ChunkRead,
    KnowledgeItemPage,
    KnowledgeItemRead,
    VersionPage,
    VersionRead,
)
from mx_knowledge.knowledge_items.service import KnowledgeItemService

router = APIRouter(prefix="/v1", tags=["knowledge items"])

LimitParam = Annotated[int, Query(ge=1, le=100)]
OffsetParam = Annotated[int, Query(ge=0)]


@router.get("/knowledge-items", response_model=KnowledgeItemPage, responses=ERROR_RESPONSES)
async def list_items(
    knowledge_base_id: KnowledgeBaseId,
    service: Annotated[KnowledgeItemService, Depends(get_items_service)],
    limit: LimitParam = 20,
    offset: OffsetParam = 0,
) -> KnowledgeItemPage:
    rows, total = await service.list_items(
        knowledge_base_id=knowledge_base_id, limit=limit, offset=offset
    )
    return KnowledgeItemPage(
        items=[KnowledgeItemRead.from_orm_model(i) for i in rows],
        limit=limit,
        offset=offset,
        total=total,
    )


@router.get(
    "/knowledge-items/{item_id}", response_model=KnowledgeItemRead, responses=ERROR_RESPONSES
)
async def get_item(
    item_id: uuid.UUID,
    knowledge_base_id: KnowledgeBaseId,
    service: Annotated[KnowledgeItemService, Depends(get_items_service)],
) -> KnowledgeItemRead:
    item = await service.get_item(knowledge_base_id=knowledge_base_id, item_id=item_id)
    if item is None:
        raise ApiError(404, "not_found", "knowledge item not found")
    return KnowledgeItemRead.from_orm_model(item)


@router.get(
    "/knowledge-items/{item_id}/versions",
    response_model=VersionPage,
    responses=ERROR_RESPONSES,
)
async def list_versions(
    item_id: uuid.UUID,
    knowledge_base_id: KnowledgeBaseId,
    service: Annotated[KnowledgeItemService, Depends(get_items_service)],
    limit: LimitParam = 20,
    offset: OffsetParam = 0,
) -> VersionPage:
    result = await service.list_versions(
        knowledge_base_id=knowledge_base_id, item_id=item_id, limit=limit, offset=offset
    )
    if result is None:
        raise ApiError(404, "not_found", "knowledge item not found")
    views, total = result
    return VersionPage(
        items=[VersionRead.from_view(v) for v in views], limit=limit, offset=offset, total=total
    )


@router.get(
    "/knowledge-items/{item_id}/versions/{version_id}/chunks",
    response_model=ChunkPage,
    responses=ERROR_RESPONSES,
)
async def list_version_chunks(
    item_id: uuid.UUID,
    version_id: uuid.UUID,
    knowledge_base_id: KnowledgeBaseId,
    service: Annotated[KnowledgeItemService, Depends(get_items_service)],
    limit: LimitParam = 20,
    offset: OffsetParam = 0,
) -> ChunkPage:
    # The version must belong to BOTH this base and this item; that ownership rule
    # is enforced inside the service (D7), so the handler only maps "missing" to 404.
    result = await service.list_chunks(
        knowledge_base_id=knowledge_base_id,
        item_id=item_id,
        version_id=version_id,
        limit=limit,
        offset=offset,
    )
    if result is None:
        raise ApiError(404, "not_found", "content version not found under this item")
    views, total = result
    return ChunkPage(
        items=[ChunkRead.from_view(c) for c in views], limit=limit, offset=offset, total=total
    )


@router.get("/chunks/{chunk_id}", response_model=ChunkRead, responses=ERROR_RESPONSES)
async def get_chunk(
    chunk_id: uuid.UUID,
    knowledge_base_id: KnowledgeBaseId,
    service: Annotated[KnowledgeItemService, Depends(get_items_service)],
) -> ChunkRead:
    """Retrieve one chunk by id with its source span - the evidence loop's last hop."""
    view = await service.get_chunk(knowledge_base_id=knowledge_base_id, chunk_id=chunk_id)
    if view is None:
        raise ApiError(404, "not_found", "chunk not found")
    return ChunkRead.from_view(view)
