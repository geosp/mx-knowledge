# Impl review · Phase 03 — contract lens (round 1)

**Verdict: PASS**
**Review commit:** `ac57ae01ce6644340ddcf04e9c31a34d968c308c` (base `fcef682194c90eb11d9239ecf145b24dacf1c0d7`)
**Lens:** contract fidelity + reuse/placement. Reviewer is read-only; `git status --porcelain` is empty (tree matches the frozen range).

Delivered: R1, R3, R5, R6, R8, R10, R11, R12, R15, R16 + D7, D9, D10, D2/D3 (consumed). The implementation keeps every substantive promise and the tests observe the important ones against real Postgres, a real Temporal time-skipping environment and a real worker/activities (not mocks) — `test_api_integration.py:61-101`. Findings below: 1 Major, 6 Nit, no Blockers.

---

## 1. Promise → enforcement → failing test

| Promise | Enforcing code | Test that fails without it |
| --- | --- | --- |
| R1 mandatory KB scope on reads | `KnowledgeBaseScope.parse` raises unscoped `repository.py:34-47`; `uow.get/find` filter `knowledge_base_id` `repository.py:86-102`; every service passes a scope | `test_application_services_integration.py:73,81-86,98-108,110-111` (`get_item`/`list_versions`/`get_chunk` cross-base → None; `MissingKnowledgeBaseScope`) |
| R1 mandatory KB scope on writes | `KnowledgeBaseUnitOfWork._assert_write_scope` `repository.py:129-155` (used by every Core write) | `test_ingestion_job_schema_integration.py:59-66` + spine dedup tests |
| R1 nonexistent base → not-found, never empty success | `deps.require_knowledge_base` `deps.py:62-64` | `test_api_integration.py:315-320` (404 on `/knowledge-items`, `/search`); `test_lexical_search_integration.py:147-151` (never-created base searches empty) |
| R12 isolation (regression) | same scope filter on search joins `lexical.py:104-115` | `test_api_integration.py:337-406`; `test_lexical_search_integration.py:131-145` |
| R3 source span, precision never invented | `ChunkView`/`SearchHit` carry native_* which are null unless supplied `knowledge_items/service.py:47-59`, `lexical.py:54-67` | `test_api_integration.py:206`; `test_lexical_search_integration.py:52`; demo `demo.py:144-146` |
| R5 first put registers artifact (re-verified via API) | activity sets `artifact_id`; surfaced on job read `api/models.py:58` | `test_api_integration.py:182,243` (`job["artifact_id"] is not None`); demo |
| R6 duplicate POST → existing job, not a second | service `ON CONFLICT` winner/loser `ingestion/service.py:129-148`; router status 200 vs 202 `ingestions.py:68` | `test_api_integration.py:229-261` (200+same id; diff-key same-bytes → 1 item, 2 jobs; diff-bytes → 409) |
| R8 cancellation observable | `cancel_job` CAS from committed row `ingestion/service.py:171-222`; API cancel `ingestions.py:85-96` | `test_api_integration.py:464-505` (mid-flight processing→cancelled); `test_application_services_integration.py:116-185` |
| R9 state observable / partial readiness | GET `/ingestions/{id}` + `searchable` flag | `test_api_integration.py:177,194-196,492-494` |
| R10 thin handlers, typed models, one error shape, bounded pagination | `api/models.py`, `errors.py`, routers; `Query(ge=1,le=100)` | `test_api_openapi.py` (typed schemas, limit max=100, KB header required, one error shape); `test_api_integration.py:411-451` (422 on limit 200, paging) |
| R10 typed request/response, consistent errors | `errors.register_error_handlers` `errors.py:60-92` | `test_api_openapi.py:120-145` (422/404/405 all one shape) |
| R11 core works with no generative LLM | no inference dependency or code path at all; TEXT provider constructs nothing `contract.py:70-87` | `test_api_integration.py:164-226` (import+search succeed with no inference config) — see Nit-5 (no explicit negative assertion) |
| R15 only ready-owned versions searchable | join `content_version.ingestion_job_id → ingestion_job.state == "ready"` `lexical.py:109-116` | `test_lexical_search_integration.py:57-90` (processing/orphan excluded; flips searchable when job→ready) |
| R15 bounded + stably ordered, tiebreak on chunk id | `order_by(desc("score"), ContentChunk.id.asc()).limit(limit)` `lexical.py:124-125` | `test_lexical_search_integration.py:95-127` (rank-tie twin rows stable, id-ASC, limit bound) |
| R15 evidence fields per hit | `SearchHit`/`SearchResult.from_hit` `lexical.py:132-145`, `models.py:172-185` | `test_lexical_search_integration.py:44-51`; `test_api_integration.py:214-219` |
| R16 413 oversize before staging | `read_limited_body` streams & raises `deps.py:96-109` | `test_api_integration.py:264-274` (413, `job_count == 0`) |
| R16 415 unsupported type before side effect | `ensure_accepted_media_type` `deps.py:112-121` + edge `ensure_runnable` | `test_api_integration.py:277-299` (json, pdf, non-UTF8 → 415, 0 jobs) |
| R16 chunk cap during chunking | **not in this diff** — `activities/ingestion.py:89-90,227-228`, `chunking.py`, non-retryable `workflows/ingestion.py:38-40` (Phase 02) | covered by Phase 02 spine tests; Phase 03 only consumes `max_chunk_count` |

---

## 2. Universal-claim pass

- **"route handlers … never database or provider code" / D7 "no SQL or provider calls inside handlers"** — every scoped route delegates to a service. The one place the rule is missed is `/ready`, which runs SQL directly inside the handler. → **Major M1**.
- **R1 "every read and write … KB context down to the repository"** — every diff read/write is scoped: `list_items/get_item/list_versions/get_version/list_chunks/get_chunk` (`knowledge_items/service.py`), `LexicalSearchService` (`lexical.py`), `get_job`/`cancel` (`ingestion/service.py`), and the write guard `repository.py:129-155`. The only unscoped queries are on the `knowledge_base` registry table itself (`knowledge_bases/service.py`), which the design treats as the bases, not objects in a base — no leak. ✓
- **R15 join scoping** — the version join, the job join AND the chunk WHERE all carry `knowledge_base_id == kb` (`lexical.py:104-115`); no path reaches another base. ✓
- **R6/R9 "only chunks whose version was produced by a ready job"** — the ready predicate lives only in the search join (`lexical.py:116`) and the `searchable` view flag (`models.py:112`); the write path that flips to `ready` is the Phase 02 activity. ✓

## 3. Observability of the test setup

- Isolation (R1/R12), dedup (R6), cancellation (R8), artifact registration (R5), searchability (R15) all run against **real Postgres + real Temporal time-skipping env + real worker/activities** over httpx ASGI transport — genuinely observable, not faked.
- The `_NoopClient` is used only where Temporal is irrelevant (service-level status/cancel) and its `start_workflow`/`cancel` counts are asserted — acceptable.
- Gaps: the `/ready` failure branch (503) and the `StartFailedError → 500` API mapping are never triggered in any test — see **N2**, **N4**.

## 4. Reuse & placement

Good reuse, not findings: `InMemoryBlobStore` reused (`storage.memory`); `workflow_id` reused from `ingestion.service`; `_counts`/`_NoopClient` **moved** from `test_ingestion_spine_integration.py` into `conftest.py` and imported by the new tests (removes an existing duplication); `_provider/_make_kb/_seed_item` reused; `_seed_searchable_item` added in the right place (`conftest.py:140-180`); `_chunk_select` shared by `list_chunks`/`get_chunk` (`knowledge_items/service.py:211-232`). Divergences below.

---

## Findings

### M1 · Major — `/ready` executes SQL inside the route handler (D7, R10; AGENTS hard constraint)
**Location:** `src/mx_knowledge/api/routers/health.py:22-34` (handler opens `state.db.session()` and runs `session.execute(text("SELECT 1"))` at lines 31-33).
**Rule:** D7 states "no SQL or provider calls inside handlers"; the phase goal says "no route handler touching the database"; AGENTS.md hard constraint says business logic lives outside handlers.
**Failure scenario:** The readiness DB probe is the only piece of the slice that cannot be unit-tested as an application service (the D7 rationale was exactly "makes logic untestable without a running web server"). A reader of this precedent can add DB-touching logic to other handlers, and there is no readiness service to hold it, so the boundary quietly erodes. The 503 outcome is doubly unobserved (N2).
**Evidence:** `health.py:6` imports `sqlalchemy.text` into the router module; lines 31-33 are a raw DB call in the handler body. Every other router imports only services.
**Test that would expose it:** a service-level `ReadinessService.probe(db)` (callable without FastAPI, as task 1.1 requires for every service) plus a test driving it directly; or an architecture test asserting no router module imports `sqlalchemy`. *Mitigating note for the engineer: a liveness/ready probe is arguably infra glue, not "business logic," so you may accept it — but then it should still live behind a service/dependency for consistency with D7, and its failure branch should be tested.*

### N1 · Nit — `"ready"` literal duplicated instead of the `JobState` enum (R15/D6 single-valued readiness)
`retrieval/lexical.py:116` (`IngestionJob.state == "ready"`) and `api/models.py:112` (`ingestion_job_state == "ready"`) hardcode the string rather than `JobState.READY.value` from `ingestion/state.py:33`. R15/D6 name the ready-state as *the* single-valued searchability predicate, so its value belongs to one owner. Drift risk is low (`JobState` is a `StrEnum`, so the value is the persisted DB string), but two new copies of the literal can silently disagree with the enum. Why nit: `StrEnum` makes the value stable and the tests pin it (`test_lexical_search_integration.py:57-90`).

### N2 · Nit — `/ready` 503 branch is untestable as written
`health.py:33-34` maps a DB error to `ApiError(503,"not_ready")`, but no test forces the DB to fail; `test_api_integration.py:457-459` only asserts the happy `{"status":"ready"}`. Setup that would observe it: build the app with a `SessionProvider` whose `session()` raises (e.g. `SessionProvider(None)` as in `test_api_openapi.py:36`) and assert `/ready` → 503 with the one error shape. Why nit: the success path is covered and the failure mapping is 2 lines.

### N3 · Nit — readiness `searchable` recomputed rather than carried from the query
`api/models.py:112` derives `searchable = ingestion_job_state == "ready"` while `lexical.py:116` applies the same predicate in SQL. Two independent encodings of R15's readiness rule (see also N1). Failure scenario: if the readiness rule ever changes (e.g. "ready" plus a config gate), the search service and the browsable `searchable` flag diverge and a version can be reported searchable in `/versions` yet never returned by `/search`. Why nit: today both match the DB truth.

### N4 · Nit — `StartFailedError → 500` mapping has no test
`errors.py:68-75` renders a failed Temporal start as `500 start_failed`; `test_api_integration.py` never drives a start failure through HTTP, so the mapping (and its retry-the-same-key message) can regress silently. The service-level `failed`/retry behavior is covered in the spine; only the HTTP status mapping is unobserved. Why nit: behavior is exercised below the API.

### N5 · Nit — R11 has no dedicated negative assertion
R11 ("core works with no generative LLM") is satisfied structurally — there is no inference dependency or code path — and demonstrated by `test_api_integration.py:164-226`. No test asserts "constructing the TEXT provider opens no inference client." Why nit: the plan ships zero inference surface, so there is nothing to mis-wire.

### N6 · Nit — the two content-type gates and one config list
`deps.ensure_accepted_media_type` (`deps.py:114`) rejects any type outside `ingestion.accepted_content_types`, so through HTTP the service's `ReservedProviderError` path (`contract.py:120-126`, e.g. `application/pdf → OCR`) is unreachable — `test_api_integration.py:288-291` shows PDF → 415 from the deps gate. If an operator widens `accepted_content_types` to a reserved type, `provider_for_content_type` (`contract.py:80-83`) would route it to `TEXT` and store raw bytes instead of OCR. Why nit: default is text/Markdown only and the spec restricts this slice to those inputs. (Also: the content-type gate runs before the body-size gate `ingestions.py:54-58`, so an oversized *and* wrong-type body returns 415 not 413 — order is unspecified in R16 and this ordering even avoids buffering the large body, so acceptable.)

### N7 · Nit — demo HTTP helper duplicated between the two demo scripts
`docs/demos/2026-12-09-phase-03-api-http-e2e/demo.py:32-60` and `docs/demos/2026-12-09-phase-03-failure-scenarios/checks.py:23-52` contain a verbatim `call()` helper (and near-identical wait/poll loops). Why nit: both are standalone, stdlib-only demos run against the live Compose stack and are intentionally self-contained; drift risk is cosmetic (a shared `docs/demos/_http.py` would help but is not required). The demos are genuine executable checks (`checks.py` returns non-zero on regression, satisfying task 3.2).

---

## Notes (not findings)
- R16's third scenario (chunk-count cap → job fails, no partial version) is enforced and tested in Phase 02 (`activities/ingestion.py`, `chunking.py`, `workflows/ingestion.py:38-40`); Phase 03 correctly only consumes `max_chunk_count` and does not re-deliver it.
- The `POST /v1/ingestions` handler returns a hand-built `JSONResponse` (`ingestions.py:70`) to set 200-vs-202; it still declares `response_model=JobStateRead`, so OpenAPI stays typed (`test_api_openapi.py`). No contract break.
