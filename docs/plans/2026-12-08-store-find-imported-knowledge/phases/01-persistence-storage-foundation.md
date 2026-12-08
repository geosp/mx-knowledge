---
phase: 1
title: Persistence and storage foundation
status: draft
branch: null
base: null
delivers: [R1, R2, R4, R5, R13, R14]
design_review: { status: changes-requested, rounds: 2, last: 2026-12-08 }
impl_review: { status: none, rounds: 0, last: null }
approved: null
---

# Phase 01 · Persistence and storage foundation

## Goal

A PostgreSQL schema for the modality-independent model, a pluggable content-addressed blob store (SeaweedFS + in-memory fake), knowledge-base isolation in the data-access layer, config, and the Docker Compose + test spine every later phase reuses.

## Tasks

### 1. Config and dev environment

- [ ] 1.1 Pydantic Settings groups (DB, Temporal, object store, inference placeholders, KB limits) with a documented `.env.example`, per-subsystem prefixes, secrets fail-fast, DB URL from parts (D1, D2). Verify: settings load with no secret set → clear actionable error.
- [ ] 1.2 Docker Compose: Postgres+pgvector, Temporal (+ UI), SeaweedFS (S3), API service, worker service (D1, D2, D8). Verify: `docker compose up` reaches healthy Temporal + Postgres + SeaweedFS.
- [ ] 1.3 `alembic` init + first migration with the FTS/`tsvector` setup (D1). Verify: `alembic upgrade head` then `downgrade base` clean on a fresh DB. (pgvector + the embeddings table are added in the retrieval plan, not here.)

### 2. Domain model and persistence

- [ ] 2.1 SQLAlchemy models — KnowledgeBase (with a language-preference field), Source, KnowledgeItem, ContentVersion, ContentChunk, Artifact — each non-KB-scoped entity carries `knowledge_base_id`; unique keys per notes.md#d9 (artifact on content checksum; content_version on `(knowledge_item_id, normalized_checksum, processing_version/config_hash)`) (R1, R2, R4, D6). Verify: model imports; FK + unique constraints present.
- [ ] 2.2 Alembic migrations for the schema in 2.1 (D1). Verify: `upgrade head` on an empty DB; FTS/`tsvector` and unique constraints present.
- [ ] 2.3 A repository/unit-of-work layer that requires a knowledge-base context on every read and write; no query path can omit it (R1). Verify: attempting an unscoped query raises; R1 isolation test passes (see 3.3).

### 3. Isolation and immutability tests

- [ ] 3.1 Domain invariant tests: a content version never mutates after creation; reprocessing yields a new version id, old row unchanged (R4). Verify: unit + DB-integration tests pass.
- [ ] 3.2 Stable-id test: a knowledge item keeps its id across content versions (R2). Verify: unit test.
- [ ] 3.3 Data-access isolation regression test (R1): seed two bases, read and list through one base's mandatory KB context, assert zero cross-base rows (the retrieval-time cross-base test is Phase 03, R12). Verify: the test is red if the mandatory KB context is removed.

### 4. Object store

- [ ] 4.1 `BlobStore` Protocol (`put/get/stat/delete` + `list_objects`) with `sha256/<hex>` keys; narrow error taxonomy (D2, R5). Verify: interface-only tests.
- [ ] 4.2 In-memory fake + SeaweedFS (S3) adapter sharing one contract suite; same bytes → same key (idempotent put) (D2, D8, R5). Verify: same contract suite green against both backends.
- [ ] 4.3 Convergent content-addressed registration: the API's idempotent `put` returns the `sha256/<hex>` ref, the first activity registers the `artifact` row `pending` and marks it `present` once `stat` confirms the object; a retried or concurrent upload re-puts the same key and converges with no duplicate row (D2, R5). Verify: failure-injection — interrupt after the row is written but before `present`; the retry re-puts and reaches present with no duplicate. No lock is held across the upload (D2, notes.md#d2).

### 5. Test spine

- [ ] 5.1 In-memory object-store fake + the storage contract suite wired to CI (D2, D8, R13). No provider fakes in this phase — the text/Markdown path uses none. Verify: `pytest` green with no GPU and no network.
- [ ] 5.2 CI service containers and a unit-vs-integration pytest marker split: add Postgres and SeaweedFS service containers plus a pinned, cached Temporal test-server to the test job, and run the integration marker set; adding a required job also updates `ci_gate.py`'s required list and `test_ci_gate.py` (R13, R14, D8). Verify: on a push the DB-integration, isolation, and storage-contract tests run (not skipped); offline unit tests still pass with no network.

## Rollout

Local Compose only. Forward-only migrations; full undo is `alembic downgrade base` (see plan Rollout).
