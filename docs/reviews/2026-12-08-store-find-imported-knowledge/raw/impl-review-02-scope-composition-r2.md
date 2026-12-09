# impl-review · phase 02 · round 2 · Scope-and-composition lens

Coordinator note: fresh-context, frozen diff `b684dc2..f6ba2ff`, shell access. Report verbatim.

---

No Blockers. Two Majors and several Nits, all in the scope lens.

## Major

### M-A — A transient (retried) activity failure strands a stale `error` on a `ready` job and flickers the observable state to `failed`
Location: `activities/ingestion.py:136-146` (`_guard` calls `_mark_failed` on *every* activity exception) with `job_transitions.py:45-47` (`set_job_state` only writes `error` when non-None and never clears it) and the `failed→processing` recovery.
Requirement/Decision: R9; decision-log (finalize_failure is the designated terminal-failure settler); notes.md d3.
Scenario: transient `store.stat`/`get` error on an early attempt. `_register` CASes `queued→processing`; stat fails; `_mark_failed` CAS `processing→failed`, `error="UnavailableError"`. Retry CASes `failed→processing` with `error=None`, so the stale error stays; the job reaches `ready` still carrying `error`, contradicting models.py's "a short failure reason … when the job reaches `failed`". During the retry window a poller also sees `failed` for a job that will succeed.
Evidence: `job_transitions.py:46-47` (only set path); no path clears error; the ready CAS passes no error. Bug is specific to *retried* failures.
Exposing test: extend `test_store_stat_failure_converges_on_retry` to assert the final job's `error is None` once ready.

### M-B — A transient object-store `put` failure is not marked `failed`, so the row strands in `queued` and a prompt same-key retry won't re-attempt
Location: `service.py:236` (`await self._store.put(data)` is outside the `try` that wraps only `start_workflow`).
Requirement/Decision: R5/R8 and D3 ("a start that returns an error after the commit marks the job `failed`, and a same-key retry re-attempts").
Scenario: winner commits `queued`, then `store.put` raises `UnavailableError` (visible → API 500). `put` is outside the `try`, so `_mark_start_failed` never runs; the committed job stays `queued`. A prompt retry within `STALE_START_WINDOW` returns `started=False` without re-attempting; the job sits `queued` with no blob/workflow until it ages past 300 s *and* a retry happens.
Exposing test: a `BlobStore` whose `put` raises once then succeeds; `stage_and_start` raises, re-call asserts the job is re-attempted (not stranded `queued`).

## Nits (one line each)
- N-1 `STALE_START_WINDOW` narrows task 2.4's unconditional same-key retry; the resurrection property is tested only at the backdated-stale scope.
- N-2 the version re-adoption `UPDATE` is only reachable to re-point between two both-`ready` jobs (no committed version ever references a non-ready job to adopt) — harmless.
- N-3 `config_hash` folds in `max_chunk_count` though the cap never changes chunk boundaries — spurious new versions on a cap-only reprocess.
- N-4 `config_hash` omits the per-base FTS `regconfig` (deferred reindex d1).
- N-5 `_claim_is_stale` coerces naive `created_at` to UTC; a non-UTC DB session timezone misjudges the age.
- N-6 the Compose worker sets no `max_concurrent_activities` (notes.md d3).
- N-7 the 64 KiB history guard measures one clean run, not a maximally-retried run (safe: ids-only inputs).
- N-8 the R7 duplicate-execution test is a sequential reset-then-re-run, not a true concurrent overlapping duplicate `create`.
- N-9 R11/Task 4.1 "no inference client on this path" is established only by absence (no inference subsystem yet), not a "runs with inference disabled" toggle.
- N-10 `_guard` calls `_mark_failed` even for non-retryable errors that `finalize_failure` already settles (double-settle; only the `error` side-effect is M-A).
