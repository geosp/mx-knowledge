"""The one error shape every failure uses (R10: consistent errors).

Handlers raise :class:`ApiError` (or a mapped domain error); one exception
handler set renders them all as ``{"error": {"code": ..., "message": ...}}`` so
clients never parse FastAPI's default ``{"detail": ...}`` shape.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from mx_knowledge.api.models import ErrorEnvelope
from mx_knowledge.ingestion.contract import (
    TEXT_MEDIA_TYPES,
    ReservedProviderError,
    UnsupportedContentType,
)
from mx_knowledge.ingestion.service import (
    IdempotencyKeyConflictError,
    InvalidIdempotencyKeyError,
    StartFailedError,
)


class ApiError(Exception):
    """A deliberate API failure: an HTTP status, a machine code, and a message."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code, content={"error": {"code": code, "message": message}}
    )


# Domain errors mapped to the HTTP contract. UnsupportedContentType and
# ReservedProviderError both mean "not an accepted input" -> 415 (R16);
# StartFailedError means the durable job recorded the failure and the caller can
# retry the same idempotency key (R8).
_DOMAIN_MAP: dict[type[Exception], tuple[int, str]] = {
    UnsupportedContentType: (415, "unsupported_media_type"),
    ReservedProviderError: (415, "unsupported_media_type"),
    InvalidIdempotencyKeyError: (400, "invalid_idempotency_key"),
    IdempotencyKeyConflictError: (409, "idempotency_key_conflict"),
}


def _domain_handler(status: int, code: str) -> Any:
    async def handler(_: Request, exc: Exception) -> JSONResponse:
        return error_response(status, code, str(exc) or code)

    return handler


def _error(description: str) -> dict[str, Any]:
    return {"model": ErrorEnvelope, "description": description}


# One typed error body per deliberate status, declared on every operation so a
# generated client matches ``error_response`` (R10). Including 422 here overrides
# FastAPI's automatic ``HTTPValidationError`` schema (``openapi/utils.py`` adds it
# only when no 422/4XX/default response is present); the validation handlers below
# return the same ``{"error": ...}`` envelope, so the documented and returned 422
# finally agree.
ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: _error("invalid request: missing/blank Idempotency-Key, malformed id, or bad header"),
    404: _error("no such resource in this knowledge base"),
    405: _error("the path exists but not for this HTTP method"),
    409: _error("the Idempotency-Key was already used for different content"),
    413: _error("the request body exceeds the ingestion size limit"),
    415: _error("the content type is not an accepted input"),
    422: _error("a request parameter failed validation"),
    500: _error("an internal error, or the durable workflow could not be started"),
    503: _error("the service is not ready to serve the request"),
}

# ``create_ingestion`` reads its body from the raw ASGI stream to enforce the size
# cap before staging (R16), so it declares no body field and FastAPI emits no
# requestBody. Declare the accepted media types explicitly to keep the contract
# discoverable (M1). Idempotency-Key is required; the app patches its schema
# requiredness because a blank (present) key must 400 as a domain error, not 422.
INGESTION_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "description": "raw text/Markdown bytes; the media type must be an accepted type (R16)",
        "content": {media: {"schema": {"type": "string"}} for media in sorted(TEXT_MEDIA_TYPES)},
    }
}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return error_response(exc.status_code, exc.code, exc.message)

    for exc_type, (status, code) in _DOMAIN_MAP.items():
        app.add_exception_handler(exc_type, _domain_handler(status, code))

    @app.exception_handler(StartFailedError)
    async def _start_failed(_: Request, exc: StartFailedError) -> JSONResponse:
        return error_response(
            500,
            "start_failed",
            "the durable workflow could not be started; the job was marked failed "
            "and can be retried with the same idempotency key",
        )

    @app.exception_handler(RequestValidationError)
    async def _invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        first: Any = exc.errors()[0] if exc.errors() else {}
        location = ".".join(str(part) for part in first.get("loc", []))
        return error_response(422, "invalid_request", f"invalid {location}: {first.get('msg', '')}")

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        return error_response(exc.status_code, code, str(exc.detail))

    @app.exception_handler(Exception)
    async def _internal(_: Request, __: Exception) -> JSONResponse:
        # Never echo the exception text: request payloads are untrusted and must
        # not reflect back (D3/R7 scrub the same bytes off the other paths).
        return error_response(500, "internal_error", "internal error")


__all__ = [
    "ERROR_RESPONSES",
    "INGESTION_BODY",
    "ApiError",
    "error_response",
    "register_error_handlers",
]
