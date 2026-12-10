"""Readiness probing (Phase 03 impl-review P03-M1).

The DB round-trip behind ``/ready`` lives here, not in the route handler: D7
puts every database call outside handlers, and task 1.1's verify says services
are callable without FastAPI. Liveness (``/health``) needs no probe; this is
readiness of the system of record (D1). Object-store failures are deliberately
not probed - they are transient by contract and converge through ingestion
retries (D2/R5).
"""

from __future__ import annotations

from sqlalchemy import text

from mx_knowledge.persistence.db import SessionProvider


class ReadinessError(RuntimeError):
    """A required dependency did not answer the readiness probe."""


class ReadinessService:
    def __init__(self, db: SessionProvider) -> None:
        self._db = db

    async def check(self) -> None:
        """Raise :class:`ReadinessError` unless the system of record answers."""
        try:
            async with self._db.session() as session:
                await session.execute(text("SELECT 1"))
        except Exception as exc:
            # The driver's message can embed the DSN's host/port; never re-raise it.
            raise ReadinessError("the system of record is unreachable") from exc


__all__ = ["ReadinessError", "ReadinessService"]
