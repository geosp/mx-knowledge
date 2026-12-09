"""Offline tests for the normalized ingestion contract and provider rule (1.1)."""

from __future__ import annotations

import pytest

from mx_knowledge.ingestion.contract import (
    NormalizedIngestion,
    Provider,
    ReservedProviderError,
    UnsupportedContentType,
    ensure_runnable,
    media_type,
    normalize_ingestion,
    provider_for_content_type,
)


def test_text_and_markdown_route_to_text_provider() -> None:
    assert provider_for_content_type("text/markdown") == Provider.TEXT
    assert provider_for_content_type("text/plain") == Provider.TEXT


def test_parameters_are_stripped_before_matching() -> None:
    assert media_type("text/markdown; charset=utf-8") == "text/markdown"
    assert provider_for_content_type("text/plain; charset=UTF-8") == Provider.TEXT


def test_reserved_types_route_to_reserved_providers_without_running() -> None:
    assert provider_for_content_type("application/pdf") == Provider.OCR
    assert provider_for_content_type("audio/wav") == Provider.TRANSCRIPTION
    assert provider_for_content_type("application/pdf") != Provider.TEXT
    # Selecting a reserved provider is valid, but running it is out of scope here.
    with pytest.raises(ReservedProviderError):
        ensure_runnable(provider_for_content_type("application/pdf"))
    # The text provider is runnable.
    ensure_runnable(provider_for_content_type("text/markdown"))


def test_unknown_type_is_refused() -> None:
    with pytest.raises(UnsupportedContentType):
        provider_for_content_type("application/octet-stream")


def test_normalize_text_decodes_utf8() -> None:
    result = normalize_ingestion("text/markdown", b"# Title\nbody")
    assert isinstance(result, NormalizedIngestion)
    assert result.provider == Provider.TEXT
    assert result.text == "# Title\nbody"


def test_normalize_reserved_has_no_decoded_text() -> None:
    result = normalize_ingestion("application/pdf", b"%PDF-1.4 ...")
    assert result.provider == Provider.OCR
    assert result.text is None


def test_normalize_rejects_non_utf8_text_payload() -> None:
    with pytest.raises(UnsupportedContentType):
        normalize_ingestion("text/plain", b"\xff\xfe invalid utf8")


def test_accepted_text_types_narrows_the_text_family() -> None:
    # If the caller accepts only text/plain, markdown falls through to unsupported.
    with pytest.raises(UnsupportedContentType):
        provider_for_content_type("text/markdown", accepted_text_types=["text/plain"])
    assert provider_for_content_type("text/plain", accepted_text_types=["text/plain"]) == (
        Provider.TEXT
    )


def test_routing_text_requires_no_model_call() -> None:
    """Routing a text/markdown payload is a pure rule. The contract module imports
    no inference/LLM client, so selecting a provider cannot make a model call (R11)."""
    import ast
    import inspect

    import mx_knowledge.ingestion.contract as contract

    tree = ast.parse(inspect.getsource(contract))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    names = " ".join(imported).lower()
    assert not any(bad in names for bad in ("inference", "openai", "llm", "model"))
    assert provider_for_content_type("text/markdown") == Provider.TEXT
