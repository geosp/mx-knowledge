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
row. The pending-row insert is ``INSERT … ON CONFLICT (knowledge_base_id,
checksum) DO NOTHING`` (notes.md#d9), so a concurrent upload whose insert loses
the race is a no-op rather than a ``UniqueViolation``; the row is then re-found
scoped to this base and driven to ``present`` by both callers.
"""

from __future__ import annotations

import uuid

from sqlalchemy.dialects.postgresql import insert as pg_insert

from mx_knowledge.persistence.models import Artifact
from mx_knowledge.persistence.repository import KnowledgeBaseUnitOfWork
from mx_knowledge.storage.blobstore import BlobRef, BlobStore


async def register_artifact_from_ref(
    uow: KnowledgeBaseUnitOfWork, store: BlobStore, *, ref: BlobRef, content_type: str
) -> Artifact:
    """Register (or converge) the ``artifact`` row for an already-stored object.

    The bytes are assumed already in the store (the ingestion application service
    staged them; see D3/d2), so this performs steps 2-4 only: a convergent
    pending-row insert, a ``stat`` confirm, then ``present``. It holds no ``put``
    and no transaction across the upload (d2, IN12)."""
    # 2. Convergent pending-row insert: a concurrent upload whose insert loses
    # the race is a no-op (DO NOTHING), not a UniqueViolation, so both callers
    # converge. The row is committed here so a crash leaves a durable pending
    # row rather than a lost insert.
    stmt = (
        pg_insert(Artifact)
        .values(
            id=uuid.uuid4(),
            knowledge_base_id=uow.scope.knowledge_base_id,
            checksum=ref.checksum,
            storage_key=ref.key,
            content_type=content_type,
            size_bytes=ref.size_bytes,
            status="pending",
        )
        .on_conflict_do_nothing(index_elements=["knowledge_base_id", "checksum"])
    )
    await uow.execute_insert(stmt)
    await uow.commit()  # the pending row (ours or a winner's) is now durable

    # 3. Re-find the single row scoped to this base (the insert-or-conflict
    # guarantees exactly one), then confirm the object landed. A store error
    # leaves the row pending for a retry that re-puts the same key.
    artifact = await uow.find(Artifact, checksum=ref.checksum)
    if artifact is None:  # pragma: no cover - the insert guarantees a row
        raise AssertionError("artifact row vanished after convergent insert")
    await store.stat(ref)

    # 4. Mark present; both callers write the same value, so it is idempotent.
    artifact.status = "present"
    await uow.commit()
    return artifact


async def register_artifact(
    uow: KnowledgeBaseUnitOfWork, store: BlobStore, *, data: bytes, content_type: str
) -> Artifact:
    """Put the bytes then converge the ``artifact`` row (D2, R5).

    The ``put`` is idempotent (content-addressed) and runs OUTSIDE any DB
    transaction, so no lock is held across the upload (d2). The row registration is
    the shared, ref-based step used by the ingestion activity once the service has
    already staged the bytes (D3, IN12)."""
    ref = await store.put(data)
    return await register_artifact_from_ref(uow, store, ref=ref, content_type=content_type)


__all__ = ["register_artifact", "register_artifact_from_ref"]
