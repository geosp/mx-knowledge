"""The durable ingestion workflow (task 2.1, R7, D3).

The workflow is deterministic and exchanges **ids and refs only**: it receives the
knowledge-base id and the ingestion-job id (the job row already holds the staged
artifact ref) and passes just those ids to its activities. Request bytes never enter
the workflow input and never enter workflow history, which is what the 64 KiB
history-size guard test enforces (D3). All I/O lives in the activities.

Job-state transitions and cancellation are owned elsewhere (activities do the
compare-and-set state writes; the service records ``cancelled`` and requests the
Temporal cancel, decision-log 2026-12-09). The workflow body stays a thin,
deterministic sequence. Its only failure duty is to settle the job when the whole
workflow gives up (activity retries exhausted, a timeout, or a deterministic error):
it runs the ``finalize_failure`` activity so the job reaches ``failed`` rather than
stranding ``processing`` (R9). A genuine workflow *cancel* raises
``CancelledError`` here (not ``ActivityError``), so it is not finalized - the service
already recorded ``cancelled``.
"""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

# Activity definition names (the workflow references activities by name so it does
# not depend on the dependency-bearing activity objects that only a worker holds).
REGISTER_ARTIFACT_ACTIVITY = "register_artifact"
CREATE_VERSION_ACTIVITY = "create_version_and_chunks"
FINALIZE_FAILURE_ACTIVITY = "finalize_failure"

_ACTIVITY_TIMEOUT = timedelta(minutes=2)
_FINALIZE_TIMEOUT = timedelta(seconds=30)

# Deterministic failures a retry cannot fix: a missing job row, a non-UTF-8 payload,
# and a chunk count over the cap (R16). Everything else retries with backoff. The
# activities report these names as the ApplicationError ``type`` (matching the
# qualname), so the list drives both activity non-retryability and the guard's flag.
NON_RETRYABLE_ERROR_TYPES = [
    "mx_knowledge.activities.ingestion.JobNotFoundError",
    "mx_knowledge.activities.ingestion.InvalidPayloadError",
    "mx_knowledge.ingestion.chunking.ChunkLimitExceeded",
]

_RETRY_POLICY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=30),
    maximum_attempts=20,
    non_retryable_error_types=NON_RETRYABLE_ERROR_TYPES,
)

# The settle-the-job activity retries a few times but must not itself fail the
# workflow; it is a best-effort state write guarded by a compare-and-set.
_FINALIZE_RETRY = RetryPolicy(initial_interval=timedelta(seconds=1), maximum_attempts=5)


@workflow.defn
class IngestionWorkflow:
    """Persist one staged ingestion: register the artifact, then the content."""

    @workflow.run
    async def run(self, knowledge_base_id: str, ingestion_job_id: str) -> None:
        try:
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
        except ActivityError:
            # The workflow gave up (retries exhausted, a timeout, or a deterministic
            # error): settle the job observably, then re-raise so the run still fails
            # and the caller sees it. A workflow *cancel* raises CancelledError, which
            # is not caught here, so a cancel is left to the service's record.
            await workflow.execute_activity(
                FINALIZE_FAILURE_ACTIVITY,
                args=[knowledge_base_id, ingestion_job_id],
                start_to_close_timeout=_FINALIZE_TIMEOUT,
                retry_policy=_FINALIZE_RETRY,
            )
            raise


__all__ = [
    "CREATE_VERSION_ACTIVITY",
    "FINALIZE_FAILURE_ACTIVITY",
    "NON_RETRYABLE_ERROR_TYPES",
    "REGISTER_ARTIFACT_ACTIVITY",
    "IngestionWorkflow",
]
