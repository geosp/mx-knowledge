# impl-review · phase 02 · round 1 · Failure-and-retry lens

Coordinator note: run fresh-context, frozen diff `b684dc2..b1ba49f`, shell access to run the diff.
Report reproduced verbatim from the reviewer.

---

Review complete. I traced every long-running unit (stage-and-start service, workflow, the two activities and the `register_artifact_from_ref` helper) through the failure states, and read the reused helpers (repository/`execute_insert` KB filter, `SessionProvider`, state machine, blobstore, the `BEFORE INSERT` search-vector trigger in migration 0002) rather than assuming their behavior.

## Findings

### Major

**M1 — `cancel_job` can overwrite a job that already reached `ready` (ready→cancelled).**
`src/mx_knowledge/ingestion/service.py:106-113`. Requirement: R8/R9 and the activities module invariant at `src/mx_knowledge/activities/ingestion.py:12-20` ("a concurrent cancel wins and an in-flight activity cannot overwrite `cancelled` or resurrect a `ready` job").
Scenario: worker runs `create`; `cancel_job` reads the job (state `processing`, service.py:106). The create activity then commits its ready flip (`activities/ingestion.py:207-216`, `UPDATE … WHERE state='processing'` → `ready`) and releases the row lock. `cancel_job` then executes its ORM commit (service.py:111-112), which is `UPDATE ingestion_job SET state='cancelled' WHERE id=…` — **no `state` predicate** — so it overwrites the just-committed `ready` with `cancelled`. The version+chunks are fully committed, but `content_version.ingestion_job_id` now points at a `cancelled` job, so R15 hides the committed content from search forever.
Evidence: the create-side flip is correctly guarded (`activities/ingestion.py:207-215`), but the cancel side is not; the guard protects one direction only. Note `cancel_job` does not go through the state machine's `transition()` at all (service.py:110-111).
Test to expose: a failure-injection test that lets the create activity commit `ready` between `cancel_job`'s read and its commit (or drives both concurrently), asserting the terminal state is `ready` OR that `cancelled` only ever coexists with `content_version==0`. The existing cancel test (`tests/test_ingestion_spine_integration.py:263-306`) blocks the activity *before* the version write and never sets `pause`, so it never exercises a committed-content-vs-cancel race.

**M2 — Re-importing the same content cannot make a committed-but-cancelled version searchable.**
`src/mx_knowledge/activities/ingestion.py:263-289` (`_ensure_version` uses `on_conflict_do_nothing` and never re-points `ingestion_job_id`). Requirement: R6 + R15 + D9.
Scenario: a cancel lands between the create activity's chunk writes and its ready flip (the M1 race, or the cancel-before-flip path at `activities/ingestion.py:172`/`207`), so a `content_version` row commits with `ingestion_job_id` = the now-`cancelled` job. A later duplicate re-import (new idempotency key) re-applies `_ensure_version` → `ON CONFLICT DO NOTHING` finds the existing version and leaves its `ingestion_job_id` frozen on the cancelled job; its chunks no-op on `(content_version_id,start_offset)`; the new job flips to `ready`, but search (R15) keys off the version's job, not the new one, so the content stays invisible despite a "ready" re-import.
Evidence: `_ensure_version` has no `DO UPDATE SET ingestion_job_id` path (`activities/ingestion.py:266-279`); R15 readiness is read from the version's job (notes.md#d9, plan.md R15).
Test to expose: commit a version against a job that ends `cancelled`, then submit the same bytes under a new key, await ready, assert the chunk is FTS-searchable — currently fails.

**M3 — Per-base idempotency key is used as the globally-namespaced Temporal workflow id, so the same key in two knowledge bases collides.**
`src/mx_knowledge/ingestion/service.py:153-164` (`id=idempotency_key`). Requirement: R1 (bases never interfere) / R6 / D9.
Scenario: KB-A and KB-B each submit content under idempotency key `import-2026-12-09` (explicitly legal: notes.md#d9 line 30 says the key is "scoped per base," and `test_idempotency_key_unique_per_base_is_not_merely_indexed` at `tests/test_ingestion_job_schema_integration.py:43-65` proves the same key is reusable across bases). If KB-A's workflow is still running, KB-B's `start_workflow` raises `WorkflowAlreadyStartedError`, which service.py:160 treats as *benign* and returns — KB-B's job is left `queued` with no workflow ever started (a false "started"). If KB-A's workflow already finished `ready`, the same-id start violates `ALLOW_DUPLICATE_FAILED_ONLY`, raising `WorkflowExecutionAlreadyStartedError` → caught at service.py:162 → KB-B's job is marked `failed` and `StartFailedError` is raised. Either way KB-B's import is silently blocked by KB-A's, across the isolation boundary.
Evidence: notes.md#d9 pairs "scoped per base" with "the Temporal workflow id is that same caller idempotency key"; Temporal workflow ids are namespace-global, not base-scoped.
Test to expose: submit the same key under two KBs (one in-flight, one after ready) and assert each base independently reaches `ready`. No such test exists.

### Nits (one line each)

- **N1** `src/mx_knowledge/activities/ingestion.py:123-128` — `_guard` marks the job `failed` for *transient retryable* errors (e.g. `UnavailableError` from `store.stat`/`store.get`), so a job shows `failed` while Temporal is about to retry it and it will converge via `failed→processing`; observable-state flapping but no data corruption.
- **N2** `src/mx_knowledge/ingestion/service.py:110-115` — for a `failed` job (e.g. the N1 transient state) `cancel_job` skips the DB transition (failed ∉ {QUEUED,PROCESSING}) yet still sends the Temporal cancel, so the workflow is cancelled while the DB row stays `failed` (never `cancelled`), contradicting R8's "cancel lands → reaches cancelled."
- **N3** `src/mx_knowledge/ingestion/service.py:87-92` — a same-key re-submission of a still-`queued` row reports `StartOutcome.started=True` even when `_start` swallows `WorkflowAlreadyStartedError` (an in-flight run owns the id, service.py:160-161); the flag means "took the start path," not "launched," which could mislead the Phase 03 status mapping.
- **N4** `src/mx_knowledge/ingestion/service.py:146-164` — a process crash after the `_record_job` commit and before `start_workflow` leaves an orphan `queued` row resurrected only by a same-key retry; this is the deferred ops reconciler (notes.md#d3, "automatic reconciliation … deferred"), flagged for completeness, judged acceptable.
- **N5** `src/mx_knowledge/activities/ingestion.py:141-146,151-152` — in the register activity the loaded `job` can have `cancelled` committed under it before `job.artifact_id=…; await uow.commit()` (ORM flushes the attribute without a state guard), so a cancel that lands during register can be briefly clobbered the same way as M1; low-probability because the Temporal cancel usually interrupts `register` at `store.stat`/`get` first, and it does not touch `state`, so rated Nit.
- **N6** `src/mx_knowledge/activities/ingestion.py:174-175,207-216` — the `processing` transition in `_create` is set only in ORM memory (skip-register path) and relies on SQLAlchemy autoflush ordering to land before the conditional `WHERE state='processing'` update; behavior is correct but is invisible coupling with no assertion protecting it.

## What holds up under the failure lens

`stage_and_start` (no-state-saved death, put-before-start, ambiguous/lost-start recovery via `failed→processing`), the register activity (pending-row commit then present; crash between them converges on retry via the `(kb,checksum)` conflict), the create activity's one-transaction version+chunks with the `(content_version_id,start_offset)` idempotency key (death-after-last-save → early-return on `ready`, verified by `test_duplicate_chunk_execution_after_commit_adds_no_duplicates`), the 64 KiB history guard, LLM-free routing, and the per-base DB dedup all converge correctly and match R3/R6/R7/R9/R11 and D2/D3/D9. The three Majors are all in the concurrency/cancellation boundary that the current integration tests never drive to a *committed* competing write.
