"""Shared blob-store contract assertions (D2, D8).

Both backends run the exact same checks: the in-memory fake offline and the
SeaweedFS/S3 adapter under the integration marker. ``put/get/stat`` only —
``delete``/``list_objects`` ship untested (the deletion plan owns them).
"""

from __future__ import annotations

import pytest

from mx_knowledge.storage.blobstore import BlobRef, BlobStore, NotFoundError, content_key


async def assert_blob_store_contract(store: BlobStore) -> None:
    data = b"hello mx-knowledge"
    ref = await store.put(data)
    assert ref.key == content_key(data)
    assert ref.size_bytes == len(data)

    assert await store.get(ref) == data
    stat = await store.stat(ref)
    assert stat.size_bytes == len(data)

    # Idempotent content-addressed put: same bytes → same key, still retrievable.
    ref2 = await store.put(data)
    assert ref2.key == ref.key
    assert await store.get(ref2) == data

    # Different bytes → different key, independently retrievable.
    other = await store.put(b"different bytes")
    assert other.key != ref.key
    assert await store.get(other) == b"different bytes"

    # A well-formed but absent key maps to NotFound on both get and stat.
    missing = BlobRef(key=content_key(b"never-stored"), size_bytes=12)
    with pytest.raises(NotFoundError):
        await store.get(missing)
    with pytest.raises(NotFoundError):
        await store.stat(missing)
