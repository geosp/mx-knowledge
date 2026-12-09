"""Offline blob-store tests: interface + in-memory contract (tasks 4.1, 4.2, 5.1)."""

from __future__ import annotations

import asyncio

from blobstore_contract import assert_blob_store_contract

from mx_knowledge.storage.blobstore import (
    BlobRef,
    BlobStore,
    CorruptError,
    NotFoundError,
    UnauthorizedError,
    UnavailableError,
    content_key,
)
from mx_knowledge.storage.memory import InMemoryBlobStore


def test_inmemory_satisfies_protocol() -> None:
    assert isinstance(InMemoryBlobStore(), BlobStore)


def test_error_taxonomy_is_a_narrow_hierarchy() -> None:
    from mx_knowledge.storage.blobstore import BlobStoreError

    for exc in (NotFoundError, CorruptError, UnauthorizedError, UnavailableError):
        assert issubclass(exc, BlobStoreError)


def test_content_key_is_deterministic_and_prefixed() -> None:
    key = content_key(b"abc")
    assert key.startswith("sha256/")
    assert key == content_key(b"abc")
    assert key != content_key(b"abd")
    # checksum property recovers the hex without the prefix
    assert BlobRef.from_bytes(b"abc").checksum == key.removeprefix("sha256/")


def test_inmemory_blob_store_contract() -> None:
    asyncio.run(assert_blob_store_contract(InMemoryBlobStore()))
