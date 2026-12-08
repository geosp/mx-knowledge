---
phase: 3
title: Foundational API and lexical retrieval
status: draft
branch: null
base: null
delivers: [R10, R12, R15, R3]
design_review: { status: changes-requested, rounds: 2, last: 2026-12-08 }
impl_review: { status: none, rounds: 0, last: null }
approved: null
---

# Phase 03 · Foundational API and lexical retrieval

## Goal

A versioned REST API exposes the slice end to end — create a knowledge base, ingest text/Markdown, watch progress, browse items and chunks, and lexically search stored knowledge with verifiable source references — with no route handler touching the database or a provider.

## Tasks

### 1. Application services and API surface

- [ ] 1.1 Application services for knowledge-base, ingestion, item/chunk, and search operations (business logic out of handlers) (R10, D7). Verify: services callable without FastAPI.
- [ ] 1.2 FastAPI routers `/v1/knowledge-bases`, `/v1/ingestions` (+ `/cancel`, status), `/v1/knowledge-items` (+ `/versions`, `/chunks`), `/v1/search`, `/health`, `/ready`; typed request/response models, consistent error shape, correct status codes, pagination, bounded result counts (R10). Verify: OpenAPI generated; contract tests per endpoint.
- [ ] 1.3 Every request carries an explicit knowledge-base context down to the repository (R1). Verify: cross-base access returns not-found; R12 isolation test green through the API.

### 2. Retrieval

- [ ] 2.1 Lexical search over the FTS index, bounded and stably ordered with a deterministic tiebreaker on `content_chunk.id` (not `ts_rank` ties), returning chunk text + knowledge-item/content-version ids + source span (R15, R3). Verify: English relevance fixtures check ordering + evidence fields.
- [ ] 2.2 Implement lexical search as one concrete ranked-result service (D10); the per-retriever + fusion seam and unweighted RRF (k=60) arrive with the retrieval plan, not here. Verify: the service returns a ranked list the API consumes; no fusion stub ships.

### 3. Demonstration and docs

- [ ] 3.1 Reproducible demo script (curl or Python) in `docs/demos/`: create a base → import text + Markdown → poll progress → search → retrieve a chunk with its source span, entirely over HTTP (R10, R11). Verify: script runs against the local Compose stack and passes.
- [ ] 3.2 Failure-scenario demos for the slice: repeated import (R6), KB isolation (R12), cancellation (R8) as executable checks, not prose. Verify: each demo exits non-zero if the behavior regresses.

## Rollout

Local only. API is `/v1`; additive later. No breaking changes in this plan.
