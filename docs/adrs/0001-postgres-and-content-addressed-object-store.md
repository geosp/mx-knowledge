---
status: accepted
date: 2026-12-10
supersedes: null
plan: docs/plans/2026-12-08-store-find-imported-knowledge
---

# ADR-0001: PostgreSQL system of record and a content-addressed object store

## Context

mx-knowledge stores structured knowledge (bases, items, versions, chunks, job state) and the
original bytes it was given (documents, recordings, provider outputs). The spec asks us to avoid
infrastructure that isn't justified, and it requires S3-compatible artifact storage that can be
swapped out. PostgreSQL full-text search can serve lexical retrieval, and pgvector can serve
semantic retrieval later. A separate search engine or vector database would add a second store to
keep consistent with no gain at this scale.

Bytes and rows can't be committed atomically together. If a database transaction stayed open for
the whole of an unbounded upload, it would stall retries and hold locks while idle. Keying objects
by their content makes an upload safe to retry without any lock.

## Decision

We will keep all structured knowledge and processing state in PostgreSQL (SQLAlchemy + Alembic),
with lexical search done in PostgreSQL itself. Artifact bytes will go into a pluggable
S3-compatible store behind a small storage Protocol (`put`/`get`/`stat`/`delete`/`list_objects`),
under content-addressed `sha256/<hex>` keys, so `put` is idempotent. An artifact row moves
`pending` → `present` once its object is confirmed.

## Consequences

- One database to back up, migrate and reason about. Search results and stored knowledge never
  diverge, because the `tsvector` is written in the same row as the chunk.
- pgvector and the embeddings table arrive with the retrieval plan, in the same database.
- A retried or concurrent upload converges on the same object; a failed start leaves at most an
  unreferenced blob, never an orphan row.
- Callers never see an SDK's types, and SeaweedFS (the default) can be replaced by any provider
  that passes the shared storage contract suite.
- Deletion is harder: one object key can be shared across knowledge bases, so the deletion plan
  must reference-count keys and reconcile the store with the database.
