"""The blob store contract (D2, R5).

A narrow ``Protocol`` with content-addressed keys (``sha256/<hex>``), so ``put``
is idempotent: the same bytes always map to the same key. Callers only ever see
this taxonomy — never an SDK's exception types — via the four errors below.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

# Object keys are the hex sha256 of the bytes, under a fixed namespace prefix.
KEY_PREFIX = "sha256/"


def content_key(data: bytes) -> str:
    return KEY_PREFIX + hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class BlobRef:
    """A reference to a stored object: its content-addressed key + shape."""

    key: str
    size_bytes: int

    @property
    def checksum(self) -> str:
        return self.key.removeprefix(KEY_PREFIX)

    @classmethod
    def from_bytes(cls, data: bytes) -> BlobRef:
        return cls(key=content_key(data), size_bytes=len(data))


@dataclass(frozen=True)
class BlobStat:
    key: str
    size_bytes: int


class BlobStoreError(Exception):
    """Base for the narrow blob-store error taxonomy callers may catch."""


class NotFoundError(BlobStoreError):
    """No object exists at the given key."""


class CorruptError(BlobStoreError):
    """Stored bytes do not match the checksum implied by their key."""


class UnauthorizedError(BlobStoreError):
    """The configured credentials are not allowed to access the store."""


class UnavailableError(BlobStoreError):
    """The store could not be reached (transient; retryable)."""


@runtime_checkable
class BlobStore(Protocol):
    """Content-addressed object store. ``delete``/``list_objects`` are part of the
    interface for completeness but ship untested this slice — the deletion plan
    owns their cross-base ref-counting semantics (D2).
    """

    async def put(self, data: bytes) -> BlobRef: ...

    async def get(self, ref: BlobRef) -> bytes: ...

    async def stat(self, ref: BlobRef) -> BlobStat: ...

    async def delete(self, ref: BlobRef) -> None: ...

    async def list_objects(self) -> list[str]: ...


__all__ = [
    "KEY_PREFIX",
    "BlobRef",
    "BlobStat",
    "BlobStore",
    "BlobStoreError",
    "CorruptError",
    "NotFoundError",
    "UnavailableError",
    "UnauthorizedError",
    "content_key",
]
