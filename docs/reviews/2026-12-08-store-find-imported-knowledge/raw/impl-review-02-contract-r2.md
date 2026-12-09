# impl-review · phase 02 · round 2 · Contract lens

Coordinator note: fresh-context, frozen diff `b684dc2..8bdcc07` (round-1 fixes included), shell
access to run the diff. Report reproduced verbatim.

---

I've read the contract (plan, phase 02, notes, AGENTS.md), the full diff, every new source/test file, the migrations, the blob-store/repository contracts, CI, and the prior round-1 contract review (run against the pre-fix commit `b1ba49f`). The diff under review is HEAD (`8bdcc07`), which contains the round-1 Major fixes (`a34123b`, `8bdcc07`). I re-verified each round-1 Major against the current tree and it is closed; the findings below are what remains.

## Summary

All round-1 Majors (M-1..M-16) are closed in this tree; the delivered requirements R3, R6, R7, R8, R9, R11 are each enforced by code with a test that would fail without it, EXCEPT the crash-before-start same-key resurrection (F-1). No Blockers.

## Findings

### Major
**F-1 · Major — R8/D3: crash-before-start `queued` resurrection is unenforced by any test.** `service.py:138-143,191-198`. Failure scenario: `start_workflow` raises after the row commits but before a Temporal run exists, leaving a `queued` row; a later same-key retry is meant to resurrect it, but only after `STALE_START_WINDOW` (300 s) via `_claim_is_stale`, which does naive→UTC date arithmetic (`created.replace(tzinfo=UTC)` vs `datetime.now(UTC)`). If the Postgres container's timezone is ever not UTC, or the comparison sign flips, a genuine crashed `queued` row is silently never re-attempted (or a live one is re-started) and no test fails. Evidence: task 3.2 "a crash-before-start `queued` row is resurrected only by that same-key retry"; the only `queued`-retry test (`:667-705`) uses a *recent* row (returns `started=False`). Note: the plan defers *automatic* crash reconciliation to a later ops plan and task 3.2's stated verify ("two failure-injection tests") is met — but the same-key resurrection mechanism itself has zero coverage. Test that would expose it: a test that backdates `created_at` (or monkeypatches `STALE_START_WINDOW=timedelta(0)`) on a `queued` row and asserts a same-key `stage_and_start` calls `start_workflow` again (`client.calls == 2`).

### Nits
**F-2 · Nit** `register_artifact` (`artifact_registration.py:75-85`) has no `src` caller; put+register is split across `service.py:236` + `activities/ingestion.py:178`; round-1 M-12's production-path half is now tested (`:568-617`), leaving only the dead wrapper/duplication.
**F-3 · Nit** decision-log rule "activities never write a terminal state" is contradicted by `_create` writing `ready` (`activities/ingestion.py:247-253`, `state.py:42`); the true rule is "activities never write `cancelled`."
**F-4 · Nit** `activities/ingestion.py:294-299` reads `KnowledgeBase.language` through the raw `session` outside the scoped UoW (justified — `KnowledgeBase` has no `knowledge_base_id` column), but it is the one read outside the "no query path omits the scope" claim.
**F-5 · Nit** history guard measures only a green run (`:302-320`); no test measures a failing run's history size, though the scrub removes the payload risk.
**F-6 · Nit** R11's "no inference client on this path" is AST-scanned for `contract.py` only; service/activity/worker path clean by grep but structurally unguarded; R11's "retrieve by id" has no enforcing code in phase 02 (Phase 03 API).
**F-7 · Nit** the failure `error` text (`job_transitions.py:47`, truncation) is never asserted; R8 "observable" is only checked via state.
**F-8 · Nit** test helpers duplicate: `_job_count` vs `_counts`; stub clients/stores inline instead of `conftest`.
**F-9 · Nit** `chunking.py:34-37` "Whitespace-only input yields no chunks" contradicts actual behaviour (whitespace yields one chunk) asserted by `test_chunking.py:12`.
**F-10 · Nit** `workflow_id` namespaced as `{kb}:{key}` deviates from task 2.4's literal "that key as the workflow id"; correct for R1 and tested, but should be recorded as an interface change (it is, in the decision-log added this round).
**F-11 · Nit** `AssertionError` "create ran before the artifact was registered" (`activities/ingestion.py:218`) is not in `NON_RETRYABLE_ERROR_TYPES`, so an ordering violation would retry 20× before `finalize_failure`.
**F-12 · Nit** two guard branches untested: `set_job_state`'s no-legal-source `ValueError` and `_assert_write_scope`'s no-kb-binding refusal.
**F-13 · Nit** decision-log/`job_transitions.py` describe state writes as "`WHERE state = 'processing'`", but most CAS helpers allow multi-source sets; the "processing-only" wording understates the implemented predicate.
**F-14 · Nit** R8 still reads "a Temporal cancel (`WAIT_CANCELLATION_COMPLETED`)" (plan.md:106, phase 02:36) though cancellation is now service-authoritative — contract text not amended (round-1 N-1).
**F-15 · Nit** the ephemeral test server downloads at runtime; acceptable since `temporalio` is locked to 1.38.0 (`uv.lock:746`), server version pinned transitively, R14 "fails rather than silently skips" holds — recorded as a CI-hardening follow-up.
**F-16 · Nit** `docker/.env.example` documents none of the ingestion env vars yet the new worker relies on them.
**F-17 · Nit** `test_ingestion_spine_integration.py:404-410` uses inline `__import__("sqlalchemy").update(...)` instead of the available import.
