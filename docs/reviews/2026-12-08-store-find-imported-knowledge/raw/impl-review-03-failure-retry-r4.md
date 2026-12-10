# Phase 03 confirming review — failure lens (round 4)

Reviewer: fresh-context read-only subagent, given the pinned contract, the diff `fcef682..HEAD` at the fixed commit, and ONLY the prior Major-1 claim to verify (prior accepted Nits marked do-not-re-raise). Re-typed verbatim by the coordinator.

## Major-1 re-verification (R10/D3/R7) — HOLDS
- `_start` persists a content-free literal only: `await self._mark_start_failed(kb, job_id, "workflow start failed")` at service.py:298; static reason written via set_job_state(..., error=reason) at service.py:310-316; full exception raised as StartFailedError (server-side only) at service.py:299.
- The only two writers of ingestion_job.error persist static strings: _mark_start_failed -> "workflow start failed" (service.py:298) and finalize_failure -> "workflow failed" (activities/ingestion.py:284). set_job_state clears error=None on every non-failure transition (job_transitions.py:48-51). The s3.py errors that carry str(exc) (storage/s3.py:73-81) are caught generically at service.py:292 and reduced to the static literal before persisting.
- POST 500 StartFailedError handler returns a hardcoded body, not str(exc) (errors.py:68-75); catch-all never echoes (errors.py:88-92).
- GET read echoes error=job.error (models.py:62), the static literal. test_failed_start_error_text_is_scrubbed_in_the_status_read drives a store whose put raises with http://s3:8333/mx-knowledge (test_api_integration.py:517-519), asserts POST 500 start_failed (:539-540), asserts the GET body leaks none of 8333/s3:/endpoint/mx-knowledge/traceback (:557-559).
- POST/GET consistent: POST says start_failed + retry-same-key; GET says state=failed, error="workflow start failed". _mark_start_failed CAS is queued-only (service.py:313) so an ambiguous start already at processing is never downgraded. Genuinely fixed.

## Failure trace (recorded, not re-raised; matches accepted/deferred design)
- Start crash before/after commit: queued row + at most one unreferenced blob, no artifact row; resurrected by same-key retry once created_at exceeds STALE_START_WINDOW. Accepted (deferred auto-reconciliation, notes d3; stale-window + created_at-as-UTC).
- Cancel DB-authoritative: cancelled CAS commits first, Temporal cancel best-effort after; CAS evaluated against committed row, lost-race reports via find_column past the identity map; death after cancelled commit -> activity processing->ready CAS zero rows -> version+chunks rolled back (activities/ingestion.py:241-254), so a cancelled run never publishes. Cancel-while-paused end-to-end tested. Accepted (Temporal-cancel redelivery gap; stale pre-read state in retry POST body).
- /ready: stateless SELECT 1, scrubbed 503 tested. Accepted (plan requires reachability only).
- Search/list reads: read-only, bounded, KB-scoped on every join, deterministic tiebreaker, non-ready/orphan no hits. Accepted (two-statement total/rows).
- R16 bounds before side effect: content-type + streamed size gate before stage_and_start (no row/no bytes); chunk-cap enforced in Phase-02 chunking (ChunkLimitExceeded before the content transaction; source/item inserts ride the same never-committed session), non-retryable, finalize_failure settles with a static reason.
- Handlers delegate only; no DB/store/provider in routers; R10/D7 holds.

## New findings (both Nits, acceptable)
- Nit-A (service.py:129-132, R10): fresh-create POST body can lag the DB state (worker picks up the run between _record_job read and response; body reports queued while row is processing). Acceptable: 202+queued accurate at return instant; GET is the authoritative status source; same pre-read-state class as the accepted retry-path nit. Expose: seam pausing between _record_job and response.
- Nit-B (service.py:199 + ingestions.py:97-99, R8/R10): cancel_job returns the sentinel "unknown" which the handler would emit as 200 {"state":"unknown"} (outside the JobState vocabulary) if the row vanished between get_job and cancel_job reads. Acceptable now: no DELETE path this slice (hard non-goal) so the branch is unreachable; record for the future deletion plan (return None for missing row, or reject non-JobState values).

VERDICT: PASS
