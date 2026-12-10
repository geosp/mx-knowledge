# Phase 03 independent review — contract lens (round 3, blind)

Reviewer: fresh-context read-only subagent, given only the pinned contract (plan.md, phase 03, notes.md, AGENTS.md) and the diff `fcef682..HEAD`; NOT given any prior-round findings or dispositions (independent of the coordinator's contract-only round 2). Re-typed verbatim by the coordinator.

## 1. Promise -> enforcement -> failing test

Delivered: R1, R3, R5, R6, R8, R10, R11, R12, R15, R16 + decisions D2/D3/D6/D7/D9/D10.

- R1 two-base searches/lists see only their own: `KnowledgeBaseScope.parse` repository.py:34-47; per-query filter lexical.py:107-118, knowledge_items/service.py (list_items .where, _chunk_select:224-234, list_versions join), scoped uow.get/find. Tests: test_api_integration.py (cross-base reads 404, search isolated); test_lexical_search_integration.py; test_isolation_integration.py. OK
- R1 nonexistent base -> not-found: deps.py:46-65 require_knowledge_base -> 404. test_api_integration.py (unknown base -> 404). OK
- R3 only real offsets, no fabricated page: activities/ingestion.py:381-384; projections _as_view/_as_hit. Tests assert native_unit is None: test_api_integration.py:206; test_lexical_search_integration.py:36. OK
- R5 first put registered the artifact: activity _register sets job.artifact_id; surfaced on IngestionRead. test_api_integration.py (artifact_id not None). OK
- R6 same content twice -> one artifact+one item; duplicate POST -> existing job 200: activity ON CONFLICT + unique keys; ingestions.py:68; _record_job ON CONFLICT service.py:246-266. test_api_integration.py duplicate test (total==1, _job_count==2; 200 same id). OK
- R8 running job cancelled -> cancelled; start-error -> failed; same-key retry; first activity queued/failed->processing: cancel_job CAS service.py:200-222; _start/_mark_start_failed service.py:268-312; recovery activities/ingestion.py:153-205. test_api_integration.py (cancellation; failed start 500); spine suite. OK
- R10 handlers delegate; typed OpenAPI; one error shape; bounded pagination; no SQL in handlers: routers->services; errors.register_error_handlers; Query(ge=1,le=100); zero sqlalchemy/execute/select/text/session() under api/; /ready delegates health.py:29-30, probe in readiness.py. test_api_openapi.py; services callable without FastAPI test_application_services_integration.py, test_readiness.py. OK
- R11 import + lexical search with no generative model: no inference/embedding module; TEXT path constructs nothing contract.py:70-117; search is FTS only. test_api_integration.py full-slice with zero inference config. OK
- R12 base A never sees base B chunks; filter-removal flips a test: same scoped join. test_lexical_search_integration.py; test_api_integration.py cross-base; test_isolation_integration.py. OK
- R15 ready-only, bounded, stably ordered, evidence per hit: INNER JOIN lexical.py:112-116 + state==_READY:119; order_by(desc(score), id.asc()):127; SearchHit. test_lexical_search_integration.py (ranked+evidence; bounded+stable; versions-without-ready-job no hits). OK
- R16 oversize -> 413 nothing staged; non-accepted type -> 415 before side effect; over chunk cap -> job fails no partial version: read_limited_body before stage_and_start; deps.ensure_accepted_media_type + service edge; chunking.py:67-70 wired via workers/ingestion_worker.py. test_api_integration.py (413/415, _job_count==0); R16 chunk-cap scenario enforced+tested in Phase 02 (test_ingestion_spine_integration.py:781) and only consumed here. OK

Every delivered requirement has enforcing code and a failing test (R16 chunk-cap enforced in Phase 02).

## 2. Universal-claim audit
- "handlers never database or provider code" / D7: zero matches for sqlalchemy|execute(|text(|select(|session() under api/; probe in readiness.py, health.py:29-30 only calls it. Holds.
- "no read/write for one base sees another; every read/write down to repository": every DB access carries knowledge_base_id == scope on the base table and every join; only unscoped reads are KnowledgeBaseService.get/list/exists on knowledge_base (no kb column). Holds.
- "Only chunks whose content_version produced by a ready ingestion_job": INNER JOIN + state==_READY; null-ingestion_job_id orphan dropped and asserted. Holds.
- "rejects ... before accepting ... nothing staged or queued": media gate + size gate before stage_and_start; service edge ensure_runnable/normalize before _record_job. Holds.
- "config validator cannot be bypassed": _text_only + _split_csv run on every construction from env or direct constructor; reserved types route to reserved providers, never TEXT. Holds for all construction paths - but NOT on post-construction assignment (N-4).

## 3-4. Observability and reuse/placement findings (all Nit)
- N-1 D7 guard test missing: no test fails if a future handler adds a direct DB call. nit.
- N-2 readiness predicate re-encoded in SQL (lexical.py:43,119): SQL uses _READY=JobState.READY.value rather than calling is_ready(); API flag uses is_ready (models.py:113). Both key off the one enum value, so no divergence today; cross-check test would expose future drift. nit.
- N-3 R16 chunk-cap scenario has no test in this diff: enforced+tested in Phase 02 (test_ingestion_spine_integration.py:781), reused here. nit.
- N-4 "cannot be bypassed" slightly overstated: validate_assignment not set, so the validator does not re-run on post-construction mutation (accepted_content_types is built once, so behavior is correct). nit.
- N-5 duplicate test helper _job_count in test_api_integration.py:144 and test_ingestion_spine_integration.py:1249; _counts/_NoopClient/_seed_searchable_item were centralized but _job_count was duplicated. nit.
- N-6 readiness.py placement at package root vs feature-package convention. nit.
- N-7 KB-filter predicate hand-reimplemented per service instead of the central KnowledgeBaseUnitOfWork (which lacks join/paging). Every such query is correctly filtered. nit.
- N-8 TEXT provider ignores declared charset; always decodes UTF-8; text/plain; charset=iso-8859-1 non-UTF-8 -> 415. Failing closed is correct for this UTF-8 slice. nit.
- N-9 oversize + wrong-type body returns 415 not 413 (media gate runs first). R16 order unspecified; avoids buffering the large body. nit.
- N-10 KnowledgeBaseService.list total counts the whole table (bases are the registry, not scoped data). nit.

No Blocker and no Major: D7 holds at every application point; the "ready" searchability predicate cannot diverge; the input-type validator is unbypassable on every construction path.

VERDICT: PASS
