# Impl-review · Phase 02 · Scope-and-composition lens · round 4

Fresh-context review of Phase 02 (`delivers: [R3, R6, R7, R8, R9, R11]`) at commit `4654e5c`,
diff base `b684dc2` (tree confirmed identical to HEAD `614dd59` for `src/ tests/ migrations/
Dockerfile docker-compose.yml`). Lens: does each mechanism hold at the scope the plan promises,
and do parts that are correct alone stay correct together.

## Summary

**Reviewed:** `ingestion/{service,state,job_transitions,contract,chunking,artifact_registration}.py`,
`activities/ingestion.py`, `workflows/ingestion.py`, `workers/ingestion_worker.py`,
`persistence/{models,repository,db}.py`, migrations `0003`/`0004`, the offline + spine +
schema + repository-scoping test files, `Dockerfile`, `docker-compose.yml`, and the decision-log
lines the diff adds.

**Validation run (live, read-only, no repo writes):**
- `uv run pytest -m "not integration"` → 96 passed.
- `uv run pytest -m integration` (live Postgres; ephemeral time-skipping test server, creds sourced
  from gitignored `docker/.env`) → 38 passed, 0 skipped (no silent-skip per R14).
- `git diff` of the pinned range confirmed; `git status --porcelain` empty.
- Cross-checked against the two round-4 reports already saved (`contract-r4`, `failure-retry-r4`,
  both PASS) so prior-round Majors are not silently reopened and accepted items are restated.

**Requirement / decision scope checks:**
- **R3** — chunker produces half-open exact offsets; the writer stores `native_unit/start/end = None`
  (`activities/ingestion.py:381-384`). Offset scope is per-import, exact; native precision never
  invented. Held by `test_end_to_end_text_ingestion_is_durable_searchable_and_llm_free`.
- **R6** — dedup keys are all *per-base* (`(kb,checksum)`, `(kb,artifact_id)`, `(kb,source_id)`,
  `(kb,idempotency_key)`), and the version/chunk keys hang off a per-base parent, so every
  `ON CONFLICT` converges inside one base and never resolves to another base's row. Tested at
  single-item, concurrent-gather, cross-base-same-key, and unique-key-metadata scopes.
- **R7** — workflow carries ids/refs only; version+chunks+ready-flip+adoption commit in ONE
  transaction; the chunk key `(content_version_id,start_offset)` is per-version so a retried/duplicate
  create re-applies the same keys. Duplicate-execution property tested at sequential reset/re-run
  scope (N-8: not a truly concurrent overlap — carried).
- **R8** — cancellation CAS sources (`queued/processing/failed`), start-fail CAS source (`queued`
  only), and the commit-gated ready flip are each scoped correctly; the P02-R3-M1/M2 interleavings
  and the P02-N13 content-insert→flip rollback are now exercised at the real committed-write scope.
- **R9** — single vocabulary; `_guard` deliberately does not settle state, so a retriable failure
  stays `processing` (no failed-flicker / stale-error-on-ready); one-vocab tested incl. `failed→processing`.
- **R11** — no inference client on the path (service/workflow/activities/worker); structurally held.
- **D2/R1 write scope** — `_assert_write_scope` covers the three Core write paths; the two ORM
  attribute mutations (`job.artifact_id`, `artifact.status`) go through flush, not the guard (see C4-8).

No new Blocker or Major. The round-3 Majors (P02-R3-M1/M2/M3, P02-N13) are present-and-holding in
this revision and green in the suites I ran. Everything below is a scope/composition Nit; several
overlap the contract and failure-retry lenses, restated so nothing is lost.

## Findings

| ID | Sev | Lens | Location | one-line scenario | proposed action |
| --- | --- | --- | --- | --- | --- |
| S4-1 | Nit | Scope | `activities/ingestion.py:156-161` | The register activity's CAS adds `failed` as a source to recover a lost/failed start (R8/D3/notes-d3), but no test drives `register_artifact` on a genuinely-`failed` row: the `failed→processing` recovery is exercised only at state-machine unit scope (`test_ingestion_state.py`) and via a raw `UPDATE … state='processing'` in `test_cancel_during_failed_retry_registration_settles_cancelled`; the three real register calls run on `queued` rows. Property tested at a smaller scope than the mechanism's promise. (Overlaps C4-6.) | Run `register_artifact` on a job whose stored state is `failed` and assert it reaches `processing`; add a spine test where the first start errors then the run's register recovers. |
| S4-2 | Nit | Scope | `service.py:55,142-147` | R8/notes-d3 word "a retry with the same key re-attempts the start" for a crash-before-start `queued` row, but the code gates it on `STALE_START_WINDOW` (300 s): a young orphan is indistinguishable from an in-flight duplicate and is handed back as `queued`. Both boundaries are tested (young→handback via `test_duplicate_idempotency_key_returns_existing_job_without_restarting`; old→resurrect via the backdated test), but the property's scope is narrower than the contract text. | Amend the R8/notes-d3 wording to state the staleness gate, or note the auto-reconcile deferral there (already open as P02-N1/N-1 family). |
| S4-3 | Nit | Scope | `activities/ingestion.py:255-264` | Two submissions of identical bytes under two keys: the loser re-finds the committed version and its adoption `UPDATE` re-points `ingestion_job_id` to whichever ready job commits last, so D6's "the job that produced it" scope is really "the last ready owner." R15 single-valued readiness and searchability are preserved; no break. (Overlaps C4-2 / P02-R4-N1.) | Document the pointer as "latest ready owner", or add a `WHERE ingestion_job_id IS DISTINCT FROM :job_id` guard so a producer pointer is never overwritten. |
| S4-4 | Nit | Scope | `service.py:195-200` with `_start` (`service.py:257-267`) | A cancel whose CAS wins from `queued` fires `handle.cancel()` against an id whose run has not yet started (the winner is between the row commit and `start_workflow`); the cancel errors and is suppressed, the run then launches and self-no-ops through the row CAS. The R8 "cancel a running job" property at the *Temporal* layer is only guaranteed for a run that already started — convergence here comes from the DB CAS, not the Temporal cancel. Outcome is safe; property scope is narrower than "requests Temporal to cancel." | Accept (DB is authoritative; decision-log says so) or note that a pre-start cancel is settled by the CAS, not the cancel request. |
| S4-5 | Nit | Scope | `chunking.py:67` vs `config.py:81-83` | The only R16 bound enforced in Phase 02 is a per-import chunk *count* cap, not a byte cap; `max_request_body_bytes` is deferred to Phase 03. Within Phase 02 alone a service-driven large payload is read whole (`store.get` → decode → all chunk strings) and committed in one transaction, so the R16 "bounded so it cannot exhaust memory" property is not closed inside this phase's own scope. | Accept (Phase 02 has no untrusted HTTP ingress; the byte bound ships in Phase 03) and note the split in R16 coverage. |
| S4-6 | Nit | Scope | `activities/ingestion.py:104-106` (`config_hash`) with `config.py:82` | `config_hash` folds in `max_chunk_count` although chunk boundaries vary only with `max_chunk_chars`, so two workers sharing a queue but differing on the cap produce distinct version rows for identical chunked content — the version-identity scope is wider than what the chunker actually varies. (Overlaps round-2 N-3.) | Exclude `max_chunk_count` from `config_hash`, or document the spurious-version consequence (harmless pre-reprocess-endpoint). |
| S4-7 | Nit | Scope | `Dockerfile:9-22` | The P02-R3-M3 fix (worker import of `mx_knowledge` from the copied venv) is verified only at *build* scope via the in-image `RUN python -c import…` smoke; the CI `tests` job does not rebuild the image, so a regression to the install flags would surface at deploy, not at the CI test scope the round-3 finding was about. | Add an image build/smoke step to CI, or record build-only as the accepted verification scope. |

## Notes on prior items re-confirmed holding (not reopened)
- Round-1/2/3 Majors (P02-M1..M17, F-1, M-A, M-B, P02-R3-M1/M2/M3, P02-N13) are present and green:
  `set_job_state` CAS on every transition, commit-gated ready flip + `CreateLostRace`, namespaced
  workflow id, edge-contract refusal, content-free `ApplicationError`, `finalize_failure`, the two
  cancellation-interleave tests, the content-insert→flip rollback test, `--no-editable` + smoke.
- The two-transaction register (`CAS commit` then `job.artifact_id` commit) does not clobber a
  concurrent `cancelled`: the post-commit attribute write marks only `artifact_id` dirty, so `state`
  is never re-written (`activities/ingestion.py:170-173`); the plain-write-after-cancel composition
  is safe but not driven by a test (no seam in `_register`) — carried, low risk.
- `_base_language` reads `KnowledgeBase.language` by PK off the raw session; the base is the scope
  owner and has no `knowledge_base_id`, so it cannot read another base's row (accepted F-4).
- Overlapping create executions for one job serialize on the ready CAS (loser → `rowcount 0` →
  rollback); identical chunk-insert order means no deadlock; the safety holds at the sequential
  duplicate scope tested (N-8).

Verdict: PASS
