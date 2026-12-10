# Phase 03 — Scope & Composition Review (fresh context)

**Branch/HEAD:** `feat/4-foundational-api-lexical-retrieval` @ `4cd05d7`. Base `fcef682`.
**Offline suite:** `uv run pytest -q -m "not integration"` → **113 passed, 68 deselected**. Live-stack integration tests NOT run (per instructions); claims that need them are marked below.

## 1. Verdict: **PASS**

Scope is faithful to the phase contract, no out-of-scope surface was built, layering is clean (routes thin, services own behavior, no SQL/provider/SDK in handlers), and Compose wiring is consistent. Two Nit-level composition observations; neither blocks.

## 2. Findings

### NIT — Duplicated count helper `_job_count` across the two integration suites
- **Locations:** `tests/test_api_integration.py:135` and `tests/test_ingestion_spine_integration.py:1236` — **byte-identical** bodies (`SELECT count(*) FROM ingestion_job WHERE knowledge_base_id = kb`).
- **Rule violated:** composition/reuse. `tests/conftest.py` is the designated shared-support module, and *this very phase* refactored the spine suite's private `_activity_defs`, `_default_activities`, `_counts`, and `_NoopClient` out of the test file and into `conftest`/`workers.ingestion_worker.activity_defs` specifically to kill cross-suite drift (P03-R5-N8). It left `_job_count` copied verbatim in both files. Note this is a *genuine* duplicate, not justified separation: conftest `_counts` counts Artifact/ContentChunk/ContentVersion/KnowledgeItem but **not** `IngestionJob`, so `_job_count` was never a candidate to fold into `_counts` — it simply never got hoisted alongside its siblings.
- **Drift scenario:** if job-count semantics change in one suite (e.g. spine asserts `cancelled` jobs are excluded, or scoping tightens), the other suite keeps asserting against the old helper, so a regression in job-row accounting is caught in one suite and missed in the other.
- **Mechanism that would catch it:** a single `conftest._job_count` consumed by both suites (as `_counts` already is); `test_worker_registry.py` shows the team is comfortable pinning "suites share one source" offline — the same guard pattern applies here.
- No production impact (test-only). Fix is mechanical.

### NIT — R16 ingestion config knobs defined in code but never forwarded to any container
- **Locations:** `src/mx_knowledge/config.py:80-90` (`INGESTION_MAX_REQUEST_BODY_BYTES`, `INGESTION_ACCEPTED_CONTENT_TYPES`, `max_chunk_count`, `max_chunk_chars`) vs. `docker-compose.yml:179-191` (api env block) and `docker/.env.example`.
- **Observation:** the phase-03 API enforces the R16 body-size limit (413) and content-type whitelist (415) straight from `Settings.ingestion`, but neither the `api` nor the `worker` container forwards any `INGESTION_*` env var, and `.env.example` documents none. In the dev stack these are therefore always the built-in defaults (10 MiB, text/plain+text/markdown); an operator cannot tune them through `docker/.env`. `TEMPORAL_QUEUE_PREFIX` (config.py:77) is likewise unforwarded.
- **Not a regression:** the worker (phase 02) omits the same vars, so this is a stack-wide pre-existing pattern, not a phase-03 composition break. Worth a one-line env entry if R16 limits are meant to be operator-tunable. No scope violation.

### Justified-separation calls (no finding)
- **Readiness predicate is single-sourced.** `is_ready()` (state.py:57) is the one owner; `api/models.py:113` (`VersionRead.searchable`) consumes it, and `retrieval/lexical.py:43` uses the persisted `JobState.READY.value` string only as the SQL `WHERE` literal with an explicit "predicate owner is state.is_ready" comment. No second predicate.
- **No second state machine.** One `JobState`/`ALLOWED_TRANSITIONS`/`is_terminal` set in state.py; every CAS site (service.py, activities/ingestion.py, job_transitions.py) imports it.
- **No re-implementation of Phase 02 transitions.** `cancel_job_by_id` (service.py, added phase 03) delegates to the existing `cancel_job` CAS; the API `/{id}/cancel` handler and `get_ingestion`/`get_chunk` call only services.
- **Activity registry de-duplicated to the worker.** `activity_defs` moved into `workers/ingestion_worker.py` and re-exported through `conftest` (verified identical object identity in `test_worker_registry.py:20`).
- **API composition root vs worker composition.** `api/app.py:87-88` and `workers/ingestion_worker.py:56-57` both construct `SessionProvider.from_url(...)` / `S3BlobStore.from_settings(...)`. Not a duplicate — these are the two separate deployable processes (task 1.2 "add the API service image"), each with its own wiring root; the `from_settings` factory itself stays single-sourced.

## 3. Scope checklist

| Task | Present? | Out-of-scope additions |
|---|---|---|
| **1.1** App services (KB/ingestion/item/search), logic out of handlers, callable w/o FastAPI | Yes — `knowledge_bases/`, `knowledge_items/`, `ingestion/`, `retrieval/` services; `test_application_services_integration.py` drives them without FastAPI | None |
| **1.2** Routers `/v1/*`, `/health`, `/ready`, API image in Compose, typed models, one error shape, pagination/bounds, R16 413/415, dup-POST existing-job | Yes — all routers present; `api` service added to `docker-compose.yml`; OpenAPI + 413/415/409/dup contract tests in `test_api_integration.py`, `test_api_openapi.py` | None |
| **1.3** KB context threaded to repository | Yes — `require_knowledge_base` (deps.py) → `KnowledgeBaseId` → services parse to `KnowledgeBaseScope`; R12 isolation through API (`test_cross_base_reads_are_not_found...`) | None |
| **2.1** Lexical search restricted to ready-job versions, deterministic tiebreak on chunk id, evidence + span | Yes — `retrieval/lexical.py`; `test_lexical_search_integration.py` | None |
| **2.2** One concrete ranked service, **no fusion stub/RRF** | Yes — `test_no_fusion_seam_ships` pins `retrieval` exports to exactly `{LexicalSearchService, SearchHit, lexical}` | None |
| **3.1** Reproducible HTTP demo record | Yes — `docs/demos/2026-12-09-phase-03-api-http-e2e/` (README + demo.py, stdlib over HTTP). Recorded result "pass"; live-stack rerun not executed by this reviewer → **unverified** |
| **3.2** Failure-scenario executable checks (R6/R12/R8), non-zero on regression | Yes — `docs/demos/.../checks.py`, `main()` returns `1` on any regression. Same live-stack caveat → **unverified** |

**Non-goals respected:** no DELETE routes, no web UI, no auth/RBAC, no k8s, no embeddings/pgvector, no generative inference, no second retriever or fusion seam, no MCP reimplementation. `api/` contains no `sqlalchemy`/`boto3`/repository/`text()`/`.session()` import except in the composition root (`app.py`) and DTO models import (`models.py`); readiness SQL lives in `readiness.py` (a service), not the handler.
