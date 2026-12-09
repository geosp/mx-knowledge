# impl-review · phase 02 · round 4 · Failure-and-retry lens

## Summary

Reviewed the committed diff `b684dc2..4654e5c` (Phase 02 durable text/Markdown ingestion: R3, R6, R7, R8, R9, R11). Fresh context; only the pinned inputs were read. No repository file was modified.

**Long-running units traced** start→completion, every await and side effect (including inside helpers):
- `IngestionService.stage_and_start` → `_record_job` → `_start` (put→start_workflow) → `_mark_start_failed`.
- `IngestionService.cancel_job` (CAS + conditional Temporal cancel).
- `IngestionWorkflow.run` (register → create → finalize-on-`ActivityError`).
- `register_artifact` (`_register`) and `create_version_and_chunks` (`_create`), plus the `register_artifact_from_ref` helper.
- `finalize_failure`.

**Reused helpers read at source, not assumed:**
- CAS transition `set_job_state` — `src/mx_knowledge/ingestion/job_transitions.py:26-64` (single scoped `UPDATE … WHERE state IN (legal sources)`, returns `rowcount==1`, `error` cleared unless a failure-setter passes it).
- Scoped write paths `execute_insert` / `execute_insert_returning_value` / `execute_update` and `_assert_write_scope` — `src/mx_knowledge/persistence/repository.py:129-191` (mandatory KB filter on every write, rowcount read).
- `find_column` (committed-truth scalar read that bypasses the identity map) — `repository.py:104-124`.
- `SessionProvider.session` — `src/mx_knowledge/persistence/db.py:41-44` (`expire_on_commit=False`; uncommitted transaction is rolled back on context exit — relied on for the create rollback).
- State machine `ALLOWED_TRANSITIONS` — `src/mx_knowledge/ingestion/state.py:44-50`.
- `BEFORE INSERT` search-vector trigger keyed on the row's `regconfig` — `migrations/versions/0002_schema.py:213-221` (why a committed chunk is searchable with no separate index step, R9).

**Validation run** (none of these are container builds; Postgres reachable, Temporal ephemeral time-skipping server downloaded per test):
- `uv run ruff check .` → pass; `uv run mypy` → no issues in 24 source files.
- `uv run pytest -m integration` → **38 passed** (incl. `test_cancel_losing_the_ready_race_reports_the_committed_state`, `test_cancel_between_content_inserts_and_ready_flip_rolls_the_content_back`, `test_cancel_during_failed_retry_registration_settles_cancelled`, `test_duplicate_chunk_execution_after_commit_adds_no_duplicates`, `test_store_stat_failure_converges_on_retry`, `test_start_failure_marks_failed_then_retry_reattempts`, `test_transient_put_failure_marks_failed_and_retry_reattempts`, `test_stale_queued_claim_is_resurrected_by_same_key_retry`, `test_history_replay_is_deterministic`, `test_workflow_history_stays_under_the_64kib_cap`).
- `uv run pytest` (offline) → **96 passed**.

**Requirement / decision checks under the failure lens** (all satisfied):
- **R3** — writer stores `native_unit/start/end = None` (`activities/ingestion.py:381-384`); offsets are exact slices (`chunking.py:71`). No fabricated span.
- **R6** — `artifact (kb,checksum)`, `source (kb,artifact_id)`, `item (kb,source_id)` dedup via `INSERT … ON CONFLICT`; a second submission under a *different* key still converges to one artifact/source/item. `service._assert_same_content` (service.py:204-208) refuses same-key/different-bytes.
- **R7** — workflow args are ids/refs only; the version+chunks+ready-flip+adoption commit is ONE transaction (`activities/ingestion.py:221-265`); duplicate activity execution re-applies the same `(content_version_id,start_offset)` keys and converges (`_insert_chunks` ON CONFLICT; `_create` early-returns on a committed `ready`).
- **R8** — cancel is a CAS from every nonterminal source evaluated against the committed row (service.py:179-185); a committed-not-ready row stays queryable; a lost-start `queued`/`failed` row is recovered by the first activity (`_register` CAS `queued/failed→processing`, activities.py:156-161); a put/start error marks only a still-`queued` job `failed` (`_mark_start_failed` source = `{QUEUED}`, service.py:284-290) so an ambiguous start that launched is never downgraded.
- **R9** — one vocabulary; no separate indexing state; `failed` is written only by `_mark_start_failed` (start errors) and `finalize_failure`, never by a retryable activity failure (`_guard` deliberately leaves state `processing`, activities.py:108-135).
- **R11** — worker, service, workflow and activities construct no inference client.

**Crash/cancel/overlap scenarios that converge correctly (verified, no finding):** death before any save (no row, no blob); death after the last save but before ack (job `ready`/`processing` read drives an idempotent re-run); a "partly applied" write (every write is single-statement or inside the one content transaction, so a raise/crash rolls it back whole — `db.py:41-44`); a prior run's row under the same key (`ON CONFLICT` re-find); cancellation while paused at `pause_create`/`pause_before_flip` (CAS loses → `CreateLostRace` → whole content rolled back, exercised by `test_cancel_between_content_inserts_and_ready_flip_rolls_the_content_back`); two overlapping `create` executions for one job (ready CAS locks the row, loser gets `rowcount==0` → rollback; INSERT-order is deterministic across executions so no deadlock); cancel racing the ready flip (both CAS the same row; loser consistent via `find_column`).

## Findings

| ID | Sev | Lens | Location | one-line scenario | proposed action |
| --- | --- | --- | --- | --- | --- |
| P02-R4-N1 | Nit | Failure-and-retry | `src/mx_knowledge/activities/ingestion.py:255-264` | Two submissions of identical bytes under two different idempotency keys: job2's `_ensure_version` `ON CONFLICT` re-finds job1's committed version, then the adoption `UPDATE … ingestion_job_id=job2` mutates a *committed* version's owner column — R15 stays correct (both jobs are `ready` in the same transaction), but it is an UPDATE to a committed version, which the model docstring itself defers a write-side guard for (`models.py:143-149`). | Accept (ownership = "latest ready job", documented at activities.py:255-256) or add a no-op guard `WHERE ingestion_job_id IS DISTINCT FROM :job_id`; add a two-key duplicate-content test asserting the version stays searchable and a single row. |
| P02-R4-N2 | Nit | Failure-and-retry | `src/mx_knowledge/activities/ingestion.py:241-254` | On the fresh-insert path the adoption `UPDATE` re-writes `ingestion_job_id` to the value `_ensure_version` just inserted (line 346), so it is a redundant self-update; only the conflict/reused path needs it. | Harmless; either drop it on the fresh path or keep for clarity — flagged for completeness. |
| P02-R4-N3 | Nit | Failure-and-retry | `src/mx_knowledge/activities/ingestion.py:227`, `finalize_failure` `error="workflow failed"` (`:284`) | An over-cap import (`ChunkLimitExceeded`) fails non-retryably and the job's persisted `error` is the generic `"workflow failed"`, so R16's "fails with an explicit error" is only observable as a generic reason (the per-activity type is scrubbed by design for R7). | If R16's "explicit error" is meant to be observable, have `finalize_failure` accept and store a content-free cause token; otherwise note it as observability-only. |
| P02-R4-N4 | Nit | Failure-and-retry | `src/mx_knowledge/ingestion/service.py:142-148`, `STALE_START_WINDOW` (`:55`) | A crash after `_record_job` commits but before `start_workflow` leaves a `queued` row; a same-key retry within the 300 s window is treated as a genuine duplicate and returns `started=False` leaving `queued` with nothing running — resurrection happens only after the window. Matches notes.md#d3's deferred ops reconciler (no automatic reconcile this slice); carried from prior rounds. | Accepted (deferred to the ops plan); flagged for completeness. |
| P02-R4-N5 | Nit | Failure-and-retry | `src/mx_knowledge/ingestion/service.py:146-148` | A stale-`queued` resurrection returns `StartOutcome.state` from the pre-read entity, which can read `queued` even though the in-flight register has already committed `processing`; the flag is "took the start path," not the settled state. | Re-read state after `_start`, or document `state` as "state at decision time"; Phase 03 must not treat it as the settled value. |
| P02-R4-N6 | Nit | Failure-and-retry | `src/mx_knowledge/activities/ingestion.py:156-162` | `_register` ignores the first `set_job_state` return and proceeds on a `processing` re-read even when its own CAS lost; harmless today (a concurrent terminal state is re-detected at line 164), but it continues past a CAS it did not win. | Check the boolean (or assert the re-read is `processing`) to make the intent explicit; carried from prior rounds. |
| P02-R4-N7 | Nit | Failure-and-retry | `src/mx_knowledge/ingestion/service.py:210-217` | `_claim_is_stale` treats a naive `created_at` (`now()`) as UTC; if the DB server tz is not UTC the staleness window is skewed, mis-classifying a fresh vs stale `queued` claim. | Store/compare timezone-aware timestamps, or pin the comparison to the DB's clock; carried from prior rounds. |
| P02-R4-N8 | Nit | Failure-and-retry | `src/mx_knowledge/workflows/ingestion.py:84-90` | If `finalize_failure` itself exhausts its 5 retries (sustained DB outage at finalize) the job is stranded `processing` and the workflow re-raises a second error; same deferred-reconciliation class as N4, needs a prolonged outage precisely at finalize. | Deferred (ops plan); flagged for completeness. |
| P02-R4-N9 | Nit | Failure-and-retry | `src/mx_knowledge/activities/ingestion.py:74-81`, `41-45` | `AssertionError` and `CreateLostRace` are retryable (not in `NON_RETRYABLE_ERROR_TYPES`); masked because both only arise when the job left `processing` (cancel/duplicate), where the retry early-returns — but a non-cancel cause would loop to exhaustion first. Rated Nit because no such cause exists today. | Add `CreateLostRace` to the non-retryable set, or leave; flagged for completeness. |
| P02-R4-N10 | Nit | Contract | `tests/test_ingestion_spine_integration.py:794-817` | `test_over_cap_import_fails_without_partial_version` asserts `content_version==0` but not that `source`/`item` are also 0; they roll back with the version (one transaction), so the assertion is incomplete, not wrong. | Assert the full `_counts` dict is zero for the over-cap case. |

**Prior-round Majors confirmed closed by this diff:** R1 cross-base workflow-id collision (now namespaced `workflow_id(kb,key)`, service.py:87-94, with `test_same_key_across_bases_does_not_collide`); cancel overwriting a `ready` job (now a CAS evaluated against the committed row + `find_column` committed-truth read, service.py:179-201, with `test_cancel_losing_the_ready_race_reports_the_committed_state`); retryable activity error flipping the job to `failed` (`_guard` no longer writes state, activities.py:108-135, with `test_single_retriable_activity_error_leaves_job_processing`); Dockerfile editable-install that broke the worker import (now `uv sync --no-editable` + an import smoke check). None of these are open.

No Blocker or Major remains open under the failure-and-retry lens.

Verdict: PASS
