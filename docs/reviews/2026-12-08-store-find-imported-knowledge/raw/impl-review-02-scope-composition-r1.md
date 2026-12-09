# impl-review · phase 02 · round 1 · Scope-and-composition lens

Coordinator note: run fresh-context, frozen diff `b684dc2..b1ba49f`, shell access to run the diff.
Report reproduced verbatim from the reviewer.

---

I have enough to judge the diff against the contract. Reporting findings through the scope lens (mechanism scope, cross-mechanism interactions, and whether each promised property is tested at its promised scope).

# Phase 02 review — scope lens

## Findings

### F1 · The "→ processing" and failure writes are unguarded ORM writes, so a concurrent cancel/completion can be clobbered — contradicting the cancel-authoritative design
**Severity: Major** — R8, D3; contradicts `activities/ingestion.py:12-20` docstring and decision-log line 2026-12-09 ("the → ready/failure writes are conditional `UPDATE … WHERE state = 'processing'` … so a concurrent cancel win[s]").

Only the `processing → ready` flip is a conditional `UPDATE` (`activities/ingestion.py:207-215`). Every other state transition is a **dirty-ORM mutation flushed as `UPDATE … WHERE id = :id` with no state guard**:
- `register_artifact`: `_apply_transition(job, PROCESSING)` at `activities/ingestion.py:146`, then `register_artifact_from_ref` commits the dirty row (`artifact_registration.py:59`, also reached via autoflush at the first `session.execute`). This writes `queued → processing` unguarded.
- `_mark_failed` (`activities/ingestion.py:95-108`) and `_mark_start_failed` (`service.py:166-175`): check the state machine on a freshly-loaded row, then ORM-write unguarded (TOCTOU against the gap between the read and the commit).

Failure scenario (inputs + state): a text import is submitted (job row `queued`); the register activity dispatches and executes `job = await uow.get(...)` reading `queued`, then `cancel_job` (`service.py:110-112`) reads `queued`, commits `cancelled`, and requests the Temporal cancel. The register activity's already-dirty `processing` then commits as `UPDATE … SET state='processing' WHERE id=…`, overwriting the committed `cancelled`. If the activity completes and create then runs off the overwritten `processing`, the guarded flip matches and the job lands `ready`; otherwise it is left stuck at `processing`. Either way the job does **not** reach `cancelled`, violating R8 ("a running job is cancelled … the job reaches `cancelled`"). The same unguarded `processing→failed` write (`_mark_start_failed`, which includes `PROCESSING` in its guard set) can downgrade a genuinely-running ambiguous start to `failed` so its ready flip later no-ops, contradicting notes.md#d3 ("an ambiguous start that actually launched still finishes correctly").

Evidence: `activities/ingestion.py:146`, `:95-108`, `:207-215`; `service.py:166-175`; module docstring `activities/ingestion.py:15-18`.
Exposing test: add `pause_register`/`register_reached` seams to `_register` (mirroring the create seams at `:179-182`), pause after `uow.get` but before the commit, call `service.cancel_job`, then `await` the workflow; assert final state `== "cancelled"`. It currently ends `processing`/`ready`.

### F2 · A same idempotency key reused with different bytes silently ingests the first submission's content while staging the second's
**Severity: Major** — R6/D9 (effectively-once keyed on content). The plan never defines same-key/different-content, so this may be acceptable-by-omission, but the mechanism produces an inconsistent durable state.

`stage_and_start` (`service.py:78-92`) / `_record_job` (`:118-144`) key the job insert only on `(knowledge_base_id, idempotency_key)` and never compare the incoming `data`'s checksum against the existing row's `checksum`. A re-submission of a still-`queued` row with **different** bytes takes the `created=False, state=queued` branch, which **falls through to `_start`** (`service.py:87-91`) and `put`s the new bytes (`:151`), then returns `started=True` — while the durable job row (and therefore the whole ingestion) uses the **original** checksum/storage_key. The Temporal start no-ops via `WorkflowAlreadyStartedError` (`:160-161`).

Failure scenario: `stage_and_start(key="K", data=X)` creates the job (`checksum=sha(X)`). Before the register activity flips it out of `queued` (or with the worker down), `stage_and_start(key="K", data=Y)`. Outcome: blob `Y` is written but unreferenced, the response says `started=True`, but the workflow ingests `X`. The caller believes content `Y` was accepted; it never is.
Evidence: `service.py:86-92`, `:121-136` (conflict on key only), `:151`.
Exposing test: with a `_NoopClient`, submit key=K/data=X then key=K/data=Y; assert the second does **not** `put(Y)` and reports `started=False` (or is rejected). Currently both are false.

### F3 · A committed-but-cancelled version is permanently adopted by a later same-content import, yielding a ready job whose content is unsearchable
**Severity: Major** (narrow window, and R15 search is Phase 03 so the end-to-end effect is not verifiable here; the wrong linkage is persisted in this phase) — R6 + R8 + R15 combined.

`_ensure_version` uses `INSERT … ON CONFLICT DO NOTHING` on `uq_content_version_item_dedup` (`activities/ingestion.py:263-289`); on conflict it **reuses the existing version and never updates its `ingestion_job_id`**. R15 readiness is keyed on the version's creating job being `ready` (`plan.md:144`). The version-insert + chunks + guarded ready flip are one transaction, so a version is normally created by a job that reaches `ready` in that same txn. But if a cancel commits `cancelled` after create loaded `processing` and create still wins the commit race (the guarded flip `WHERE state='processing'` no-ops on the cancelled state, but the version+chunks still commit), the version is committed owned by a **cancelled** job.

Failure scenario: import X under key A; cancel lands mid-create (after the chunk loop, before commit) so create commits version+chunks but the flip no-ops → A=`cancelled`, version→A(cancelled) (unsearchable). Re-import X under key B: register sets B=processing; create's `_ensure_version` conflicts on the dedup key → finds the version owned by A; chunks conflict (no-op); the flip sets B=`ready` (B's own row). Result: B is a `ready` job, but its version records `ingestion_job_id=A(cancelled)`, so when Phase 03 search filters on "creating job ready," B's content never appears — a ready import that produced nothing searchable, and R6's "one artifact and one knowledge item" now hides unsearchable content.
Evidence: `activities/ingestion.py:199-216` (flip no-op + commit), `:263-289` (`DO NOTHING`, no `ingestion_job_id` re-point), `models.py:157-180` (`uq_content_version_item_dedup` excludes `ingestion_job_id`); R15 at `plan.md:144`.
Exposing test: a seam placed **after** `_insert_chunks` but before `commit` (not the current `pause_create`, which is before the version work at `:181-182`): pause create there, `cancel_job`, resume so the version commits on a cancelled job; then re-import the same content under a new key to completion; assert the version's `ingestion_job_id` points at the ready job (or that the chunk is searchable once any ready job for it exists). Currently none.

## Nits (each: location, what, why)

- `activities/ingestion.py:146` — `register`'s `queued→processing` is an unguarded ORM write (primary instance of F1); docstring `:15-18` and decision-log claim all terminal-adjacent writes are conditional, which is false here.
- `service.py:87-91` — the `created=False` loser of a queued-window same-key race re-issues `put`+`start` (relies on `WorkflowAlreadyStartedError`), so "only the row-insert winner proceeds to put-and-start" (task 2.4) isn't literally enforced and `StartOutcome.started=True` is inaccurate for losers; R6 outcome still holds via Temporal dedup, so acceptable but worth a flag.
- `service.py:166-175` — `_mark_start_failed` includes `PROCESSING` in its guard set; a non-`AlreadyStarted` start error can downgrade a genuinely-running ambiguous start to `failed`, contradicting notes.md#d3 (same unguarded-write class as F1).
- `activities/ingestion.py:95-108` — `_mark_failed` is guarded only by an in-memory transition check on a read snapshot (TOCTOU), not a conditional `UPDATE`; can clobber a concurrent `ready`/`cancelled`.
- `activities/ingestion.py:207-215` — the ready flip is a raw `session.execute(sa_update(...))`, a second write path to `ingestion_job` that bypasses the KB-filtered `execute_insert` helper; it re-implements the KB predicate inline (`:211`), so correctness depends on hand-added scope rather than the R1 filter mechanism.
- `ingestion_worker.py:42-51` — `build_worker` does not set `max_concurrent_activities`, which notes.md#d3 states ("workers set a per-process `max_concurrent_activities`"); default (100) ships instead.
- `test_ingestion_spine_integration.py:2115-2158` — the cancel test cancels only during `pause_create`, which sits **before** the version work (`activities/ingestion.py:181-182`), so it can never exercise the committed-cancelled-version window (F3) or the register-window cancel clobber (F1); the cancel property is tested only at a scope that avoids the race.
- `test_ingestion_spine_integration.py:2023-2053` — the duplicate-submission (two keys) test runs both workflows but does not force the activities to interleave, so concurrent convergence of the `INSERT … ON CONFLICT` dedup is asserted, not reliably exercised; a real race (F3-style) is untested.
- R7 replay scope — no Temporal history-replay test exists (grep found only time-skipping + a history-size fetch at `test_ingestion_spine_integration.py:2056`); notes.md#d8/d3 promise "one committed-history replay test" for non-determinism under replay, so R7's "retried/replayed produces the same result" is tested via a manual re-run (test at `:2079`) but not under actual replay.
- R16 chunk-cap scope — the "job fails, no partial version committed" guarantee (R16, supported here) is only tested as a pure-function raise (`test_chunking.py:test_chunk_count_cap_is_enforced`); no spine test drives an over-cap import to confirm `failed` + zero committed version.
- R5 mechanism wording — `plan.md` R5 says the activity "re-puts the same key," but the ref-based `register_artifact_from_ref` only re-`stat`s (`artifact_registration.py:32-72`); convergence still holds (bytes persist from the service's pre-start put), but the literal mechanism moved.
- R14 mechanism — the delivered Temporal tests use the library's auto-downloaded ephemeral `start_time_skipping` server (decision-log 2026-12-09), not the "pinned/cached Temporal test-server" R14 names; recorded as a deviation, and it adds a CI network/cache dependency for the first download.

## Checked-and-correct (no finding)
- Cross-KB dedup: `artifact/source/item/job` are all `(knowledge_base_id, …)`-scoped and `execute_insert`/`execute_insert_returning_value` enforce the KB filter on writes (`repository.py:106-141`), so an `ON CONFLICT … DO NOTHING RETURNING` loser cannot surface another base's row (R6/D9/R1 hold).
- Per-base idempotency-key uniqueness is genuinely `UNIQUE (knowledge_base_id, idempotency_key)` (migration `0003_ingestion_job.py:229-233`, proven non-index-only by `test_ingestion_job_schema_integration.py`).
- Convergence of concurrent same-content/different-key imports is safe under READ COMMITTED (`INSERT … ON CONFLICT DO NOTHING` blocks on the conflicting uncommitted row before the follow-up scoped `find`, so `find` sees the committed winner) for the artifact/source/item/version/chunk chain.
- `register_artifact` was refactored to wrap `register_artifact_from_ref` preserving the prior put+register behavior, so Phase 01's reused helper is not broken by the new activity path.
- History-size guard is per-workflow-history and the workflow carries only UUID args with `None` activity results, so a >100 KiB payload keeps history well under 64 KiB (`test_ingestion_spine_integration.py:2056`); chunk data never enters history (R7/D3).
