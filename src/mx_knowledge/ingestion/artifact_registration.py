"""Convergent, content-addressed artifact registration (D2, R5).

Order of operations, deliberately:

1. ``put`` the bytes first, OUTSIDE any DB transaction, so no lock is held
   across the upload (d2). The key is content-addressed, so this is idempotent.
2. Register the ``artifact`` row as ``pending`` and commit it, so a crash here
   leaves a durable pending row rather than a lost insert.
3. ``stat`` to confirm the object really landed in the store. If the store is
   unavailable the row stays ``pending`` and a retry re-confirms it.
4. Mark it ``present``.

A retried or concurrent upload re-puts the same key (same bytes → same key) and
re-runs the same steps, so the state converges to ``present`` with exactly one
row: the ``(knowledge_base_id, checksum)`` unique constraint (notes.md#d9) is the
guard against a duplicate insert.
"""

from __future__ import annotations

from mx_knowledge.persistence.models import Artifact
from mx_knowledge.persistence.repository import KnowledgeBaseUnitOfWork
from mx_knowledge.storage.blobstore import BlobStore


async def register_artifact(
    uow: KnowledgeBaseUnitOfWork, store: BlobStore, *, data: bytes, content_type: str
) -> Artifact:
    ref = await store.put(data)

    existing = await uow.find(Artifact, checksum=ref.checksum)
    if existing is None:
        artifact = Artifact(
            checksum=ref.checksum,
            storage_key=ref.key,
            content_type=content_type,
            size_bytes=ref.size_bytes,
            status="pending",
        )
        await uow.add(artifact)
        await uow.flush()
        await uow.commit()  # the pending row is now durable
    else:
        artifact = existing

    # Confirm the object landed; a store error leaves the row pending for retry.
    await store.stat(ref)

    artifact.status = "present"
    await uow.commit()
    return artifact


__all__ = ["register_artifact"]
