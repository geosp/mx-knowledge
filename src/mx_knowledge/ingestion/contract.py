"""Normalized ingestion contract and deterministic provider selection (D5, R7).

A submitted payload is normalized once at the edge and routed to its provider by a
static rule keyed on the media type - never by asking a generative model how to
handle a known type (D5). Only ``text/plain`` and ``text/markdown`` are handled in
this plan; other known media types map to provider adapters *reserved* for later
plans, and an unrecognized media type is refused. Selection is a pure lookup, so
routing a text/Markdown payload constructs no inference client (R11).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum


class UnsupportedContentType(ValueError):
    """The media type is not one this engine can route to any provider."""


class ReservedProviderError(NotImplementedError):
    """The media type routed to a provider adapter that later plans implement.

    Selection is a valid outcome, but running such a provider is out of scope for
    this plan; this error is raised only if a caller tries to execute it.
    """


class Provider(StrEnum):
    """The provider a payload routes to.

    ``TEXT`` is the only provider implemented in this plan. The reserved members
    name the adapter a later plan builds (document conversion, OCR, transcription,
    web extraction) so routing is total and testable now without any of those
    clients existing.
    """

    TEXT = "text"
    DOCUMENT = "document"
    OCR = "ocr"
    TRANSCRIPTION = "transcription"
    WEB = "web"


# Media types the TEXT provider handles in this plan.
TEXT_MEDIA_TYPES: frozenset[str] = frozenset({"text/plain", "text/markdown"})

# Media type -> reserved provider. Keyed exactly (post-parameter strip). Known
# non-text families are named so their routing is deterministic (D5); an
# unlisted type is unknown and refused rather than guessed.
RESERVED_BY_TYPE: dict[str, Provider] = {
    "application/pdf": Provider.OCR,
    "image/png": Provider.OCR,
    "image/jpeg": Provider.OCR,
    "image/tiff": Provider.OCR,
    "audio/wav": Provider.TRANSCRIPTION,
    "audio/mpeg": Provider.TRANSCRIPTION,
    "audio/mp4": Provider.TRANSCRIPTION,
    "application/msword": Provider.DOCUMENT,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": Provider.DOCUMENT,
}


def media_type(content_type: str) -> str:
    """The type/subtype with any parameters (``; charset=...``) stripped."""
    return content_type.split(";", 1)[0].strip().lower()


def provider_for_content_type(
    content_type: str, *, accepted_text_types: Sequence[str] | None = None
) -> Provider:
    """Route a media type to its provider by rule (D5), constructing nothing.

    ``accepted_text_types`` lets the caller narrow the set of text types treated
    as ``TEXT`` (the ingestion settings' ``accepted_content_types``); the default
    is the full text family. Raises :class:`UnsupportedContentType` for a type no
    provider handles.
    """
    mtype = media_type(content_type)
    accepted = TEXT_MEDIA_TYPES if accepted_text_types is None else frozenset(accepted_text_types)
    if mtype in accepted:
        return Provider.TEXT
    reserved = RESERVED_BY_TYPE.get(mtype)
    if reserved is None:
        raise UnsupportedContentType(f"no provider handles content type '{content_type}'")
    return reserved


@dataclass(frozen=True)
class NormalizedIngestion:
    """A payload normalized for ingestion and the provider it routed to.

    ``text`` is the decoded payload for the ``TEXT`` provider; it is ``None`` for a
    reserved provider, whose client (and so its decoding) a later plan supplies.
    """

    provider: Provider
    content_type: str
    text: str | None


def normalize_ingestion(
    content_type: str,
    data: bytes,
    *,
    accepted_text_types: Sequence[str] | None = None,
) -> NormalizedIngestion:
    """Normalize a submitted payload and select its provider by rule (D5, R7)."""
    provider = provider_for_content_type(content_type, accepted_text_types=accepted_text_types)
    if provider is not Provider.TEXT:
        return NormalizedIngestion(provider=provider, content_type=content_type, text=None)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UnsupportedContentType(f"'{content_type}' payload is not valid UTF-8 text") from exc
    return NormalizedIngestion(provider=provider, content_type=content_type, text=text)


def ensure_runnable(provider: Provider) -> None:
    """Raise if ``provider`` is a reserved adapter this plan does not implement."""
    if provider is not Provider.TEXT:
        raise ReservedProviderError(
            f"the '{provider.value}' provider adapter is reserved for a later plan "
            "and is not implemented in this slice"
        )


__all__ = [
    "RESERVED_BY_TYPE",
    "TEXT_MEDIA_TYPES",
    "NormalizedIngestion",
    "Provider",
    "ReservedProviderError",
    "UnsupportedContentType",
    "ensure_runnable",
    "media_type",
    "normalize_ingestion",
    "provider_for_content_type",
]
