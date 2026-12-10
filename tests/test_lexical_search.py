"""Offline guards for the lexical search service (task 2.2 verify: no fusion stub ships).

Pure boundary behavior (no session opened) plus the structural guarantee that
D10 holds: exactly one concrete ranked-result service ships, with no
per-retriever/fusion seam anticipatory surface.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest

import mx_knowledge.retrieval
from mx_knowledge.persistence.db import SessionProvider
from mx_knowledge.persistence.repository import MissingKnowledgeBaseScope
from mx_knowledge.retrieval.lexical import LexicalSearchService

_KB = str(uuid.uuid4())


def _service() -> LexicalSearchService:
    # The guard paths raise before any session is opened, so the provider is unused.
    return LexicalSearchService(SessionProvider(None))  # type: ignore[arg-type]


def test_missing_kb_scope_is_refused_before_any_query() -> None:
    # scope is parsed before the session opens, so this runs offline (R1).
    with pytest.raises(MissingKnowledgeBaseScope):
        asyncio.run(_service().search(knowledge_base_id=None, query="x", limit=5))


def test_nonpositive_limit_is_refused() -> None:
    with pytest.raises(ValueError):
        asyncio.run(_service().search(knowledge_base_id=_KB, query="x", limit=0))


def test_blank_query_returns_no_hits_without_touching_the_database() -> None:
    assert asyncio.run(_service().search(knowledge_base_id=_KB, query="   ", limit=5)) == []


def test_no_fusion_seam_ships() -> None:
    # D10: the fusion seam and RRF arrive with the retrieval plan. Nothing here may
    # anticipate it - the retrieval package exports exactly the one service.
    exported = {name for name in dir(mx_knowledge.retrieval) if not name.startswith("_")}
    assert exported == {"LexicalSearchService", "SearchHit", "lexical"}
