"""In-memory blob store used by offline tests (D2, D8, R13)."""

from __future__ import annotations

from mx_knowledge.storage.blobstore import (
    BlobRef,
    BlobStat,
    CorruptError,
    NotFoundError,
    content_key,
)


class InMemoryBlobStore:
    """Satisfies the :class:`~mx_knowledge.storage.blobstore.BlobStore` contract."""

    def __init__(self) -> None:
        self._objects: dict[str, bytes] = {}

    async def put(self, data: bytes) -> BlobRef:
        ref = BlobRef.from_bytes(data)
        self._objects[ref.key] = data
        return ref

    async def get(self, ref: BlobRef) -> bytes:
        data = self._objects.get(ref.key)
        if data is None:
            raise NotFoundError(ref.key)
        if content_key(data) != ref.key:
            raise CorruptError(ref.key)
        return data

    async def stat(self, ref: BlobRef) -> BlobStat:
        data = self._objects.get(ref.key)
        if data is None:
            raise NotFoundError(ref.key)
        return BlobStat(key=ref.key, size_bytes=len(data))

    async def delete(self, ref: BlobRef) -> None:
        # Untested this slice (D2); present for interface completeness.
        self._objects.pop(ref.key, None)

    async def list_objects(self) -> list[str]:
        # Untested this slice (D2); present for interface completeness.
        return sorted(self._objects)
