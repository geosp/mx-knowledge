"""The durable ingestion workflow (task 2.1, R7, D3).

The workflow is deterministic and exchanges **ids and refs only**: it receives the
knowledge-base id and the ingestion-job id (the job row already holds the staged
artifact ref) and passes just those ids to its activities. Request bytes never enter
the workflow input and never enter workflow history, which is what the 64 KiB
history-size guard test enforces (D3). All I/O lives in the activities.

Activity failures are settled observably inside the activities (job -> failed);
cancellation cooperative inside them too (job -> cancelled), so the workflow body
stays a thin, deterministic sequence (R8).
"""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

# Activity definition names (the workflow references activities by name so it does
# not depend on the dependency-bearing activity objects that only a worker holds).
REGISTER_ARTIFACT_ACTIVITY = "register_artifact"
CREATE_VERSION_ACTIVITY = "create_version_and_chunks"

_ACTIVITY_TIMEOUT = timedelta(minutes=2)

# Deterministic failures a retry cannot fix: a missing job row, a non-UTF-8 payload,
# and a chunk count over the cap (R16). Everything else retries with backoff.
_NON_RETRYABLE = [
    "mx_knowledge.activities.ingestion.JobNotFoundError",
    "mx_knowledge.activities.ingestion.InvalidPayloadError",
    "mx_knowledge.ingestion.chunking.ChunkLimitExceeded",
]

_RETRY_POLICY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=30),
    maximum_attempts=20,
    non_retryable_error_types=_NON_RETRYABLE,
)


@workflow.defn
class IngestionWorkflow:
    """Persist one staged ingestion: register the artifact, then the content."""

    @workflow.run
    async def run(self, knowledge_base_id: str, ingestion_job_id: str) -> None:
        await workflow.execute_activity(
            REGISTER_ARTIFACT_ACTIVITY,
            args=[knowledge_base_id, ingestion_job_id],
            start_to_close_timeout=_ACTIVITY_TIMEOUT,
            retry_policy=_RETRY_POLICY,
        )
        await workflow.execute_activity(
            CREATE_VERSION_ACTIVITY,
            args=[knowledge_base_id, ingestion_job_id],
            start_to_close_timeout=_ACTIVITY_TIMEOUT,
            retry_policy=_RETRY_POLICY,
        )


__all__ = [
    "CREATE_VERSION_ACTIVITY",
    "REGISTER_ARTIFACT_ACTIVITY",
    "IngestionWorkflow",
]
