# Reference-repository research (auditable evidence)

Date: 2026-12-08 · Method: fresh read-only subagents, one per repository, findings verified against the working trees. No reference repo was modified. This document is the evidence base for the mx-knowledge implementation plan; it captures **actual public contracts**, **reusable modality-independent patterns**, and **technical debt not to reproduce**. `pandoc-mcp` was cloned read-only to `/tmp`; the rest were studied in `~/develop`.

> Verification caveat: the ScanScribe **MCP server** lives in the separate repo `geosp/scanscribe-mcp` (the `~/develop/scanscribe` folder is the OCR *library*, per its ADR-0003). The server contract below was read from `scanscribe-mcp` `main` HEAD, **unpinned** — re-verify the exact symbols against the tag mx-knowledge pins before finalizing that adapter.

---

## 1. ScanScribe MCP — OCR (consume via MCP; never reimplement)

**Tools (6):** `start_ocr_job`, `get_ocr_job`, `cancel_ocr_job`, `get_ocr_result` (all transports); `create_upload_link`, `check_upload` (HTTP-only). Built on mcp-service-kit → **dynamic discovery by default: a client sees only `search_tools`/`call_tool`/`get_instructions`.**
**Job lifecycle:** `start_ocr_job(input_path|upload_id|document, lang?, dpi?, columns?)` → immediate `job_id`, state `queued`. States: `queued/running/succeeded/failed/cancelled/expired`. `get_ocr_job(job_id, wait_s≤60)` long-polls; running reports `step` (`checking pages`→`loading engine`→`recognizing`), `page/total`. One job at a time (serializes; a hung job stalls the queue; HTTP page-hang → process exit 70 → supervisor restart).
**Ingestion (HTTP):** `create_upload_link` → short-lived upload-only URL + `upload_id` (TTL 600s); upload out-of-band (browser/curl, no auth on the POST); `check_upload(upload_id)` → file/doc ids; `start_ocr_job(upload_id=…)` claims them and closes the link.
**Attribution:** output preserves `--- Page N ---` (1-based) per page; `columns` = N equal-width strips (no gap detection); `dpi` 72–400 default 200.
**Integrator risks:** job + upload-link state is **in-memory only (lost on restart)** — persist `job_id` immediately, be ready to re-create input and resubmit. Documents purge after `RETENTION_DAYS` (7d); job handles drop after `JOB_RETENTION_S` (24h) — **pull text promptly; do not treat job/document id as a durable handle.** `start_ocr_job` is **NOT idempotent** (new `job_id` each call) — enforce effectively-once at our layer (persist job id, re-check upload on retry, dedupe by our ingest id). Capability-style download URL `GET /documents/<uuid>/<filename>` is **unauthenticated (uuid = the secret)** — treat as secret, never log/expose to models. Errors masked to `<tool> failed (<Class>)` — retry/alert on class + `error` field, not message text.

## 2. pandoc-mcp — document conversion (consume via MCP; PDF input NOT supported)

**Tools (5):** `convert_document`, `get_document`, `list_assets`, `create_upload_link`, `check_upload`. **PDF is OUTPUT-only**; feeding a PDF raises `ValueError("Pandoc cannot read PDF documents")` — **route PDF→text through ScanScribe/OCR, then pass the text as `contents`.**
**Contract:** `convert_document(output_format, exactly one of contents|contents_base64|document|input_path, input_format?, options…) → {id,url,filename,mime_type,size,format,warnings,saved_to}` + inline text/base64 when small. Formats discovered from the pandoc binary at startup (`--list-input/output-formats`).
**Async vs sync:** **synchronous** conversion, `asyncio.wait_for(..., timeout)` default 120s → `TimeoutError`. No job queue. Same short-lived upload-link flow for HTTP file supply; capability-style `id`/`url` download = bearer-in-URL secret, 7-day retention, no revocation.
**Security:** pandoc via `create_subprocess_exec` (never shell), `--sandbox` over HTTP, TeX confinement (`openin_any=p openout_any=p shell_escape=f`), per-run temp dir, path-traversal + zip guards, input ≤20MB, ≤20 resources. `warnings` (e.g. failed mermaid → stays as code, exit 0) are **soft**, not failures.

## 3. MxWhisper — transcription provider (consume public API) + reusable algorithm source

**Superseded 2026-12-10:** transcription now goes through mx-transcription MCP, not this API (see `docs/decision-log.md`); this section remains a design reference. **Use for transcription only.** API: `POST /audio/upload` (multipart, dedup by SHA256) → `audio_file_id`; `POST /transcriptions/{id}/transcribe {model,language}` → 202 `{job_id,transcription_id}`; `GET /transcriptions/{id}?include_chunks=` returns chunks with `start_time/end_time`, `start_char_pos/end_char_pos`, `topic_summary`, `keywords`; `GET /job/{id}` polls. **No cancel endpoint** (Temporal UI only). Chunks carry char positions + native-unit timestamps — the generalization we want is a **chunk anchored to char offset ↔ native unit (timestamp/page/byte)**.
**Do NOT reproduce (verified defects):** `/search` queries a legacy `job_chunks` table the current pipeline never writes; embedding model/dim hardcoded (384) and never recorded per row; chunking activity retry is not idempotent (re-insert hits unique constraint); `/audio/upload` loads whole file into RAM with no size/type check; long-transcript chunking is a **stub** (never LLM-chunks oversized docs); heartbeats never paired with `heartbeat_timeout` (dead knob); 5× duplicated method blocks in one 2458-line service file; `ai_confidence` hardcoded `1.0`; **tests run against the real DB / live LLM** (no fakes). 
**Port (good):** artifact-vs-derived-content separation (checksummed/deduped source vs derived), ID-only workflow payloads, deterministic per-job workflow IDs with DB rollback on start failure, layered chunking fallbacks with `chunking_method` provenance, closed-vocabulary classification with an `Unknown` sink and AI-vs-user provenance, HNSW cosine KNN filtered per tenant, tenacity+granular httpx timeout envelope for OpenAI-compat calls. **Do not inherit** the transcription-centric domain model, Whisper/torch/yt-dlp/SRT coupling, or Ollama-named config that is really generic OpenAI-compat.

## 4. MCP MixSearch — web discovery/acquisition (consume via MCP) + internal RRF reuse

**Tools (3, return Markdown TEXT not structured JSON — adapter must parse or push for structured output):** `full_web_search`, `get_web_search_summaries`, `get_single_web_page_content`. **No progressive discovery** (eager tools).
**Engines:** BraveAPI/DDGS/DuckDuckGo (+ headless-Firefox Brave fallback), run via `asyncio.gather`, each wrapped in `asyncio.wait_for` (10s) and failure-swallowed → one engine never sinks the search.
**RRF (`fusion.py`, reusable):** `RRF_K=60`, per-engine accumulate `score += 1/(k+rank)` for a doc's canonical-URL group, sort by `(-score, best_rank, engine_index)`, **no engine weights** (ADR-0001: engines give rank, not comparable score — same argument holds for internal lexical-vs-semantic). Dedup by `normalize_url` (dedup key only). `normalize_url` and the web result model/extraction/SSRF layer are web-specific and do **not** port; the **RRF core + canonical-key dedup dict are pure-Python and reusable for internal hybrid retrieval** (fusing PostgreSQL FTS and pgvector hits). Weighted RRF would be a deliberate new decision superseding ADR-0001.
**Security:** URLGuard allows only public http(s), resolves hosts and blocks private/loopback/link-local/metadata (`is_global and not multicast`), re-checks every redirect + every browser request; **DNS-rebinding not prevented** (documented). No auth provider — needs an authenticating gateway. Treat it as fetching untrusted model-chosen URLs with best-effort SSRF defense; never grant it network access to internal services.

## 5. mcp-service-kit — how to consume these servers programmatically

All three MCP servers extend this FastMCP wrapper. **Dynamic discovery (`MCP_TOOL_DISCOVERY=dynamic`, default) means a programmatic client must: (1) optionally `get_instructions`; (2) `search_tools({query})` → pick a name; (3) `call_tool({name, arguments})` — it CANNOT `call_tool(<real name>)` directly.** Proxied calls return identical `structured_content`/`.data`/`ToolError`. Consequence: per-tool annotations/approval hints are invisible → enforce approval policy in our adapter/server. Client: **use `fastmcp.Client` (floor `>=4.1.3`)**, stdio via `StdioTransport`, HTTP at `http://host:port/mcp` (streamable, no trailing slash) with a standard `Authorization: Bearer` header. Logs to stderr only. **Pin the git tag** (hatch-vcs; current `v0.3.0`), never track HEAD.

## 6. PraxisMesh — durable-execution architecture (reference only, NOT a dependency)

**Port:** IDs-and-BlobRef-only workflows + content uploaded *before* workflow start + a **CI history-size guard** (fail if any history payload >64KiB); **two-level duplicate rejection** (Temporal `REJECT_DUPLICATE`/`WorkflowIDConflictPolicy.FAIL` + DB `INSERT … ON CONFLICT (id) DO NOTHING` carrying a `run_id`); **DB fencing** of stale/duplicate activity executions (`pg_advisory_xact_lock` + a "no newer attempt" SQL predicate); `idempotency_keys` claim-then-do-then-store for external side effects; policy/queue/timeout resolved **in an activity**, consumed deterministically; capability-named task queues with an env namespace prefix + per-worker `max_concurrent_activities`; shared non-retryable error-type list + typed `ApplicationError(type, non_retryable, details)`; heartbeats carrying cumulative progress folded into totals on timeout; `continue_as_new` past a history limit.
**Pluggable artifacts (the atomicity answer):** small `Protocol` (`put/get/stream/stat/delete` + `list_objects`), content-addressed keys `sha256/<hex>` (idempotent put), **DB-first row upsert in one transaction held across the S3 put** so GC can't delete bytes pre-land, **tombstone-first reads** (`BlobExpired` not "missing"), mark-then-sweep removals with a shared `operation_id`, `finish_pending()` to complete interrupted runs, bucket **reconciliation under a REPEATABLE READ snapshot**. Retention as a class ladder `ephemeral<checkpoint<transcript<artifact<audit` (strongest wins on re-put).
**Inference/testing:** provider-independence via a small Protocol + config-selected backend; model/endpoint read from env var *named by config* (never hardcoded), fail-fast on unset; Pydantic `extra="forbid", frozen=True` on every workflow/activity payload as the structured-output boundary; **time-skipping Temporal test env with per-test mock activities + a committed-history `Replayer` test**; one storage contract suite run against both memory + S3 fakes; a scripted fake OpenAI-compatible HTTP model server for integration tests.
**Avoid:** the giant 766-line activity monolith; permanent `workflow.patched` accumulation (greenfield: standardize on continue-as-new + versioned start payload); dispatcher colocated with the orchestrator worker.
**Config:** PraxisMesh uses raw `os.environ` — keep our mandated **Pydantic Settings** but port the discipline (documented `.env.example`, per-subsystem prefixes, secrets fail-fast with actionable messages, DB URL from parts, namespace prefix to isolate test queues).

---

## Cross-cutting decisions the plan must honor (from the evidence)

1. Thin MCP adapters only; use `fastmcp.Client` and route through `search_tools`→`call_tool` because the servers default to dynamic discovery; pin server tags.
2. No durable external handle is trustworthy: ScanScribe/pandoc hold job/upload state in memory and purge documents — **fetch results promptly, persist to our own S3 + Postgres immediately, make submission effectively-once in our layer.**
3. Capability-style download URLs (ScanScribe + pandoc) are unauthenticated bearer-in-URL secrets → never log/expose to models/API consumers; short-lived; SSRF-guard any fetch.
4. pandoc cannot read PDF → PDF sources route through ScanScribe OCR first.
5. MixSearch returns text not structured → adapter parses or we request a structured return; SSRF guard is best-effort (DNS-rebinding gap) → never expose it to internal networks.
6. Reuse MixSearch's RRF (k=60, rank-sum, canonical-key dedup) as a small pure-Python module for internal lexical+semantic fusion; drop URL normalization/web model.
7. Reuse MxWhisper's good ideas (artifact/derived separation, ID-only workflows, chunk provenance, closed-vocab classification with Unknown sink + AI-vs-user provenance) and explicitly avoid its verified defects (unsearchable new content, unrecorded embedding model/dim, non-idempotent chunk retry, stub long-doc chunking, RAM-loading uploads, no test fakes).
8. Adopt PraxisMesh's durable-execution spine (IDs-only workflows + history guard, two-level dup rejection, DB fencing, idempotency keys, content-addressed blobs + DB-first-in-txn-held-across-upload + tombstone reads + reconcile) and its test strategy (time-skipping + history replay + memory/S3 contract fakes + fake model server).

## Unresolved requirements / open questions for `impl-plan` + owner

- **MCP consumption client:** confirm `fastmcp.Client` (or the official `mcp` SDK) as our single maintained client and its pinned version.
- **MixSearch structured output:** do we push a small upstream structured return, or parse Markdown in the adapter? (Owner preference.)
- **S3 default:** SeaweedFS as the default self-hosted provider to validate in Docker Compose (spec §7/§17) — confirm.
- **Embeddings provider interface:** MxWhisper had none (hardcoded). mx-knowledge must design pluggable embeddings with per-row model/dim/version recording — no existing code to reuse.
- **Weighted vs unweighted RRF** for internal hybrid: start unweighted (matches MixSearch ADR-0001), revisit with evaluation data.
- **pandoc-mcp version pin** and whether document *publishing* stays out of scope (spec says publishing not required initially).
- **Multilingual eval languages** English + Spanish (spec §22.1) — fixtures needed.
- **No GPU in core/tests** (spec §23): OCR/transcription stay external; core tests use fakes only.
