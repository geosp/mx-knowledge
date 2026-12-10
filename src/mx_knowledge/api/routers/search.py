"""``/v1/search`` - lexical search over ready content (tasks 1.2 + 2.2 consumer)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from mx_knowledge.api.deps import KnowledgeBaseId, get_search_service
from mx_knowledge.api.errors import ERROR_RESPONSES
from mx_knowledge.api.models import SearchResponse, SearchResult
from mx_knowledge.retrieval.lexical import LexicalSearchService

router = APIRouter(prefix="/v1", tags=["search"])


@router.get("/search", response_model=SearchResponse, responses=ERROR_RESPONSES)
async def search(
    knowledge_base_id: KnowledgeBaseId,
    service: Annotated[LexicalSearchService, Depends(get_search_service)],
    q: Annotated[str, Query(min_length=1, max_length=1000)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> SearchResponse:
    """Ranked lexical hits for one base, bounded and stably ordered (R15).

    Only versions whose creating ingestion job is ``ready`` are searchable, and
    each hit carries its evidence: chunk text, item/version ids, source span.
    """
    hits = await service.search(knowledge_base_id=knowledge_base_id, query=q, limit=limit)
    return SearchResponse(
        query=q,
        limit=limit,
        results=[SearchResult.from_hit(hit) for hit in hits],
    )
