---
phase: 1
title: Persistence and storage foundation
status: done
branch: docs/store-find-imported-knowledge-plan
base: 6ebba7e6a1852c027bd5850d8f13372e03436925
delivers: [R1, R2, R4, R5, R13, R14]
design_review: { status: passed, rounds: 4, last: 2026-12-08 }
impl_review: { status: passed, rounds: 2, last: 2026-12-09 }
approved: 2026-12-08
---

# Phase 01 · Persistence and storage foundation

## Goal

A PostgreSQL schema for the modality-independent model, a pluggable content-addressed blob store (SeaweedFS + in-memory fake), knowledge-base isolation in the data-access layer, config, and the Docker Compose + test spine every later phase reuses.

## Tasks

### 1. Config and dev environment

- [x] 1.1 Pydantic Settings groups (DB, Temporal, object store, ingestion limits — max request-body bytes, max chunk count, accepted content types for R16) with a documented `.env.example`, per-subsystem prefixes, secrets fail-fast, DB URL from parts (D1, D2, R16). No inference settings are read this slice (R11 constructs no client). Verify: settings load with no secret set → clear actionable error; the ingestion-limit group has validated positive bounds.
- [x] 1.2 Docker Compose infra services: Postgres+pgvector, Temporal (+ UI), SeaweedFS (S3) (D1, D2, D8). The worker service joins in Phase 02 and the API service in Phase 03, once their code exists (no service image is defined before the code it runs). Verify: `docker compose up` reaches healthy Temporal + Postgres + SeaweedFS.
- [x] 1.3 `alembic` init + an empty baseline revision (the schema and its `tsvector`/FTS setup arrive with the table migration in 2.2, so no FTS object is created before the tables it indexes) (D1). Verify: `alembic upgrade head` then `downgrade base` clean on a fresh DB.

### 2. Domain model and persistence

- [x] 2.1 SQLAlchemy models over an `asyncpg` engine (asyncpg is under the PostgreSQL License, SPDX `PostgreSQL`; that id was added to the CI `licenses` allowlist so the gate stays green) — KnowledgeBase (with a language-preference field), Source, KnowledgeItem, ContentVersion, ContentChunk, Artifact — each non-KB-scoped entity carries `knowledge_base_id`; unique keys per notes.md#d9 (artifact `(knowledge_base_id, checksum)`; source `(knowledge_base_id, artifact_id)`; content_version `(knowledge_item_id, normalized_checksum, processing_version/config_hash)`; content_chunk `(content_version_id, start_offset)`) (R1, R2, R4, D6). Verify: model imports; FK + unique constraints present.
- [x] 2.2 Alembic migration for the schema in 2.1, including the `tsvector` column **populated on insert** (a plain column whose value is set by a `BEFORE INSERT` trigger or the writer, with the per-row `regconfig` stored — NOT a DB generated column, since `to_tsvector` is STABLE and generated columns require IMMUTABLE) + a GIN FTS index on the chunk table (D1). Verify: `upgrade head` on an empty DB succeeds; `tsvector` column + GIN index + unique constraints present.
- [x] 2.3 A repository/unit-of-work layer that requires a knowledge-base context on every read and write; no query path can omit it (R1). Verify: attempting an unscoped query raises; R1 isolation test passes (see 3.3).

### 3. Isolation and immutability tests

- [x] 3.1 Domain invariant tests: a content version never mutates after creation; reprocessing yields a new version id, old row unchanged (R4). Verify: unit + DB-integration tests pass.
- [x] 3.2 Stable-id test: a knowledge item keeps its id across content versions (R2). Verify: unit test.
- [x] 3.3 Data-access isolation regression test (R1): seed two bases, read and list through one base's mandatory KB context, assert zero cross-base rows (the retrieval-time cross-base test is Phase 03, R12). Verify: the test is red if the mandatory KB context is removed.

### 4. Object store

- [x] 4.1 `BlobStore` Protocol (`put/get/stat/delete` + `list_objects`) with `sha256/<hex>` keys and a narrow error taxonomy; `delete`/`list_objects` stay on the Protocol for interface completeness but ship untested this slice — the deletion plan owns their cross-base ref-counting semantics (D2, R5). Verify: interface-only tests; the contract suite (4.2) exercises `put/get/stat` only.
- [x] 4.2 In-memory fake + SeaweedFS (S3, boto3) adapter sharing one `put/get/stat` contract suite; same bytes → same key (idempotent put) (D2, D8, R5). Add a mypy `ignore_missing_imports` override for boto3 **and asyncpg** (neither ships a `py.typed`) under the repo's strict mypy, or import only through SQLAlchemy's dialect string. Verify: same contract suite green against both backends; `mypy` passes.
- [x] 4.3 Convergent content-addressed registration: the application service's idempotent `put` returns the `sha256/<hex>` ref, the first activity registers the `artifact` row `pending` and marks it `present` once `stat` confirms the object; a retried or concurrent upload re-puts the same key and converges with no duplicate row (D2, R5). Verify: failure-injection — interrupt after the row is written but before `present`; the retry re-puts and reaches present with no duplicate. No lock is held across the upload (D2, notes.md#d2).

### 5. Test spine

- [x] 5.1 In-memory object-store fake + the storage contract suite wired to CI (D2, D8, R13). No provider fakes in this phase — the text/Markdown path uses none. Verify: `pytest` green with no GPU and no network.
- [x] 5.2 CI service containers and a unit-vs-integration pytest marker split: register a `integration` marker and make offline tests default; add Postgres and SeaweedFS service containers plus a pinned, cached Temporal test-server to the test job and run it with `-m integration`; a missing service makes the integration test fail (never silently skip). Adding a required job also updates `ci_gate.py`'s required list and `test_ci_gate.py` (R13, R14, D8). Verify: on a push the DB-integration, isolation, and storage-contract tests run (not skipped); `uv run pytest` offline still passes with no network. Note: the pinned/cached **Temporal test-server is deferred out of the CI job** — Phase 01 ships no Temporal integration test to use it, so CI wires only Postgres + SeaweedFS; Phase 02 later delivers its Temporal tests via the SDK's self-managed ephemeral time-skipping server, not a CI service (recorded in plan.md's decision log and `docs/decision-log.md`).

## Rollout

Local Compose only. Forward-only migrations; full undo is `alembic downgrade base` (see plan Rollout).
