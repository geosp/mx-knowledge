# Phase 03 confirming review — scope/composition lens (round 4)

Reviewer: fresh-context read-only subagent, given the pinned contract, the diff `fcef682..HEAD` at the fixed commit, and ONLY the prior F1 claim to verify (prior accepted/carried Nits marked do-not-re-raise). Re-typed verbatim by the coordinator.

## F1 re-verification (config / R16) — HOLDS
1. NoDecode skips the settings-layer JSON parse, so the raw env string reaches the before-validator: installed pydantic-settings 2.16.4 decode_complex_value returns the value untouched when the field carries NoDecode (sources/base.py:206-212); the field is still complex (providers/env.py:146) but the JSON decode at providers/env.py:156 is short-circuited, and prepare_field_value hands the raw string to Pydantic (this is what makes the CSV form survive).
2. The before-validator decodes either form: config.py:92-105 (_parse_csv_or_json, mode="before"): startswith("[") -> json.loads (JSON form); else split on "," with per-part strip (CSV form); non-str passes through.
3. .env.example:28 value INGESTION_ACCEPTED_CONTENT_TYPES=["text/plain", "text/markdown"] -> startswith("[") -> json.loads -> ["text/plain","text/markdown"] (confirmed tests/test_config.py:62-63).
4. Reserved types refused in both forms as ValidationError (refusal in the after-validator _text_only, config.py:114-128, during validation, not SettingsError; tests/test_config.py:66-69). _text_only membership check against TEXT_MEDIA_TYPES (ingestion/contract.py:47).
5. test_accepted_content_types_accepts_both_documented_env_forms exercises both success forms and both reserved refusals. F1 stays closed.
The two content-type gates agree: HTTP gate ensure_accepted_media_type (api/deps.py:112-121) and service edge normalize_ingestion/provider_for_content_type (ingestion/contract.py:70-87 at service.py:125-127) use the same media_type() normalizer and the same configured accepted list (deps passes list(state.settings.ingestion.accepted_content_types) at api/deps.py:92). Non-UTF-8 text/plain passes the HTTP gate, fails at the service edge before any insert -> 415 zero job rows (tests/test_api_integration.py:296-298).

## Scope finding
- N1 (Nit, config / R16): empty accepted_content_types ("" or "[]") parses to [] and _text_only passes (set() - TEXT_MEDIA_TYPES empty), so the config is valid and the endpoint then refuses every submission (HTTP gate 415s all; service edge provider_for_content_type with accepted_text_types=[] -> UnsupportedContentType for every text type). Nit because it fails safe (refuses rather than mis-routing bytes to TEXT, the harm _text_only prevents) and empty-vs-absent is defensible; but it is asymmetric with the sibling int bounds that carry a _positive lower bound, and no test exercises an empty list. A one-line min_length=1 (or a non-empty assert in _text_only) closes the footgun.

## Properties confirmed at promised scope (no mismatch)
- KB filter/cross-base (R1/R12): repository half (test_isolation_integration.py:106-132), service half (test_lexical_search_integration.py:131-151), API half (test_api_integration.py:338-409); every scoped service re-asserts knowledge_base_id on the UoW and every join.
- Workflow-id namespacing per-base (R1/R6): workflow_id = f"{kb}:{key}" (service.py:87-94); ON CONFLICT (knowledge_base_id, idempotency_key) + scoped find; tested test_same_key_across_bases_does_not_collide + the 1000-char boundary test.
- Readiness predicate (R15) at service + API scope: service (test_versions_without_a_ready_job_return_no_hits) and API (test_full_slice_import_browse_search_over_http asserts searchable True after settle); SQL predicate (lexical.py:119) and API searchable flag (models.py:113 via is_ready) share one owner (state.py:57-67).
- Bounded/stable order + tiebreaker (R15): order_by(desc(score), id.asc()) + limit (lexical.py:126-128), tested with a guaranteed rank tie and limit=1; API bounds limit [1,100] recorded in OpenAPI (test_api_openapi.py:88-99).
- Retry/second run (R5/R6/R8/R16): duplicate POST 200-existing + cross-key identical-bytes one item; same-key failed-row retry; stale-queued resurrection; over-cap second run no partial version.
- R16 gates before side effect: streamed body bound after 415 content-type gate, before the service; tests assert _job_count == 0.

Prior accepted/carried Nits re-checked; none factually wrong. Idempotency-Key missing-key 400 documented in OpenAPI (test_api_openapi.py:105-108). No re-raise.

VERDICT: PASS
