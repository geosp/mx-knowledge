I read only `/home/geo/develop/mx-knowledge/docs/plans/2026-12-08-store-find-imported-knowledge/plan.md`. For Pass 1, I first read only lines 1-40 and based my answer on the Summary (lines 13-21). Then I read the whole file (225 lines). I opened nothing else.

## From the Summary

This is the first end-to-end piece of a knowledge engine. You give it plain text or Markdown, it stores the content durably (PostgreSQL for records, an S3-compatible object store for the raw bytes), and you can search it later through a FastAPI REST API. Ingestion runs as Temporal workflows that pass only ids, while activities do the real work: storing the bytes, recording a content version that never changes, and indexing it for full-text search. Each knowledge base is kept separate by a knowledge-base context that every data-access call must carry. It is being built now because setup is finished, and it is the smallest build that proves import → persist → retrieve plus the durable-processing spine every later phase reuses. The main risk is keeping Temporal, Postgres and the object store consistent when they share no transaction. That is why duplicate rejection, cancellation, recovery and isolation are acceptance criteria.

## From the whole plan

The plan builds a local-only (Docker Compose) Python service, `mx_knowledge`. It takes in text and Markdown, stores the original bytes in SeaweedFS under their sha256 hash, and stores sources, items, content versions that never change, and chunks with source spans in PostgreSQL. It exposes REST endpoints under `/v1` for knowledge bases, ingestions, items and lexical (Postgres full-text) search. Ingestion is a Temporal workflow that passes only ids. Exactly-once results come from content-checksum dedup, an idempotency-keys table and attempt fencing. Objects are registered in the DB first and reads check tombstones, so the DB and object store stay consistent. The goal is to build and test the hard "durable spine" and the evidence/derived data model before later plans add embeddings, taxonomy and external OCR, transcription, conversion and web providers. The work runs in three phases: storage foundation, then ingestion, then API and retrieval.

## How the existing system works, per this plan

Almost nothing exists yet. Repository setup, CI and reference research are done, and the plan calls itself greenfield ("No data backfill (greenfield)"). It describes no current runtime behaviour. Its only notes on existing behaviour are about outside services: four existing provider services (ScanScribe, pandoc-mcp, MixSearch, MxWhisper) that keep job state in memory, purge it, and are not idempotent; MxWhisper, which uses a transcription-shaped single table and is tested against a real DB and a live LLM; and MixSearch, which uses unweighted RRF with k=60.

## Summary vs plan

- **Major** (Summary vs R8): The Summary says cancellation is an explicit acceptance criterion. R8 has no Given/When/Then for cancellation; its only scenario covers retrying after a kill. The Risks section also lists R6/R7/R8 failure-injection tests without saying anything about cancellation.
- **Major** (Summary "Main risk"): The details are pushed to `notes.md`. The plan then relies on notes.md for the hardest mechanisms (D1, D2, D3, D8, D9, and the Risks line on the lock). The Summary's main risk cannot be checked from this document alone.
- **Nit** (Summary): It leaves out the DB/object-store reconciliation (tombstones, sweep, reconciliation command), which is a large share of R5 and the Risks.
- **Nit** (Summary vs Terms "Ingestion job"): The Summary lists the activities as persist → version → index. The Terms list extract → normalize → index, and R9 lists queued → extracting → indexing → ready. These are three different step lists.
- **Nit** (Summary): It never mentions chunks or source spans, but R3 and R14 make them central to "retrieve with provenance".

## Sections I couldn't paraphrase (Blockers)

None. I could paraphrase every section, but R5/D2 came close. See the first Major under "Places where the parts don't connect".

## Unexplained project-specific terms, components, decisions

- **Major** (R5, D2, Risks): "lock", "held across the upload", and "abandoned run's lock" are never explained. The plan doesn't say which lock it means (row lock or advisory lock), who holds it, or how it gets reclaimed. It points to notes.md#d2 instead.
- **Major** (D3): "Temporal workflow-id policy" (which policy?), "DB unique row carrying a run id" (whose run id: Temporal's run id or ours?), and what the workflow id is derived from are all unstated.
- **Major** (D9): "a DB 'no newer attempt' guard" and "claim → do → store" are named but not described. The plan doesn't say what counts as an "external side effect" in a slice that has no providers.
- **Nit** (R5, Terms "Tombstone"): "reads as expired, not absent" — the plan never defines the "expired" state or response.
- **Nit** (R10): "consistent errors" — no error format is given.
- **Nit** (R14): "stably ordered" — the ordering and tie-break rule is never given.
- **Nit** (R7, D3): The history-size "cap" has no value.
- **Nit** (D4): "pin the server tag" is unexplained.
- **Nit** (Non-goals, D7, D1): "spec §2", "spec §14" and "spec" point to an outside document.
- **Nit** (D10): "MixSearch ADR-0001" is an outside reference.
- **Nit** (D6, D8): "per research" points to an outside document.
- **Nit** (Why): "The full engine has eight phases" is never listed, and it clashes with the plan's own Phases 01-03.
- **Nit** (R1): "(Phase 01)" refers to a phase before the Phases table introduces it.
- **Nit** (Assumptions): "owner-confirmed" — the plan doesn't say who the owner is.
- **Nit** (Rollout): "demos" are mentioned once and never defined or scoped.
- **Nit** (Non-goals): "the four provider services" are used before Terms names them.
- **Nit** (R4, R2): "processing configuration" and "new settings" — the plan never says which settings exist for text/Markdown.

## Places where the parts don't connect

- **Major** (What changes vs D1 / Assumptions / Impact): The plan contradicts itself on pgvector. "What changes" says the "pgvector extension enabled and the embeddings table reserved but unused". D1 says "pgvector and the embeddings table are introduced in the retrieval plan … (no empty table ships now)". Assumptions says the same as D1. Impact lists "schema + pgvector", Compose lists "Postgres+pgvector", and Non-goals says "schema/interfaces reserved". An implementer can't tell what the Phase 01 migration should contain.
- **Major** (R13 / D8 vs Non-goals / Assumptions / Open questions): R13 requires fakes for inference, embeddings, OCR, transcription, conversion and web, and requires the suite to pass "using provider fakes". D8 lists provider fakes and a scripted fake OpenAI-compatible server. But Assumptions says "The only fake this slice needs is the in-memory object-store fake", and Open questions defers the fake OpenAI server. R13's acceptance can't be built in this plan, or is empty.
- **Major** (D8 vs R12 / R14 / storage contract suite): D8 rejects "tests against the real DB". But Postgres full-text search, the isolation regression test and `INSERT … ON CONFLICT` all need real Postgres, and the contract suite runs against real SeaweedFS. The plan doesn't say how DB-backed tests run.
- **Major** (R5, Risks): The plan mentions a sweep, tombstoning, a "reconciliation command" and "recovery runs", but none of them appears in "What changes", Impact or the API. Nothing in scope deletes or tombstones artifacts, so the reason for sweep and tombstone reads in this slice is never stated.
- **Major** (R5, second scenario): It requires reclaiming a lock while the first attempt is still alive, with no duplicate row or orphan. The plan never says what happens when that live first attempt finishes its upload, and the mechanism is deferred to notes.md#d2.
- **Major** (R2, R4): Both require reprocessing behaviour, but nothing in this plan triggers reprocessing: there is no endpoint, workflow or config knob for it. These goals have no mechanism.
- **Major** (R9): The state list is queued → extracting → indexing → ready / failed / cancelled. The acceptance scenario expects "stored-but-not-indexed", which isn't in that list. R9 also puts state on the "item", but Terms puts progress on the "ingestion job".
- **Major** (R8): Cancellation is required, but no mechanism is given: no API route, no workflow cancellation handling, and no definition of what happens to partly stored artifacts.
- **Major** (Phases): The tasks (0/13, 0/9, 0/7) live elsewhere. Only R1 is tied to a phase, so there's no mapping from requirements or decisions to phases.
- **Major** (D4, D5): These are decisions about provider adapters and provider selection in a plan that builds no providers (Non-goals, Assumptions). They are mechanisms with no goal in this slice. R6's "because providers are not idempotent" has the same problem.
- **Nit** (What changes vs Impact): "chunks" is listed as an API resource, but Impact lists no chunks route.
- **Nit** (R3): "native unit when the provider supplied one" — this slice has no provider, so the clause is unclear for text/Markdown.
- **Nit** (Terms "RRF", D10): The term is defined, and a decision taken, for a component this plan explicitly doesn't build.
- **Nit** (R11): It tests "no inference endpoint configured", but nothing in this plan uses inference, so the test proves nothing.
- **Nit** (Links vs Decision log): Both `docs/decision-log.md` and an in-plan "Decision log" section exist, and the plan doesn't say which is authoritative.
- **Nit** (Frontmatter): `design_review: passed` even though the pgvector and fakes contradictions above are still there.

## Readability

- **Major** (R5): The main sentence is about 50 words and holds four rules: sha256 keys, DB-first registration, the lock held under a timeout, and tombstone-first reads. Its second scenario also had to be reread.
- **Major** (R10): One requirement holds two rules (every capability is reachable; handlers call only services). Its acceptance adds three more: typed models, consistent errors, paginated lists.
- **Nit** (Summary "Main risk"): One sentence of about 45 words.
- **Nit** (Why, first sentence): About 40 words with a long parenthetical; I had to reread it.
- **Nit** (D2): One sentence of about 45 words holding five rules.
- **Nit** (D3): The semicolon-chained clauses mix three decisions: Temporal, ids-only payloads plus a CI cap, and two-level duplicate rejection.
- **Nit** (D4): In "Because job/upload state is in-memory and purged", the subject (the providers' state) has to be inferred; I had to reread it.
- **Nit** (R6): "Two stacks back this" — "stacks" is unclear; D3 calls it "two-level".
- **Nit** (Terms "Tombstone"): "reads check it before reporting missing so a deleted artifact reads as expired, not absent" — I had to reread it.
- **Nit** (Rollout): "forward-only" sits next to "full undo is `alembic downgrade base`", and "one-step downgrade is not 'empty' for a multi-revision first schema" had to be reread.
- **Nit** (R7): Holds three rules: ids-only payloads, a history-size guard, and all I/O in activities.
- **Nit** (R9): Holds three rules: the state list, partial readiness, and future enrichment reusing the same model.
- **Nit** (R1 / R12 / Risks): Knowledge-base isolation and its test are stated three times.
- **Nit** (Non-goals / Assumptions / D4 / Open questions): "MCP harness and provider fakes are later; this plan builds none" is stated three or four times.
- **Nit** (What changes / D1 / Assumptions / Non-goals): The pgvector and embeddings status is stated four times, and the statements disagree.
- **Nit** (Terms "Tombstone" / R5 / Risks): The tombstone-read rule is stated three times.
