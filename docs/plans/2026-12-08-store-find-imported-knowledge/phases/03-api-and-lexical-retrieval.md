---
phase: 3
title: Foundational API and lexical retrieval
status: in-progress
branch: feat/4-foundational-api-lexical-retrieval
base: fcef682194c90eb11d9239ecf145b24dacf1c0d7
delivers: [R1, R5, R6, R8, R10, R11, R12, R15, R16, R3]
design_review: { status: passed, rounds: 4, last: 2026-12-08 }
impl_review: { status: changes-requested, rounds: 1, last: 2026-12-09 }
approved: 2026-12-08
---

# Phase 03 · Foundational API and lexical retrieval

## Goal

A versioned REST API exposes the slice end to end — create a knowledge base, ingest text/Markdown, watch progress, browse items and chunks, and lexically search stored knowledge with verifiable source references — with no route handler touching the database or a provider.

## Tasks

### 1. Application services and API surface

- [x] 1.1 Application services for knowledge-base, ingestion, item/chunk, and search operations (business logic out of handlers) (R10, D7). Verify: services callable without FastAPI.
- [x] 1.2 FastAPI routers `/v1/knowledge-bases`, `/v1/ingestions` (+ `/{id}` status, `/{id}/cancel`), `/v1/knowledge-items` (+ `/versions`, `/chunks`), `/v1/search`, `/health`, `/ready`; add the **API service** image to the Compose stack now that route code exists; typed request/response models, consistent error shape, correct status codes, pagination, bounded result counts (R10); enforce the R16 request-body size limit and content-type validation on `/v1/ingestions` (413 oversize, 415 unsupported type); the `POST /v1/ingestions` path re-verifies end-to-end that a duplicate idempotency key returns the existing job and that the first `put` registered the artifact (R5, R6, R16, D7). Verify: OpenAPI generated; per-endpoint contract tests including 413, 415, and the duplicate-POST existing-job response.
- [x] 1.3 Every request carries an explicit knowledge-base context down to the repository (R1). Verify: cross-base access returns not-found; R12 isolation test green through the API.

### 2. Retrieval

- [x] 2.1 Lexical search over the FTS index restricted to chunks whose `content_version` was produced by an ingestion job in state `ready` (join via `content_version.ingestion_job_id`), bounded and stably ordered with a deterministic tiebreaker on `content_chunk.id` (not `ts_rank` ties), returning chunk text + knowledge-item/content-version ids + source span (R15, R3, R9). Verify: English relevance fixtures check ordering + evidence fields; a fixture asserts a version whose job is not `ready` returns no hits.
- [x] 2.2 Implement lexical search as one concrete ranked-result service (D10); the per-retriever + fusion seam and unweighted RRF (k=60) arrive with the retrieval plan, not here. Verify: the service returns a ranked list the API consumes; no fusion stub ships.

### 3. Demonstration and docs

- [x] 3.1 Reproducible demo as a `docs/demos/<YYYY-MM-DD>-<slug>/README.md` record (per `docs/demos/README.md`): create a base → import text + Markdown → poll progress → search → retrieve a chunk with its source span, entirely over HTTP (R10, R11). Verify: the recorded commands run against the local Compose stack and pass.
- [x] 3.2 Failure-scenario demos for the slice: repeated import (R6), KB isolation (R12), cancellation (R8) as executable checks, not prose. Verify: each demo exits non-zero if the behavior regresses.

## Rollout

Local only. API is `/v1`; additive later. No breaking changes in this plan.
