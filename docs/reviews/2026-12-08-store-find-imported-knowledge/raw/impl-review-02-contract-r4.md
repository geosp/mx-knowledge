# Impl-review · Phase 02 · Contract lens · round 4

Fresh-context review of Phase 02 (`delivers: [R3, R6, R7, R8, R9, R11]`) at commit
`4654e5c`, diff base `b684dc2`. Lens: does the code keep every promise, everywhere it
applies, and does it reuse what the codebase already has.

## Summary

**Reviewed:** the phase-02 surface — ingestion contract/state/job_transitions/chunking/
service, ingestion workflow + activities + worker, `artifact_registration` refactor, the
`IngestionJob` model + migrations `0003`/`0004`, the scoped repository write paths
(`execute_update`, `execute_insert_returning_value`, `find_column`, `_assert_write_scope`),
and the offline + spine integration tests.

**Validation run (live, read-only):**
- `uv run pytest -m "not integration"` → 96 passed.
- `uv run pytest tests/test_ingestion_job_schema_integration.py tests/test_ingestion_spine_integration.py -m integration` (live Postgres; ephemeral time-skipping test server) → 27 passed.
- `uv run alembic upgrade head` then `alembic check` → "No new upgrade operations detected" (model ≡ migration; the `JOB_STATES`-derived CHECK and the `content_version.ingestion_job_id` FK do not drift).
- `grep` for `inference|openai|llm|generative` in `src/` → only two docstring mentions in `contract.py`; no inference module exists (R11 holds structurally).

**Requirement → enforcement → test (a missing test would fail):**

| Req | Enforcing code | Test that fails without it |
| --- | --- | --- |
| R3 (offsets only; no fabricated precision) | `activities/ingestion.py:381-384` sets `native_unit/start/end = None`; `chunking.py` half-open exact offsets | `test_end_to_end_...:200-206` asserts chunk join == payload and all native fields NULL |
| R6 (one artifact + one item; dup POST → existing job) | `models.py:71,94,129,206` unique keys; `artifact_registration.py:56`, `activities/ingestion.py:306,326,348,386` ON CONFLICT; `service.py:237` job ON CONFLICT; workflow-id namespace `service.py:87-94` | `test_duplicate_submission_makes_one_artifact_and_one_item`, `test_same_key_across_bases_does_not_collide`, `test_duplicate_idempotency_key_returns_existing_job_without_restarting`, `test_ingestion_job_schema_integration.py` (UNIQUE per-base), `test_models.py::test_unique_keys_per_notes_d9` |
| R7 (ids/refs only; history guard; idempotent retried chunk) | `workflows/ingestion.py:64-90` passes ids only; `_guard` content-free `ApplicationError` `activities/ingestion.py:108-135`; `(content_version_id,start_offset)` key `models.py:247` | `test_workflow_history_stays_under_the_64kib_cap`, `test_history_replay_is_deterministic`, `test_activity_failure_message_carries_no_payload`, `test_duplicate_chunk_execution_after_commit_adds_no_duplicates` |
| R8 (cancellable; converges after kill; start-fail→failed; first activity recovers queued/failed→processing) | `job_transitions.set_job_state` CAS used by every state write; `service.py:150-201` cancel CAS+fresh read; `_mark_start_failed` CAS-`queued`-only; `finalize_failure`; content commit gated on the ready flip | `test_cancellation_reaches_cancelled_and_keeps_committed_rows`, `test_committed_but_cancelled_version_is_never_owned_by_the_cancelled_job`, `test_cancel_during_failed_retry_registration_settles_cancelled`, `test_cancel_losing_the_ready_race_reports_the_committed_state`, `test_cancel_between_content_inserts_and_ready_flip_rolls_the_content_back`, `test_start_failure_marks_failed_then_retry_reattempts`, `test_transient_put_failure_marks_failed_and_retry_reattempts`, `test_stale_queued_claim_is_resurrected_by_same_key_retry`, `test_store_stat_failure_converges_on_retry`, `test_finalize_settles_a_processing_job_to_failed` |
| R9 (one vocab, no "indexing" state; processing observable) | `state.py:28-50`; CAS single-writer `job_transitions.py`; per-chunk `regconfig` `activities/ingestion.py:380` | `test_ingestion_state.py` (all edges incl. `failed→processing`), `test_processing_state_is_observable`, `test_single_retriable_activity_error_leaves_job_processing`, `test_models.py::test_ingestion_job_state_constraint_tracks_the_constant` |
| R11 (works with no LLM) | no inference client anywhere on the path (`contract.py:1-9`; AST-guarded) | `test_routing_text_requires_no_model_call`; `test_end_to_end_...` runs with no inference configured and searches lexically |
| D2/R1 write scope | `_assert_write_scope` shared by all three Core write paths `repository.py:129-191` | `test_repository_scoping.py` (insert/update/returning refuse another base) |

No promise is unenforced, and every delivered requirement has a test that fails against the
pre-fix behavior (verified by the three prior review rounds' red/green records, which this
revision carries). I found **no new Blocker or Major**. The mismatches below are all Nits —
several are already recorded as open follow-ups in `reviews.md`; I restate them so nothing is lost.

## Findings

| ID | Sev | Lens | Location | One-line scenario | Proposed action |
| --- | --- | --- | --- | --- | --- |
| C4-1 | Nit | Contract | `models.py:142-149` (docstring) vs `activities/ingestion.py:257-264` | The `ContentVersion` docstring still says "nothing writes a ContentVersion yet" and defers the "no UPDATE path for a committed version" write-guard to "the Phase 02 writer"; Phase 02 now both writes versions and issues an UPDATE to a committed version's `ingestion_job_id` (re-adopt), so the comment is false and the self-imposed R4 write-guard was not added. (R4 is not in Phase 02 `delivers`.) | Update the docstring and either add the write-guard or state why the re-adopt UPDATE is exempt. |
| C4-2 | Nit | Contract | `activities/ingestion.py:255-264` | Re-importing already-ready content (or a concurrent duplicate create) flips a version's `ingestion_job_id` to whichever ready job commits last; the "job that produced it" lineage (D6) can point at a job that did not produce it. Readiness/searchability stays single-valued and ready, so no R15 break. | Accepted (N5/N-5); keep a note that the pointer is "the last ready owner," not strictly the producer. |
| C4-3 | Nit | Contract | `service.py:87-94,264` vs R6 text | R6 literally says "the Temporal workflow id is the caller idempotency key"; the id is namespaced `{kb}:{key}` to prevent a cross-base collision. Deviation is correct for R1 and tested, but the plan text is not amended. | Amend R6/D3 wording (same family as F-10, accepted). |
| C4-4 | Nit | Contract | plan.md R8 text vs `service.py:150-201,195-200` | R8 still reads "Cancellation is a Temporal cancel (`WAIT_CANCELLATION_COMPLETED`)"; cancellation is now service-authoritative (DB CAS to `cancelled`, best-effort `handle.cancel()`, DB authoritative). No code uses `WAIT_CANCELLATION_COMPLETED`. | Amend R8 wording (already open as P02-N1/F-14). |
| C4-5 | Nit | Contract/observability | `service.py:260` (`_start`) / `artifact_registration.py:32-72` | R5 and notes d2 say the activity "re-puts the same key"; `register_artifact_from_ref` only re-`stat`s (bytes were put once by the service before the workflow). Convergence still holds because the service put before start and nothing deletes this slice, but the "re-put" mechanism named in R5 is not on the tested activity path. | Amend R5/d2 wording to "re-confirms" (already open as P02-N16). |
| C4-6 | Nit | Contract/observability | `test_ingestion_spine_integration.py` (register path) | R8's "a first activity that later runs may move `failed`→`processing`" is only simulated with a raw `UPDATE ... state='processing'` (e.g. lines 566-579); the activity's own `queued/failed→processing` CAS is never driven on a genuinely `failed` row end-to-end. | Add a spine test that runs the register activity on a real `failed` row and asserts it reaches `processing`. (Partly covered by F-N4.) |
| C4-7 | Nit | Contract | `test_ingestion_contract.py:72-89` | R11 "no inference client on this path" is AST-scanned only for `contract.py`; `service.py`/`activities/ingestion.py`/`workers/` are not scanned. Holds structurally today (no inference module anywhere in `src/`), so the guarantee is met, but the test's coverage is narrower than the claim. | Widen the scan to the ingestion modules, or assert "no inference subsystem exists" (already open as P02-N3). |
| C4-8 | Nit | Contract | `repository.py:129-191` vs `activities/ingestion.py:173` / `artifact_registration.py:71` | R1's centralized write guard (`_assert_write_scope`) covers only the three Core paths; the ORM-mutation writes `job.artifact_id = ...` and `artifact.status = "present"` go through `commit()`/flush and rely on the loaded entity being PK-scoped and in-scope, not the guard. Safe (matches the Phase 01 precedent), but a second write mechanism exists outside the guard. | Accept with a note, or route these through a scoped helper for a single write path. |

## Notes on prior accepted items I re-confirmed holding (not reopened)
- Round-1/2/3 Majors (P02-M1..M17, F-1, M-A, M-B, P02-R3-M1/M2/M3, P02-N13) are present and holding in this revision: `set_job_state` CAS on every transition, commit-gated ready flip + `CreateLostRace`, namespaced workflow id, edge-contract refusal, content-free `ApplicationError`, `finalize_failure`, the two cancellation-interleave tests, the content-insert→flip rollback test, and the `--no-editable` Dockerfile with the import smoke check.
- `_base_language` reads `KnowledgeBase.language` by primary key off the raw session (not the scoped repo); `KnowledgeBase` is the scope owner and has no `knowledge_base_id`, so it cannot read another base's row (accepted F-4).
- `_assert_write_scope` fails closed on an UPDATE that sets `knowledge_base_id` to a foreign value (it inspects every bound `knowledge_base_id*` param), so a row cannot be moved across bases (strong R1 posture).

Verdict: PASS
