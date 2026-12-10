---
title: Store and find imported knowledge
status: in-progress
created: 2026-12-08
updated: 2026-12-09
design_review: { status: passed, rounds: 4, last: 2026-12-08 }
approved: 2026-12-08
adr_review: null
---

# Store and find imported knowledge

## Summary

Establish the first working vertical slice of the knowledge engine: import directly supplied text and Markdown, store it durably, and find it again through a REST API — no external provider services and no generative LLM required.

We stand up PostgreSQL (system of record), a pluggable S3-compatible artifact store (default SeaweedFS), a modality-independent domain model, and a FastAPI REST API. Ingestion runs as durable Temporal workflows that carry only ids/refs. An application service first records the ingestion job and stages the incoming bytes with an idempotent content-addressed write, then activities register the artifact and record an immutable content version with its chunks. The full-text `tsvector` is written with each chunk row (its search config copied onto the row at insert), so there is no separate indexing step. Knowledge bases stay isolated by a mandatory knowledge-base context in the data-access layer.

Why now: repository setup and reference research are done; this is the smallest build that proves the core loop (import → persist → retrieve with provenance) and the durable-processing spine every later phase reuses.

Main risk: the durable-processing spine (Temporal + Postgres + object store) is the hardest part to get right and everything else sits on it, so duplicate prevention, cancellation, and recovery are explicit acceptance criteria. Details: notes.md.

## Why

The engine is built over several plans, but its correctness rests on a spine (durable ingestion that never corrupts stored knowledge under retries, restarts, and partial failures) plus a data model that keeps original evidence separate from derived enrichment. Building and independently testing that spine first — with only text/Markdown as input — de-risks the later plans that add embeddings, taxonomy, and external OCR/transcription/web services. A green, reviewable slice now is worth more than a wide, untested one later.

## What changes

- New Python package `mx_knowledge` with `domain/`, `config.py`, `api/`, `persistence/`, `storage/`, `ingestion/`, `retrieval/`, `workflows/`, `activities/`.
- PostgreSQL schema + Alembic migrations with full-text-search indexes (asyncpg driver, Apache-2.0, to keep the CI license gate green; pgvector and the embeddings table are deferred to the retrieval plan).
- Pluggable object-store interface backed by SeaweedFS (default) and an in-memory fake.
- FastAPI REST API: knowledge bases, ingestion jobs, knowledge items, chunks, search, health/ready.
- Docker Compose dev stack (final topology): Postgres+pgvector, Temporal, SeaweedFS, API, workers. Infra comes up in Phase 01; the worker joins in Phase 02 and the API in Phase 03 as their code exists. The Postgres image is pgvector-enabled now (though unused this slice) to avoid a later image/data swap.
- Test scaffolding: an in-memory object-store fake with the SeaweedFS storage contract suite, Temporal time-skipping + history-replay, and a workflow-history size guard.

### Non-goals

- Semantic/embedding search, hybrid fusion, dynamic taxonomy, grounded QA — later plans (interfaces reserved, not built).
- Deleting content — no `DELETE` endpoints, tombstones, sweep, or reconciliation this plan; artifact removal arrives with a later deletion plan.
- Real integrations with the four provider services and the MCP consumption harness (client seam, a fake MCP server, provider fakes) are a later plan; this plan builds none of them.
- Reprocess and retry endpoints (spec §14, optional) are later plans; this slice proves immutability and version-on-reprocess at the service layer only.
- Authentication/authorization, web UI, MCP server, Kubernetes — out of initial scope (spec §2).

## Terms

- **Knowledge base**: an isolated collection with its own data boundary; every stored object belongs to exactly one.
- **Source**: an original artifact plus its provenance (where it came from, checksum, native references).
- **Knowledge item**: a modality-independent unit of information with a stable id, linked to one source.
- **Content version**: an immutable, checksummed version of an item's normalized text, recording the processing version/config that produced it.
- **Content chunk**: a span of a content version, anchored by character offset and (when available) a native unit (page, timestamp, byte).
- **Source span**: the mapping from a chunk back to the original source (char offsets + native unit); precision is never invented.
- **Artifact**: stored bytes in the object store (original documents, extraction outputs), content-addressed.
- **Ingestion job**: the durable record of one import and its state (queued → processing → ready, or failed/cancelled); the extract/normalize/chunk work it drives runs in activities.
- **Application service**: the code layer that holds business logic between the route handlers and the database/object store (D7); it, not a route handler, stages bytes and starts workflows. The "API service" is the deployed FastAPI process that hosts these services.
- **Provider adapter**: a thin client to an existing external service; never reimplements it.
- **Effectively-once**: a repeated import does not create duplicate knowledge, enforced at our layer.
- **External provider services**: existing services mx-knowledge consumes and never reimplements — ScanScribe (OCR), pandoc-mcp (document conversion), MixSearch (web search and extraction), MxWhisper (audio transcription).
- **Delete path (deferred)**: this slice never removes artifacts, so it has no tombstones, sweep, or reconciliation; those arrive with the deletion plan (below).
- **Retrieval plan**: the later plan that adds pgvector + the embeddings table, vector and hybrid search over the fusion seam, and multilingual relevance fixtures — the first writer of embeddings, so provenance (`model`/`dimension`/`model_version`) is tested with it.
- **Integration plan**: the later plan that consumes the four external provider services and builds the MCP client seam, a fake MCP server, the provider fakes, and the `idempotency_keys`/advisory-fencing machinery for their external side effects.
- **Deletion plan**: the later plan that adds `DELETE` and tombstones, sweep, and object-store reconciliation — including cross-base ref-counting of the shared `sha256/<hex>` object keys.

## Requirements

### R1 · Knowledge bases are isolated

Every stored object belongs to exactly one knowledge base, and no read or write for one base can see another's data. Enforcement is a mandatory knowledge-base context ("the KB filter") on every read and write in the data-access layer (Phase 01); over the API it is carried by a required `X-Knowledge-Base` header and threaded down to the repository.
- **Given** two knowledge bases, **when** one searches or lists items, **then** it only ever sees its own.
- **Given** a request naming a nonexistent base, **when** it is served, **then** it fails as not-found, never leaks the other base's data.

### R2 · Knowledge items are modality-independent with stable ids

A knowledge item represents a unit of information regardless of source (text, Markdown now; audio/scan/web later) and keeps one stable id for its lifetime.
- **Given** an imported item, **when** it is retrieved after reprocessing, **then** it carries the same knowledge-item id.

### R3 · Every chunk keeps source provenance; precision is never invented

Every retrievable chunk links to its content version and a source span (char offset plus a native unit when the provider supplied one).
- **Given** an import that supplied no page/timestamp info, **when** its chunks are retrieved, **then** only the offsets that actually exist are returned; no page number is fabricated.

### R4 · Content versions are immutable and reprocessing never alters originals

A content version is checksummed and never mutated, and a new processing configuration produces a new content version that records its processing version and config while the original is preserved.
- **Given** an item with a stored version, **when** it is reprocessed with new settings, **then** the prior version is unchanged and a new version exists.

### R5 · Artifact bytes live in object storage, registered safely

An ingestion application service writes artifact bytes to the object store under their sha256 key (the storage Protocol's idempotent `put`), and a first activity then registers the `artifact` row as `pending` and marks it `present` once the object is confirmed; the store is content-addressed, so a retried or concurrent upload converges to the same bytes with no duplicate row.
- **Given** an upload interrupted after the artifact row is written but before it is marked present, **when** the activity retries, **then** it re-puts the same key and the row reaches present, with no duplicate.
- **Given** a workflow start that fails after the application service's `put`, **when** it is inspected, **then** only an unreferenced blob remains (for the later delete plan), with no orphan artifact row.

### R6 · Duplicate imports create no duplicate knowledge

Duplicate imports create no duplicate knowledge: `artifact` is unique on `(knowledge_base_id, checksum)` and `source` unique on `(knowledge_base_id, artifact_id)`, both via `INSERT … ON CONFLICT`, so repeated or overlapping runs yield one artifact and one knowledge item. The Temporal workflow id is the caller idempotency key with an `ALLOW_DUPLICATE_FAILED_ONLY` reuse policy, which dedups retries of a submission without blocking a re-import after a cancel or failure (mechanism: notes.md#d9).
- **Given** the same content submitted twice to one base, **when** both finish, **then** there is one artifact and one knowledge item.
- **Given** a duplicate `POST /v1/ingestions`, **when** it is served, **then** the response returns the existing job (200/202), not a second one.

### R7 · Ingestion is durable and deterministic

Ingestion runs as Temporal workflows whose inputs/outputs are ids and refs only (no content in workflow history, enforced by a history-size guard); all I/O is in activities, and retried DB writes are idempotent — a content-addressed artifact `put` and a chunk uniqueness key on `(content_version_id, start_offset)` (notes.md#d9).
- **Given** a workflow retried or replayed, **when** it runs twice, **then** it produces the same persisted result.
- **Given** an activity that committed a version's chunks and then crashed before acknowledgement, **when** a duplicate execution runs, **then** the version-plus-chunks write is re-applied idempotently (same keys, one transaction) with no duplicate chunks.

### R8 · Ingestion is cancellable and recovers from ambiguous failures

An ingestion job can be cancelled, and an interrupted activity can be retried without corrupting previously persisted knowledge. Cancellation is a Temporal cancel (`WAIT_CANCELLATION_COMPLETED`); rows already committed stay as-is (stored, not ready) — no compensation this slice.
- **Given** an activity killed mid-request, **when** it is retried, **then** no duplicate or half-written knowledge remains.
- **Given** a running job is cancelled and the cancel lands, **when** it settles, **then** the job reaches `cancelled` and committed-but-not-ready rows remain queryable as not ready.
- **Given** a start that returns an error after the `ingestion_job` row was committed, **when** it settles, **then** the job is marked `failed`, and a retry with the same idempotency key re-attempts the start; a first activity that later runs may move the job `queued`/`failed`→`processing`, recovering an ambiguous start whose response was lost (notes.md#d3). Automatic reconciliation of a `queued` row left by a process crash before the start is deferred to a later ops plan.

### R9 · Processing state is observable and partial readiness is explicit

One ingestion state vocabulary, owned by the ingestion job and transitioned by the creating activity (queued/failed → processing → ready, or failed/cancelled). Because the `tsvector` is written with the chunk row (its `regconfig` copied onto the row at insert — not a DB generated column, since `to_tsvector` is STABLE), a `ready` version is immediately searchable, so there is no separate indexing step and no stored-but-unindexed state (notes.md#d3).
- **Given** an item whose ingestion job is still processing, **when** its state is read, **then** it reports processing (not yet ready).

### R10 · The REST API is the primary interface

Every capability is reachable through the versioned REST API, and route handlers only call application services (never database or provider code).
- **Given** a valid import request, **when** it is served, **then** the handler delegates to an application service and the response carries a stable resource id and correct status.
- **Given** the served API, **when** its OpenAPI is generated, **then** every endpoint has typed request/response models, consistent errors, and bounded/paginated list results.

### R11 · The core works without a generative LLM

Persisting an item, retrieving it by id, and lexically searching it all succeed with no generative model configured.
- **Given** no inference endpoint configured, **when** an item is imported and then lexically searched, **then** both succeed.

### R12 · Knowledge-base isolation is tested

A regression test proves a query for one base cannot return another base's chunks.
- **Given** two bases each holding chunks, **when** base A is searched, **then** zero base-B chunks appear, and the test fails if a KB filter is removed.

### R13 · Ordinary tests need no GPU and use fakes

Ordinary tests need no GPU. Offline unit tests use the in-memory object-store fake and need no network; DB- and Temporal-backed integration tests run against managed services (Postgres, SeaweedFS) plus the Temporal SDK's self-managed ephemeral time-skipping test server (pinned transitively to the locked `temporalio` version), split from the offline tests by pytest markers.
- **Given** a machine with no GPU, **when** the offline unit suite runs, **then** it passes with no network.

### R14 · CI runs the service-backed tests

The CI test job provides Postgres and SeaweedFS services and runs the integration marker set; Temporal-backed tests use the Temporal SDK's self-managed ephemeral time-skipping test server (downloaded and driven per test, pinned to the locked `temporalio` version) rather than a CI service, so a missing dependency fails the run rather than silently skipping. Adding a new required job also updates `ci_gate.py`'s required list and its test.
- **Given** a push, **when** CI runs, **then** the DB-integration, isolation, and storage-contract tests execute (not silently skipped).

### R15 · Lexical search returns verifiable evidence

Full-text search over stored content returns bounded, stably-ordered results, each carrying its chunk text, knowledge-item and version ids, and its source span. Only chunks whose `content_version` was produced by an `ingestion_job` in state `ready` are searchable (the version records its creating job id), so a partially-ingested item never appears and readiness is single-valued per version.
- **Given** indexed content, **when** a term is searched with a result limit, **then** results are bounded, stably ordered, and each carries chunk text, ids, and its source span.
- **Given** a version whose creating ingestion job is not yet `ready`, **when** its text is searched, **then** it returns no results for that version.

### R16 · Ingestion input is bounded and validated

The ingestion endpoint rejects a request whose body exceeds the configured size limit or whose content type is not an accepted input before accepting it, and the ingestion path caps the number of chunks a single import may produce during chunking — so an unbounded or malformed request is refused rather than exhausting memory or disk (spec §20).
- **Given** a request over the configured body-size limit, **when** it is served, **then** it is rejected with a 413 (payload too large) and nothing is staged or queued.
- **Given** a request whose content type is not an accepted input (text/Markdown), **when** it is served, **then** it is rejected with a 415 (unsupported media type).
- **Given** an accepted import that would produce more chunks than the configured cap, **when** chunking runs, **then** the job fails with an explicit error and no partial version is committed.

## Decisions

### D1 · PostgreSQL is the single system of record

PostgreSQL via SQLAlchemy + Alembic holds structured knowledge and processing state; PostgreSQL full-text search does lexical retrieval; pgvector and the embeddings table are introduced in the retrieval plan alongside their first writer (no empty table ships now). Rejected: Elasticsearch/separate vector DB (spec: avoid unjustified infra). Details: notes.md#d1

### D2 · Pluggable content-addressed blob store

A small storage Protocol (`put/get/stat/delete` + `list_objects`) with `sha256/<hex>` content-addressed keys, so `put` is idempotent (same bytes → same key) and a retried upload converges. Artifact rows track `pending`/`present`; there is no lock held across the upload and no delete path this slice. The contract suite exercised here covers `put/get/stat` only; `delete` and `list_objects` stay on the Protocol for interface completeness (callers never see SDK types) but ship untested, because the deletion plan owns their semantics including cross-base ref-counting of the shared object key. SeaweedFS is the default provider; an in-memory fake shares the contract test. Rejected: binding code to one SDK's types; holding a DB transaction open across an unbounded upload (it stalls retries and cannot release its own idle-in-transaction lock). Details: notes.md#d2

### D3 · Temporal with IDs-only payloads and two-level duplicate rejection

Durable orchestration via Temporal; workflows pass only ids/refs and a pytest guard (in the existing `tests` job) fails any history payload over the size cap. An application service writes the `ingestion_job` row (`INSERT … ON CONFLICT` on `(knowledge_base_id, idempotency_key)`), stages the bytes with the storage Protocol's idempotent `put` (no artifact row), and starts the workflow with the returned `sha256/<hex>` ref and that key as the workflow id (`ALLOW_DUPLICATE_FAILED_ONLY`); only the row-insert winner proceeds to put-and-start. A start that returns an error after the commit marks the job `failed`, and a same-key retry of a still-`queued` row re-attempts the start; the first activity moves `queued`/`failed`→`processing` (recovering a lost start response); a crash before the start can leave a `queued` row, and its automatic reconciliation is a later ops plan. A failed `put`/start leaves at most an unreferenced blob, never an orphan artifact row. Rejected: a plain task queue without durable execution; putting request bytes in the workflow input (it fails the history guard). Details: notes.md#d3

### D4 · Thin adapters via fastmcp.Client behind dynamic discovery; no external handle trusted

Adapters consume existing MCP servers through `fastmcp.Client`, routing `search_tools`→`call_tool` (servers default to dynamic discovery), and pin the server tag. Because job/upload state is in-memory and purged, the adapter fetches results promptly and persists to our own storage; submission is made effectively-once in our layer. The MCP consumption harness (client seam, a fake MCP server, and the OCR/transcription/conversion/web provider fakes) is built in the integration plan; this plan records the decision and builds none of it. Rejected: reimplementing any provider.

### D5 · Deterministic provider selection, no LLM for routine orchestration

Known content types select their provider by rule; a generative model is never consulted to decide how to call a known tool. Rejected: an LLM-decides-the-tool orchestrator (adds nondeterminism and cost for a lookup that is already known).

### D6 · Separate evidence from derived content in the model

`Source` (artifact + provenance) → `ContentVersion` (immutable, checksum, processing metadata, and the `ingestion_job` id that produced it — the single source of truth for whether a version is searchable) → `ContentChunk` (char offset + native-unit span). AI-derived summaries/keywords/embeddings attach to versions as separate, distinguishable data (later plans). Rejected: a transcription-shaped single table (MxWhisper's model, per research).

### D7 · Thin API over an application-service layer

FastAPI routes validate input and call application services that hold business logic; no SQL or provider calls inside handlers. Rejected: thick route handlers (spec §14; and it makes logic untestable without a running web server).

### D8 · Testing spine mirrors the reference services

Offline unit tests use the in-memory object-store fake; one storage contract suite runs against both the in-memory fake and SeaweedFS; Temporal time-skipping env plus a committed-history replay test; DB-backed isolation and integration tests run against CI services. No GPU. Rejected: tests that need a live GPU/LLM; making the whole suite depend on the network (offline unit tests must run clean). Details: notes.md#d8

### D9 · Effectively-once ingestion

Effectively-once without external-side-effect machinery: `artifact` unique on `(knowledge_base_id, checksum)`, `source` unique on `(knowledge_base_id, artifact_id)` for one item, `content_chunk` unique on `(content_version_id, start_offset)` for idempotent retried chunk writes, `ingestion_job` unique on `(knowledge_base_id, idempotency_key)` (scoped per base, so a duplicate-key conflict can never resolve to another base's job row), and the Temporal `ALLOW_DUPLICATE_FAILED_ONLY` id for start retries — all `INSERT … ON CONFLICT`. Each `content_version` stores its creating `ingestion_job_id`, which R15 uses for single-valued ready-searchability. `idempotency_keys` and advisory-lock "no newer attempt" fencing are deferred to the integration plan (this slice has no external side effects; content-addressed puts are already idempotent). Rejected: shipping fencing machinery with no consumer. Details: notes.md#d9

### D10 · Lexical search is a concrete ranked service this plan

Implement lexical search now as one concrete ranked-result service; introduce the per-retriever + fusion seam in the retrieval plan when a second retriever exists, targeting unweighted RRF (k=60). Rejected now: a fusion seam with a stub and a single retriever (an empty abstraction); weighted RRF (no eval data to tune weights, per MixSearch ADR-0001).

## Assumptions

- Embeddings/pgvector search is out of this slice; the embeddings table and pgvector usage arrive with the retrieval plan, not here.
- Real provider integrations and the MCP consumption harness (client seam, fake MCP server, provider fakes) are later plans; this plan builds none of them. The only fake this slice needs is the in-memory object-store fake.
- Category/taxonomy management is deferred; no `Category` tables are added here.
- SeaweedFS as default S3; `fastmcp.Client` (floor ≥4.1.3) as the MCP client (owner-confirmed).
- Multilingual (English/Spanish) search-quality fixtures begin in the retrieval plan.

## Risks

- Durable spine is hard (retries × object store × DB, no atomic commit) → enforce R6/R7/R8 with failure-injection tests and a history-size guard before anything sits on it.
- Knowledge-base isolation leaks → R1/R12 isolation tests run in every CI run, not just manual.
- Object-store/DB divergence → a content-addressed idempotent put plus a `pending→present` artifact row; a retry re-puts and converges. Deletion and reconciliation are deferred to the later delete plan (R5).
- Scope creep toward the full engine → Non-goals list; semantic/taxonomy/integrations are explicitly later plans.

## Rollout & rollback

- Local only (Docker Compose). No production rollout this plan. Build order 01 → 02 → 03: retrieval and demos depend on ingestion, which depends on the schema and blob store.
- Migrations are forward-only Alembic revisions; full undo is `alembic downgrade base` (one-step downgrade is not "empty" for a multi-revision first schema). No data backfill (greenfield).
- Rollback of code = revert the PR.

## Open questions

- None. Resolved 2026-12-08: the storage contract suite runs against the in-memory fake + SeaweedFS only (no second provider in Compose); the fake OpenAI-compatible model server is deferred to the retrieval plan, the first plan with an inference consumer.

## Impact

- Packages / directories: `src/mx_knowledge/` (domain, config, api, persistence, storage, ingestion, retrieval, workflows, activities), `migrations/`, `tests/`, `docker/`, `docker-compose.yml`.
- Data: PostgreSQL (schema + FTS indexes); SeaweedFS objects; Temporal namespaces/queues.
- Jobs / APIs: Temporal workflows + activities + task queues; REST `/v1/knowledge-bases`, `/v1/ingestions` (+ `/{id}` status, `/{id}/cancel`), `/v1/knowledge-items`, `/v1/search`, `/health`, `/ready`.

## Links

- `notes.md` (this plan folder) — the depth behind the main risk and the durable-spine mechanics: persistence/blob-store/Temporal choices (d1–d3), the testing spine (d8), and the effectively-once unique-key list (d9).
- `docs/main-instructions.md` — the governing project specification (import → persist → retrieve loop, §9–§14, §16–§20).
- `docs/reference-research.md` — verified contracts, reusable patterns, and defects to avoid across the six reference repos.
- `docs/decision-log.md` — durable decisions recorded as the plan closes.

## Phases

| Phase | Title | Status | Tasks |
| --- | --- | --- | --- |
| 01 | Persistence and storage foundation | done | 14/14 |
| 02 | Durable text/Markdown ingestion | impl-reviewed | 10/10 |
| 03 | Foundational API and lexical retrieval | in-progress | 7/7 |

## Decision log

<!-- One dated line per change made after approval. -->
- 2026-12-09 (Phase 01, task 5.2): The Temporal time-skipping test server is **not** added to the CI test job yet. Phase 01 has no Temporal integration test to use it, so an unused service would be unverifiable. Postgres + SeaweedFS service containers are wired now, and the `integration` marker split + `-m integration` CI run are in place.
- 2026-12-09 (Phase 02): The Phase 02 Temporal integration tests use the Temporal SDK's self-managed **ephemeral time-skipping test server** (`WorkflowEnvironment.start_time_skipping`), downloaded and driven per test and pinned transitively to the locked `temporalio` version — not a CI service container. This supersedes the Phase 01 expectation that a dedicated test-server "joins the job in Phase 02"; the CI `tests` job still wires only Postgres + SeaweedFS. A dedicated, network-free cached test-server is a CI-hardening follow-up if the runtime download ever proves a bottleneck.
