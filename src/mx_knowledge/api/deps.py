"""Request-scoped wiring: state, the knowledge-base header, and service providers.

Handlers get their application services here; the only request handling that
lives in this layer is HTTP mechanics - reading the mandatory
``X-Knowledge-Base`` context (R1) and streaming a bounded request body (R16).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Request
from temporalio.client import Client

from mx_knowledge.api.errors import ApiError
from mx_knowledge.config import Settings
from mx_knowledge.ingestion.contract import media_type
from mx_knowledge.ingestion.service import IngestionService
from mx_knowledge.knowledge_bases.service import KnowledgeBaseService
from mx_knowledge.knowledge_items.service import KnowledgeItemService
from mx_knowledge.persistence.db import SessionProvider
from mx_knowledge.retrieval.lexical import LexicalSearchService
from mx_knowledge.storage.blobstore import BlobStore
from mx_knowledge.workers.ingestion_worker import ingest_queue

KNOWLEDGE_BASE_HEADER = "X-Knowledge-Base"


@dataclass
class AppState:
    """Everything the API injects; ``temporal_client`` is connected at startup."""

    settings: Settings
    db: SessionProvider
    store: BlobStore
    temporal_client: Client | None = None


def get_state(request: Request) -> AppState:
    state: AppState = request.app.state.mxk
    return state


async def require_knowledge_base(
    request: Request,
    x_knowledge_base: Annotated[str, Header(alias=KNOWLEDGE_BASE_HEADER)],
) -> uuid.UUID:
    """The mandatory knowledge-base context for scoped routes (R1, task 1.3).

    A missing header fails FastAPI validation (422 in the one error shape), a
    malformed id -> 400, and a base that does not exist -> 404 not-found (R1's
    explicit rule: a nonexistent base never reads as an empty success). The
    returned id is threaded into every service call, which each resolve it into
    the repository's mandatory KB scope.
    """
    try:
        kb = uuid.UUID(x_knowledge_base)
    except ValueError as exc:
        raise ApiError(400, "invalid_knowledge_base", "X-Knowledge-Base must be a UUID") from exc
    exists = await KnowledgeBaseService(get_state(request).db).exists(kb)
    if not exists:
        raise ApiError(404, "not_found", "knowledge base not found")
    return kb


KnowledgeBaseId = Annotated[uuid.UUID, Depends(require_knowledge_base)]


def get_knowledge_base_service(request: Request) -> KnowledgeBaseService:
    return KnowledgeBaseService(get_state(request).db)


def get_items_service(request: Request) -> KnowledgeItemService:
    return KnowledgeItemService(get_state(request).db)


def get_search_service(request: Request) -> LexicalSearchService:
    return LexicalSearchService(get_state(request).db)


def get_ingestion_service(request: Request) -> IngestionService:
    state = get_state(request)
    if state.temporal_client is None:  # pragma: no cover - only pre-startup
        raise ApiError(503, "not_ready", "the Temporal client is not connected yet")
    return IngestionService(
        db=state.db,
        store=state.store,
        client=state.temporal_client,
        task_queue=ingest_queue(state.settings.temporal.queue_prefix),
        accepted_content_types=list(state.settings.ingestion.accepted_content_types),
    )


async def read_limited_body(request: Request, limit: int) -> bytes:
    """Stream the request body, refusing it at 413 the moment it exceeds ``limit``.

    The bound is enforced while streaming (never ``await request.body()`` first),
    so an over-limit request is refused rather than buffered (R16).
    """
    received = bytearray()
    async for chunk in request.stream():
        received += chunk
        if len(received) > limit:
            raise ApiError(
                413, "payload_too_large", f"body exceeds the {limit}-byte ingestion limit"
            )
    return bytes(received)


def ensure_accepted_media_type(content_type: str, accepted: list[str]) -> str:
    """415 before any acceptance/side effect when the media type is not accepted (R16)."""
    if media_type(content_type) not in accepted:
        raise ApiError(
            415,
            "unsupported_media_type",
            f"content type '{content_type or 'unknown'}' is not an accepted input "
            f"(accepted: {', '.join(accepted)})",
        )
    return content_type


__all__ = [
    "KNOWLEDGE_BASE_HEADER",
    "AppState",
    "KnowledgeBaseId",
    "ensure_accepted_media_type",
    "get_ingestion_service",
    "get_items_service",
    "get_knowledge_base_service",
    "get_search_service",
    "get_state",
    "read_limited_body",
    "require_knowledge_base",
]
