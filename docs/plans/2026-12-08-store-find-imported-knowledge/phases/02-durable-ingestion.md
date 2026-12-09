---
phase: 2
title: Durable text/Markdown ingestion
status: in-progress
branch: feat/4-durable-text-ingestion
base: b684dc2353605beb05a67488e3a2a0d42900cffd
delivers: [R3, R6, R7, R8, R9, R11]
design_review: { status: passed, rounds: 4, last: 2026-12-08 }
impl_review: { status: changes-requested, rounds: 1, last: 2026-12-09 }
approved: 2026-12-08
---

# Phase 02 · Durable text/Markdown ingestion

## Goal

Importing plain text or Markdown persists the artifact, records an immutable content version and chunks, and indexes for search — durably, idempotently, cancellably, and with observable state, all without any generative LLM.

## Tasks

### 1. Ingestion contract

- [x] 1.1 Normalized ingestion contract + provider-selection rule by content type (text/markdown handled; others map to adapters reserved for later plans) (D5, R7). Verify: a submitted text/markdown payload is routed without any model call.
- [x] 1.2 IngestionJob state machine owned by the job: queued → processing → ready, or failed/cancelled, as persisted transactional state. A first activity may move `queued`/`failed` → `processing` (recovering an ambiguous start whose response was lost), and the last activity moves `processing` → `ready` on commit (R9, D9). Verify: unit test over the allowed transitions including `failed → processing`; no separate "indexing" state (the `tsvector` is a plain column written with the chunk row).
- [x] 1.3 Alembic migration for the durable `ingestion_job` table — state, the caller idempotency key UNIQUE on `(knowledge_base_id, idempotency_key)` (per-base scoped), the KB + artifact refs, and a nullable `knowledge_item_id` set once the creating activity runs — plus a nullable `content_version.ingestion_job_id` FK recording which job produced each version (the R15 ready-searchability source) (R8, R9, D9). Verify: `upgrade head`/`downgrade` clean; the idempotency key is UNIQUE per base (not merely indexed); the `content_version.ingestion_job_id` FK is present.

### 2. Temporal workflows and activities

- [x] 2.1 Ingestion workflow passing only ids/refs; a pytest guard in the existing `tests` job (not a new CI job) fails any workflow-history payload over the 64 KiB cap (R7, D3). Verify: time-skipping test + history-size guard green.
- [x] 2.2 Activities: register the `artifact` row from the staged ref (Phase 01); create ContentVersion + ContentChunks with char-offset spans in **one transaction**, the `tsvector` written per chunk as a plain column populated on insert (no separate index activity), with a `content_chunk` unique key `(content_version_id, start_offset)` making a retried chunk write idempotent. The version's activity sets `content_version.ingestion_job_id` and the job's `knowledge_item_id`, and moves the job `processing → ready` on commit (R3, R5, R7, R9, D6, D9). Verify: activity unit tests with fakes; a forced duplicate chunk-execution after a committed version produces no duplicate chunks; the job reaches `ready` only after version+chunks commit; a chunk row is FTS-searchable once its job is `ready`.
- [x] 2.3 Effectively-once ingestion (DB layer): `artifact` unique on `(knowledge_base_id, checksum)` and `source` unique on `(knowledge_base_id, artifact_id)` guarantee one artifact and one knowledge item, both via `INSERT … ON CONFLICT` (R6, D9). Verify: submit identical content twice through the start service (2.4) → one artifact, one item.
- [x] 2.4 Stage-and-start application service: `INSERT ingestion_job … ON CONFLICT (knowledge_base_id, idempotency_key)` — **only the row-insert winner proceeds** to put-and-start, the losers get the existing job back; then the idempotent `put` of the bytes, then Temporal `start` with that key as the workflow id (`ALLOW_DUPLICATE_FAILED_ONLY`), validating the key fits the 1000-char workflow-id limit. A start that returns an error after the commit marks the job `failed`; a same-key retry of a still-`queued`/`failed` row re-attempts the start (idempotent via the reuse policy) (R6, R8, D3, D7). Verify: unit test — the same key twice returns the existing job and only the winner starts; a stubbed start failure leaves the job `failed` with only an unreferenced blob (R5); a same-key retry of a `queued` row re-attempts the start. The HTTP `POST /v1/ingestions` re-verifies this end-to-end in Phase 03.

### 3. Reliability

- [x] 3.1 Cancellation: cancel an ingestion job (`WAIT_CANCELLATION_COMPLETED`); the job reaches `cancelled` and committed-but-not-ready rows stay queryable as not ready — no compensation this slice (R8). Verify: time-skipping cancel test.
- [x] 3.2 Ambiguous-failure recovery: kill an activity mid-request and retry — the content-addressed put and the DB unique constraints converge with no duplicate or half-written knowledge (R8, D9); a start that returns an error marks the job `failed` and a same-key retry of a `queued`/`failed` row re-attempts it (a crash-before-start `queued` row is resurrected only by that same-key retry — automatic reconciliation is a later ops plan), and a failed `put`/start leaves at most an unreferenced blob (R5, R8, notes.md#d3). Verify: two failure-injection tests green.

### 4. Graceful degradation

- [x] 4.1 Prove text/Markdown ingestion and later retrieval require no generative LLM (no inference client constructed on this path) (R11). Verify: integration test runs with inference disabled.

## Rollout

Local only. Add the **worker service** image to the Compose stack now that activity code exists (task 2.2/2.4). New activities are registered on a dedicated task queue namespaced by env so test workers never pull live work.
