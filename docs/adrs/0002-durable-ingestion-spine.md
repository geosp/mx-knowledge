---
status: accepted
date: 2026-12-10
supersedes: null
plan: docs/plans/2026-12-08-store-find-imported-knowledge
---

# ADR-0002: Durable ingestion on Temporal with ids-only payloads and compare-and-set job state

## Context

Ingestion must survive retries, restarts, cancellation and replies lost in transit without
duplicating or corrupting stored knowledge, and every later modality (OCR, conversion,
transcription, web) reuses the same spine. A plain task queue gives no durable execution. Putting
request bytes in workflow inputs bloats Temporal history and leaks content into it. Fixing races
with compensation steps after the fact is fragile.

## Decision

We will run ingestion as Temporal workflows whose inputs and outputs are ids and refs only,
enforced by a history-size test guard, with all I/O in activities. The workflow id is the caller's
idempotency key, namespaced by knowledge base, with `ALLOW_DUPLICATE_FAILED_ONLY`. Imports are
effectively-once through unique keys and `INSERT … ON CONFLICT`: the artifact by
`(knowledge_base_id, checksum)`, the source by `(knowledge_base_id, artifact_id)`, the chunk by
`(content_version_id, start_offset)` and the job by `(knowledge_base_id, idempotency_key)`. Every
job state change is a compare-and-set `UPDATE … WHERE state IN (legal sources)` with a row-count
check. Content commits only in the same transaction that wins `processing` → `ready`.

## Consequences

- Retries and replays produce the same persisted result; a concurrent cancel or completion can't
  clobber the other.
- Each content version records the job that created it, so whether it is searchable has one answer.
- Cancellation belongs to the service (it writes `cancelled` before cancelling the workflow);
  activities never write a terminal state.
- Activity errors reach Temporal without their message text, so payloads stay out of history.
- External providers aren't idempotent. Calling them needs more than this: the integration plan
  adds an `idempotency_keys` table and advisory-lock fencing, so a newer attempt is never overtaken
  by an older one.
- A `queued` row left by a crash before the workflow started is recovered only by a same-key retry
  until an ops plan adds automatic reconciliation.
