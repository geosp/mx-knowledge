# Phase 03 confirming review — contract lens (round 2)

Reviewer: fresh-context read-only subagent (explore). Diff base `fcef682194c90eb11d9239ecf145b24dacf1c0d7` → review commit `3149d7aec44e7adfc3578485261e3818369df7c4` (clean tree; profile `small` → contract lens only). Re-typed verbatim by the coordinator (Kilo is not a `save-report` harness).

The reviewer noted git is denied by the repo `git *` deny rule, so it verified placement against the final tree rather than a textual diff; this does not affect the contract conclusions.

## 1. Promise inventory (requirement → enforcing code → failing test)

**R1 · KB isolation**
- Header threaded to repo: `api/deps.py:46-65` (`require_knowledge_base`, 404 on missing base). Unscoped query refused: `persistence/repository.py:34-47` (`KnowledgeBaseScope.parse`) + `repository.py:86-124` (`get/find/list/find_column`) + write guard `repository.py:129-155`.
- Every join re-asserts base: `retrieval/lexical.py:107-118`; `knowledge_items/service.py:119-134, 218-231`.
- Tests: `test_api_integration.py:302-334` (missing/malformed/unknown base), `:337-408` (cross-base reads → 404, search isolated); `test_isolation_integration.py:106-132` (+ unscoped contrast guard at `:128-130`), `:204-220`; `test_lexical_search_integration.py:131-151`; `test_lexical_search.py:28-31`. Removing a scope predicate turns these red. OK

**R3 · chunk provenance, never invented** — `api/models.py:124-149`, `knowledge_items/service.py:47-60,234-247`, `retrieval/lexical.py:57-70,135-148`; offsets exact in `ingestion/chunking.py:31-71`. Tests assert `native_unit is None` for a text import: `test_api_integration.py:206`, `test_lexical_search_integration.py:52`, `test_application_services_integration.py:98`; offset reassembly `test_chunking.py:15-24`. OK

**R5 · artifact registered** — first `put` then workflow in `ingestion/service.py:278-294`; artifact registered by the activity. Re-verified end-to-end via job `artifact_id`: `test_api_integration.py:182`, `:243`. (Deeper convergence/retry cases are the phase-02 spine suite.) OK

**R6 · duplicate → no duplicate knowledge** — `INSERT … ON CONFLICT` on `(kb, idempotency_key)` `ingestion/service.py:246-266`; existing-job 200 at `api/routers/ingestions.py:68-70`; `ALLOW_DUPLICATE_FAILED_ONLY` `ingestion/service.py:287`. Tests: `test_api_integration.py:229-261` (200 same id; one item across two keys; 409 conflict). OK

**R8 · cancellable / recovers ambiguous start** — CAS cancel `ingestion/service.py:200-222`; `queued→failed` on start error `ingestion/service.py:296-312`; `queued/failed→processing` recovery `activities/ingestion.py:198-202`. Tests: `test_api_integration.py:464-506` (cancel→cancelled), `:509-554` (start error→failed+500), `test_application_services_integration.py:117-187`. OK

**R10 · REST primary, thin handlers, typed OpenAPI, consistent errors** — routers delegate (`api/routers/*.py`); single error shape `api/errors.py:25-92`; factory/DI `api/app.py`, `api/deps.py`. Tests: `test_api_openapi.py` (every path, typed schemas, bounded `limit<=100`, required header, one error shape incl. 404/405/422), `test_api_integration.py` (status codes + `_error_code`). OK

**R11 · works with no LLM** — no inference/embedding module exists; routing constructs nothing (`ingestion/contract.py:70-117`); search is FTS only. Test: full slice runs with zero inference config `test_api_integration.py:164-226`; offline `test_lexical_search.py`. OK

**R12 · isolation tested, fails if filter removed** — `test_isolation_integration.py:106-132` with the deliberate unscoped contrast that proves rows exist, so a removed filter flips the scoped asserts; plus API half `test_api_integration.py:389-406`. OK

**R15 · verifiable evidence, ready-only, bounded, stable order** — ready restriction via INNER JOIN `IngestionJob.state==ready` `retrieval/lexical.py:107-125`; deterministic order `order_by(desc(score), id.asc())` `:127`; bounded `limit`; evidence fields `SearchHit`. Tests: `test_lexical_search_integration.py:57-92` (not-ready + orphaned job → no hits; becomes searchable on ready), `:31-54` (rank+evidence), `:95-128` (tie-stable, bounded), `test_lexical_search.py:34-40` (limit/query guards). OK

**R16 · bounded/validated input** — 413 streamed `api/deps.py:96-109`; 415 edge `api/deps.py:112-121`; reserved non-text refused by config `config.py:108-122`; chunk cap `chunking.py:67-70` wired from config `workers/ingestion_worker.py:36-37` → `activities/ingestion.py:227-229`. Tests: `test_api_integration.py:264-299` (413 nothing staged; 415 incl. invalid UTF-8), `test_config.py:46-53`, `test_chunking.py:48-51`, spine `test_ingestion_spine_integration.py:781-` ("M17/R16: chunk cap fails job, no partial version"). OK

**Decisions as rules:** D7 (no SQL/provider in handlers) — `readiness.py` owns the probe, SQL is absent from `api/` (grep-confirmed); tested by service-callable-without-FastAPI (`test_application_services_integration.py:190-197`, `test_readiness.py:36-41`). D6/D9 (one readiness source) — `is_ready` `state.py:57-67` + `models.py:113`. D10 (one concrete service, no fusion stub) — `retrieval/lexical.py`; `test_lexical_search.py:43-47`. All hold. OK

## 2. Universal claims
- "no read or write for one base can see another" / "every read and write": every DB access in the diff goes through `KnowledgeBaseUnitOfWork` (reads) or `_assert_write_scope` (writes); every multi-table query in `lexical.py`/`knowledge_items/service.py` re-asserts `knowledge_base_id` on each join. The only unscoped queries are `KnowledgeBaseService.get/list` on the `knowledge_base` table itself (bases carry no `knowledge_base_id`) — documented precedent, not scoped data. OK
- "route handlers only call application services (never database or provider code)": no `execute/text()/select()` in `api/` (grep: no matches). The one borderline, `health.py:30`, instantiates and calls `ReadinessService` — a service, satisfying D7. OK
- "Only chunks … produced by an ingestion_job in state ready": INNER JOIN + `state==ready` `lexical.py:112-119`; the null-`ingestion_job_id` (orphan) case is excluded and asserted (`test_lexical_search_integration.py:71-90`). OK
- "rejects … before accepting it … nothing is staged or queued": content-type and size gates run before `stage_and_start` (`ingestions.py:54-58`); the UTF-8 normalize runs before the job insert (`service.py:125-129`); tests assert `job_count == 0`. OK
- "config validator cannot be bypassed": both a `mode="before"` CSV splitter and an after-validator run on assignment; `NoDecode` forces the env-string path through them; any reserved non-text type raises. OK

## 3. Observability
All promises are observable in the suite except one: the P03-M1 sub-claim that the readiness probe never echoes driver/DSN. See N1 below.

## 4. Reuse & placement
`is_ready` is the single Python readiness owner and is reused by the API (`models.py:113`); `_chunk_select` is shared by `list_chunks`/`get_chunk`; `deps.ensure_accepted_media_type` reuses `contract.media_type`. Two placement nits (N2, N3).

## Round-1 fix verification
- P03-M1 (Major) — HOLDS. SQL moved out of the handler into `readiness.py:26-34`; `health.py:29-33` delegates. Offline probe-fails test `test_readiness.py:36-41`; success path `test_application_services_integration.py:190-197`. Sub-claim on non-echo is unguarded (N1).
- P03-N1/N3 (Nit) — HOLDS functionally, claim imprecise (N3). `is_ready` is the sole Python owner and is used by `api/models.py:113`; the SQL side (`lexical.py:43,119`) compares to `_READY = JobState.READY.value`. Because both derive from `JobState.READY.value` (and the outer-join vs inner-join null handling both yield "not searchable"), browsable-`searchable` and searchability cannot diverge. But the disposition's claim that `is_ready` is used by `retrieval/lexical.py` is not literally true — it re-encodes the comparison rather than calling the owner.
- P03-N2 (Nit) — HOLDS. `/ready` 503 `not_ready` asserted `test_readiness.py:44-65`.
- P03-N4 (Nit) — HOLDS. `StartFailedError→500 start_failed` driven over HTTP and job asserted `failed` `test_api_integration.py:509-554`.
- P03-N6 (Nit) — HOLDS. Validator refuses reserved types via env string `test_config.py:46-53`; end-to-end 415 for `application/pdf` `test_api_integration.py:288-292`.
- P03-N5 / P03-N7 — accepted; nothing in the code is factually contrary, so not re-raised.

## Findings

Nits:
- `retrieval/lexical.py:43,119` (R15/D6, P03-N1/N3): search encodes readiness as `IngestionJob.state == _READY` rather than calling the claimed owner `is_ready()`; the disposition's "used by retrieval/lexical.py" is inaccurate. Why nit-only: both expressions key on `JobState.READY.value`, so no divergence is possible; exposing it would need a cross-check test asserting the SQL predicate and `is_ready()` agree on the same set of job states.
- `ingestion/state.py:81-89` (R15/D6): `__all__` omits `is_ready`, the function labeled "the ONE readiness predicate." `models.py` imports it directly so it works, but the designated owner is excluded from the module's export contract; no test catches misuse of an `import *`-style consumer.
- `readiness.py:31-33` + `api/routers/health.py:32` (P03-M1 sub-claim / R10): the "probe never echoes driver/DSN" guarantee has no failing test — `test_readiness.py:44-65` asserts only the code and JSON keys, so a change to `error_response(..., str(exc), ...)` (which can carry `127.0.0.1:1` from the asyncpg error) would keep the test green. Add: assert `response.json()["error"]["message"]` does not contain the DSN host/port.
- `api/deps.py:112-121` vs `ingestion/contract.py:70-87` (R16): the "is this an accepted text type" decision is enforced in two places (HTTP gate and service edge). Why nit-only: deliberate defense-in-depth (R16 "before accepting it" + the M5 edge contract), and both read the same `settings.ingestion.accepted_content_types`, so they cannot disagree over HTTP.
- `readiness.py:31` (D7): `check()` catches bare `Exception`, so a non-connectivity bug (e.g. misbuilt engine) is reported as "system of record unreachable." Acceptable for a readiness signal and the comment is correct about the DSN, but it can mask real faults; not separately tested.

No Blocker or Major findings; the three round-1 "fixed" items that carried Major/Major risk (P03-M1, P03-N1/N3, P03-N4) each hold in the final state, and the config-validator acceptance cannot be bypassed.

VERDICT: PASS
