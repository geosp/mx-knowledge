# impl-review · phase 02 · round 2 · Failure-and-retry lens

Coordinator note: fresh-context, frozen diff `b684dc2..f6ba2ff`, shell access. Report verbatim.

---

`f6ba2ff` already folds in the round-1 fix commit (`8bdcc07`). The CAS pattern, commit-gated ready flip, namespaced workflow id, edge contract, scrubbed `ApplicationError`, replay test, `finalize_failure` activity and the failure/over-cap/cancel spine tests are all present. Findings are what the *current* code still does under the failure lens.

## Failure scenarios that converge correctly (verified, no finding)
- Death after `_record_job` commit, before put/start → `queued` row; same-key retry resurrects only after `STALE_START_WINDOW`, matching notes.md#d3's deferred reconciler.
- Death after the `present` commit, before `job.artifact_id` commit → present artifact, `artifact_id` NULL, job `processing`; register retry re-converges.
- `store.stat` transient failure leaves a durable pending artifact + job backoff; retry converges to one present row.
- Zombie/duplicate `create` executions: the ready CAS locks the row; the loser gets rowcount 0 → `CreateLostRace` → full rollback. Exactly one commit; no duplicate chunks.
- Ambiguous start: `_mark_start_failed` is `queued`-only, so a `processing` job is not downgraded; register's `failed/queued→processing` recovers a `failed` row whose start launched.
- Cancel racing the ready flip: both are CAS on the same row; whichever wins, the loser is consistent.
- Finalize after a committed-but-lost-response create: finalize CAS `{queued,processing}→failed` no-ops on a `ready` row.

## Findings

### Major
**M-A — A retryable activity error flips the observable job to `failed`, so an actively-retrying job misreports `failed` during backoff (contradicts R9; d3 scopes `failed` to *start* errors).**
Location: activities/ingestion.py:132-146 (`_guard`) calling `_mark_failed` with `from_states={QUEUED, PROCESSING}` (112-119).
Scenario: register reaches `store.stat`, which throws a transient `UnavailableError`. `_register` has already committed `processing`, so `_guard`'s `_mark_failed` CAS `processing→failed` lands. Temporal retries (backoff), during which `_job_state` reads `failed`, though the job is in flight; a same-key re-submission hits the FAILED branch and redundantly re-puts+starts. notes.md#d3 mandates `failed` only for a start error; the workflow's `finalize_failure` already sets `failed` on exhaustion, so `_guard`'s unconditional marking is redundant and the sole misreport source. Test: a flaky `store.stat` (fail attempt 1) with a seam held across backoff; assert `_job_state` is `processing` (never `failed`) between attempts.

### Nits (one line each)
- N1 `_register` ignores the first `set_job_state` return and proceeds on a processing re-read even when its own CAS lost; harmless today (converges) but it continues on a state it did not win.
- N2 a failed `store.put` in `_start` propagates the raw blob-store error (not `StartFailedError`) and leaves the job `queued`, not `failed`.
- N3 a `cancelled` idempotency key is terminal and never re-attempted by a same-key re-submission; re-import after cancel requires a new key.
- N4 the "ambiguous start that actually launched → failed→processing" end-to-end recovery is exercised only at the service level.
- N5 the adoption `UPDATE ingestion_job_id=job.id` re-points a pre-existing version to the last-ready job; R15 owner can flip between two both-ready jobs; safe now, ownership is "latest ready".
- N6 if `finalize_failure` itself fails (DB down for all retries) the job is stranded `processing`; same deferred-reconciliation class, needs a sustained DB outage at finalize.
- N7 the over-cap test asserts `content_version == 0` but not item/source==0; the code rolls them back with the version (one txn).
- N8 `_claim_is_stale` treats naive `created_at` as UTC; a non-UTC Postgres timezone skews the window.
- N9 if a fresh `queued` job's `start_workflow` returns `WorkflowAlreadyStartedError` while the DB row was absent it strands `queued`; unreachable this slice (no delete path).
- N10 `AssertionError`/`CreateLostRace` are not in `NON_RETRYABLE_ERROR_TYPES`; masked because a lost race only arises under cancel.
- N11 the decision-log "activities never write a terminal state" is imprecise (ready flip writes terminal `ready`; failed is non-terminal and CAS-gated). Documentation only.
- N12 `max_request_body_bytes` is enforced only at the (Phase-03) edge; the activity materializes the whole object. Out of scope; flagged.

No Blockers found.
