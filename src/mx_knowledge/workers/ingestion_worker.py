"""Ingestion worker service (Phase 02 rollout).

The worker polls a task queue namespaced by an env prefix (``<prefix>-ingestion``) so
test workers never pull live work, and registers the ingestion workflow and the
dependency-bearing activities. This is the process the Compose stack adds now that
activity code exists (Phase 02 rollout).
"""

from __future__ import annotations

import asyncio
from typing import Any

from temporalio.client import Client
from temporalio.worker import Worker

from mx_knowledge.activities.ingestion import IngestionActivities
from mx_knowledge.config import IngestionSettings, Settings, get_settings
from mx_knowledge.persistence.db import SessionProvider
from mx_knowledge.storage.blobstore import BlobStore
from mx_knowledge.storage.s3 import S3BlobStore
from mx_knowledge.workflows.ingestion import IngestionWorkflow

WORKFLOWS = [IngestionWorkflow]


def ingest_queue(queue_prefix: str) -> str:
    return f"{queue_prefix}-ingestion"


def make_activities(
    db: SessionProvider, store: BlobStore, ingestion: IngestionSettings
) -> IngestionActivities:
    return IngestionActivities(
        db=db,
        store=store,
        max_chunk_chars=ingestion.max_chunk_chars,
        max_chunk_count=ingestion.max_chunk_count,
    )


def activity_defs(activities: IngestionActivities) -> list[Any]:
    """The worker's activity set - the single source of truth (test and prod share it).

    Kept here (not copied into tests) so adding/renaming an activity can never leave
    one suite green while another runs a different set (P03-R5-N8).
    """
    return [
        activities.register_artifact,
        activities.create_version_and_chunks,
        activities.finalize_failure,
    ]


async def build_worker(client: Client, settings: Settings) -> Worker:
    db = SessionProvider.from_url(settings.database.url())
    store = S3BlobStore.from_settings(settings.object_store)
    activities = make_activities(db, store, settings.ingestion)
    return Worker(
        client,
        task_queue=ingest_queue(settings.temporal.queue_prefix),
        workflows=WORKFLOWS,
        activities=activity_defs(activities),
    )


async def run_worker() -> None:
    settings = get_settings()
    client = await Client.connect(settings.temporal.host, namespace=settings.temporal.namespace)
    worker = await build_worker(client, settings)
    async with worker:
        await asyncio.Event().wait()  # run until the process is stopped (production)


def main() -> None:  # pragma: no cover - production entrypoint
    asyncio.run(run_worker())


if __name__ == "__main__":  # pragma: no cover - process entrypoint
    main()


__all__ = [
    "WORKFLOWS",
    "activity_defs",
    "build_worker",
    "ingest_queue",
    "main",
    "make_activities",
    "run_worker",
]
