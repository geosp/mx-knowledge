---
phase: 2
title: Durable text/Markdown ingestion
status: draft
branch: null
base: null
delivers: [R3, R6, R7, R8, R9, R11]
design_review: { status: changes-requested, rounds: 3, last: 2026-12-08 }
impl_review: { status: none, rounds: 0, last: null }
approved: null
---

# Phase 02 · Durable text/Markdown ingestion

## Goal

Importing plain text or Markdown persists the artifact, records an immutable content version and chunks, and indexes for search — durably, idempotently, cancellably, and with observable state, all without any generative LLM.

## Tasks

### 1. Ingestion contract

- [ ] 1.1 Normalized ingestion contract + provider-selection rule by content type (text/markdown handled; others map to adapters reserved for later plans) (D5, R7). Verify: a submitted text/markdown payload is routed without any model call.
- [ ] 1.2 IngestionJob state machine owned by the job: queued → processing → ready, or failed/cancelled, as persisted transactional state (R9, D9). Verify: unit test over the allowed transitions; no separate "indexing" state (the tsvector is a generated column written with the chunk row).
- [ ] 1.3 Alembic migration for the durable `ingestion_job` table: state, the caller-supplied idempotency key as a UNIQUE column (used as the Temporal workflow id), and the knowledge-base + artifact references (R8, R9, D9). Verify: `upgrade head` / `downgrade` clean; the idempotency key is a UNIQUE constraint (not merely indexed).

### 2. Temporal workflows and activities

- [ ] 2.1 Ingestion workflow passing only ids/refs; a CI check fails any workflow-history payload over the configured cap (R7, D3). Verify: time-skipping test + history-size guard green.
- [ ] 2.2 Activities: register the `artifact` row from the staged ref (Phase 01); create ContentVersion + ContentChunks with char-offset spans in **one transaction**, with the `tsvector` generated column written per chunk (no separate index activity) and a `content_chunk` unique key `(content_version_id, start_offset)` making a retried chunk write idempotent (R3, R5, R7, D6, D9). Verify: activity unit tests with fakes; a forced duplicate chunk-execution after a committed version produces no duplicate chunks; a chunk row is immediately FTS-searchable on write.
- [ ] 2.3 Effectively-once ingestion (DB layer): `artifact` unique on `(knowledge_base_id, checksum)` and `source` unique on `(knowledge_base_id, artifact_id)` guarantee one artifact and one knowledge item, both via `INSERT … ON CONFLICT` (R6, D9). Verify: submit identical content twice through the start service (2.4) → one artifact, one item.
- [ ] 2.4 Stage-and-start application service: `INSERT ingestion_job … ON CONFLICT (idempotency key)`, then the idempotent `put` of the bytes, then Temporal `start` with that key as the workflow id (`ALLOW_DUPLICATE_FAILED_ONLY`); on a start failure after the row commits, mark the job `failed` (never a stranded `queued` row) (R6, R8, D3, D7). Verify: unit test — the same key twice returns the existing job; a stubbed start failure leaves the job `failed`, and only an unreferenced blob (R5). The HTTP `POST /v1/ingestions` re-verifies this end-to-end in Phase 03.

### 3. Reliability

- [ ] 3.1 Cancellation: cancel an ingestion job (`WAIT_CANCELLATION_COMPLETED`); the job reaches `cancelled` and committed-but-not-ready rows stay queryable as not ready — no compensation this slice (R8). Verify: time-skipping cancel test.
- [ ] 3.2 Ambiguous-failure recovery: kill an activity mid-request and retry — the content-addressed put and the DB unique constraints converge with no duplicate or half-written knowledge (R8, D9); a start that fails after the job row commits marks the job `failed` (never a stranded `queued` row) and leaves at most an unreferenced blob, no orphan artifact row (R5, R8, notes.md#d3). Verify: two failure-injection tests green.

### 4. Graceful degradation

- [ ] 4.1 Prove text/Markdown ingestion and later retrieval require no generative LLM (no inference client constructed on this path) (R11). Verify: integration test runs with inference disabled.

## Rollout

Local only. New activities registered on a dedicated task queue namespaced by env so test workers never pull live work.
