# Phase 03 independent review — scope/composition lens (round 3, blind)

Reviewer: fresh-context read-only subagent, given only the pinned contract and the diff `fcef682..HEAD`; no prior-round findings. Re-typed verbatim by the coordinator.

## Findings

F1 (Major) - NoDecode breaks the documented JSON-array form of INGESTION_ACCEPTED_CONTENT_TYPES, crashing startup. Location: config.py:87-100 (Annotated[list[str], NoDecode] + _split_csv) vs .env.example:28 (untouched by this diff). Requirement: P03-N6 fix ("accepts a comma-separated env string ... as well as a JSON list"); R16 config validator scope. Scenario: operator copies the repo's documented .env (INGESTION_ACCEPTED_CONTENT_TYPES=["text/plain", "text/markdown"], the JSON format Phase 01's IN7 fix deliberately corrected the comment to). With NoDecode, pydantic-settings never JSON-decodes the value - verified in installed source: pydantic_settings/sources/base.py:208 (NoDecode in metadata -> skip decode) and providers/cli.py:730 ("A NoDecode value is never JSON decoded"). The before-validator then comma-splits the JSON string into ['["text/plain"', '"text/markdown"]'], and _text_only refuses them: every process loading that .env fails at settings construction (API and worker) with a confusing "got non-text types" error. Pre-diff this parsed correctly (plain list[str] JSON decode) - a startup regression on the documented path, and the code comment's "as well as a JSON list" claim is false for env values. Evidence: config.py:87-99; .env.example:26-28; only tests added (test_config.py:46-53) use CSV form; JSON-array form exercised nowhere. Test that exposes it: monkeypatch JSON-array env, assert accepted_content_types == ["text/plain","text/markdown"] - currently raises. (Alternative: update .env.example + comment to CSV-only and make the error name the format.)

Nits:
- N2 api/routers/ingestions.py:68-70 (R6/R8): same-key retry of a failed job returns 202 with the stale pre-read state:"failed" even when the re-attempt launched (P02-R4-N5); no HTTP test drives the failed-retry response body.
- N3 api/routers/ingestions.py:34,49-52 (R10): Idempotency-Key is str|None so OpenAPI documents it optional while the handler makes it required (400); expose by asserting the parameter required flag in test_api_openapi.py.
- N4 api/routers/* (R10): no endpoint documents its error responses (413/415/400/404/409/500) in the spec; the one-shape property is proven only at runtime.
- N5 R15 "job not ready -> no results" exercised only at service scope (test_lexical_search_integration.py:57-92), never through /v1/search; low residual risk (thin route).
- N6 api/deps.py:105 rejects only > limit but the exactly-at-limit accept boundary is untested (test_api_integration.py:264-274 uses 200 vs 64).
- N7 api/models.py:18 + activities/ingestion.py:219,234 + migration trigger (0002_schema.py:221): the API accepts any 2-64-char language string fed straight to ::regconfig at chunk insert; base with language="klingon" fails every ingestion with an opaque DB error; no plan promise of language validation, but the API-exposed failure mode is ungated.
- N8 api/routers/knowledge_bases.py:34-46 (R1): GET /v1/knowledge-bases is deliberately unscoped and lists all bases; acceptable (base metadata, bootstrapping needs it).
- N9 api/routers/ingestions.py:69-70: duplicate/fresh POST returns a hand-built JSONResponse bypassing response_model=JobStateRead validation, so future field-shape drift isn't caught by FastAPI.

## What holds at scope (checked, no finding)
- KB filter + readiness + KB filter combinations: /v1/search inner-joins version and job on knowledge_base_id and state == JobState.READY.value matching the searchable flag (is_ready, one predicate owner) and the versions-list outer join; cross-base reads 404-tested on every scoped route; version-under-item ownership check closes the mixed path-params hole.
- Input gates vs service edge: API 415 gate and service edge read the same accepted_content_types, cannot disagree; both run before any job row or staged byte.
- Per-request/per-run bounds: body cap streamed per request, checked before the service; search/list limit 1..100 per request and bounded in the query; idempotency dedup per-base ON CONFLICT (knowledge_base_id, idempotency_key) with workflow id namespaced <kb>:<key>; same-key-across-bases proven at service scope and end-to-end over HTTP (checks.py:121-122 uses key "i1" in two bases).
- Test scope: R6 duplicate-POST, R8 cancel mid-flight over HTTP + start-failure 500, R12 cross-base isolation at API scope, pagination bounded+multi-item paged, ranking + tiebreaker stability proven twice on a guaranteed ts_rank tie.

VERDICT: FAIL
