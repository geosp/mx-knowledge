# Design review round 3 · fresh reader · plan · 2026-12-08
Rev: HEAD dacfaf2c123ddc15e5dc06978bb8f54b28f78324 (branch docs/store-find-imported-knowledge-plan)
Input: plan.md only (no other files, no project instructions). Report written verbatim from the reviewer's returned text (save-report supports only the Claude Code transcript store; this Kilo/VS Code harness does not expose it, so the report was transcribed, not re-summarized).

## From the Summary

This plan builds the first working end-to-end slice of the knowledge engine: you can import text or Markdown over a REST API, have it durably stored, and find it again by lexical search — deliberately without external services or any generative LLM. It stands up PostgreSQL as the system of record, a pluggable S3-compatible object store (SeaweedFS by default), and Temporal workflows that pass only ids/refs while the real work happens in activities, with all data isolated per knowledge base. The reason is sequencing: this is the smallest build that proves the import→persist→retrieve loop and the durable-processing spine that every later phase reuses, de-risking them early. The main risk is that spine itself (Temporal + Postgres + object store, with no atomic commit across them), so duplicate prevention, cancellation, and recovery are written as explicit acceptance criteria.

## From the whole plan

The plan creates a new `mx_knowledge` package with a FastAPI REST API, a PostgreSQL schema (Alembic migrations, full-text search indexes, no pgvector yet), a content-addressed pluggable blob store (SeaweedFS + in-memory fake), and Temporal-based ingestion workflows whose payloads carry only ids/refs. Imports of text/Markdown flow through a pipeline of source → immutable checksummed content versions → chunks, each chunk keeping a source span so provenance is preserved and precision is never invented, with duplicate suppression at the database and workflow-id levels and strict per-knowledge-base isolation enforced in the data-access layer. Lexical search, id retrieval, and ingestion all work with no LLM and no GPU. The point is to build and independently test the durable ingestion spine — idempotent retries, cancellation, recovery, KB isolation — before later plans layer on embeddings, taxonomy, and the external provider integrations.

## How the existing system works, per this plan

The plan is essentially greenfield ("No data backfill (greenfield)"), so it describes almost no existing running system: what exists is a completed repository setup, a governing specification (`docs/main-instructions.md`), and reference research across six repos, including defects to avoid. The only existing behaviors asserted are about the external provider services it will eventually consume — their job/upload state is in-memory and purged, and MxWhisper uses a transcription-shaped data model that the plan explicitly rejects copying. There is no existing knowledge engine behavior to modify; everything in the plan is new.

## Summary vs plan

- **Major — Summary (¶2) vs R5/D3:** The Summary says "persisting the artifact … and indexing the text … happens in activities," but R5/D3 have the **API service** writing artifact bytes to the object store *before the workflow starts* (the activity only registers the DB row), and R9 explicitly says there is "no separate indexing step" (the tsvector is a generated column written with the chunk row). The Summary mislocates where bytes are written and implies an indexing activity the plan rejects.
- **Major — Summary ("Details: notes.md"):** The Summary itself points to notes.md for the main-risk details, and mechanisms like the workflow-id derivation (R6) live only there, but notes.md is never introduced or linked in the Links section — the Summary isn't self-contained on its own stated risk.
- **Nit — Summary ("no external services"):** overbroad; Temporal and SeaweedFS are external services in the Compose stack — the Summary means no external *provider* services (D4), but doesn't say so.
- **Nit — Summary vs R8:** Summary lists cancellation as an acceptance criterion without R8's qualifier that cancellation leaves committed rows stored-but-not-ready with no compensation — a Summary reader would assume clean rollback.

## 4. Sections I couldn't paraphrase

No findings. (Rollout's "one-step downgrade is not 'empty' for a multi-revision first schema" nearly qualified — see the readability nit below.)

## 5. Used but never explained (project-specific)

- **Major — `notes.md` (Summary, R6, D1, D2, D3, D8, D9):** repeatedly cited as the home of key details ("mechanism: notes.md#d9") but never introduced, linked, or described.
- **Major — "the retrieval plan", "the integration plan", "the deletion plan" (Non-goals, D1, D3, D4, D9, D10, Assumptions, Risks):** load-bearing future plans, referenced as if defined, with no titles, links, or dates anywhere.
- **Major — "spec §2 / §9–§14 / §16–§20" (Non-goals, D7, Links):** cited as authority ("optional per spec §14") with no statement of what those sections say.
- **Major — "MixSearch ADR-0001" (D10):** sole justification for rejecting weighted RRF; never explained.
- **Major — `ci_gate.py` (R14):** treated as existing CI machinery whose required-job list must be updated; never introduced.
- **Nit — "reference services" (D8) vs "six reference repos" (Links):** two names, one referent.
- **Nit — "processing version/config" (Terms: Content version; R4):** what identifies/produces a "processing version" is never defined.
- **Nit — "tombstones, sweep, reconciliation" (Non-goals, Terms):** deletion jargon used three times, never defined.
- **Nit — "RRF" (D10):** acronym never expanded.
- **Nit — "demos" (Rollout):** appears only in the build-order sentence, never mentioned elsewhere.

## 6. Places where the parts don't connect

- **Major — R8:** goal "an ingestion job can be cancelled" with no stated mechanism — Impact's API list (`/v1/ingestions`, etc.) names no cancel endpoint or verb, and nothing says how a cancel is requested.
- **Major — R6 / D3 / D9:** "The Temporal workflow id is the caller idempotency key" — never says how the id is derived (caller-supplied? checksum-derived?), yet the API behavior "duplicate POST returns the existing job" depends entirely on it; the answer is deferred to notes.md#d9.
- **Major — R9 vs R15:** nowhere states whether lexical search excludes chunks of not-ready/partially-ingested items; R9 only proves readiness *reporting*, and R15 says "indexed content" without a ready-only qualifier.
- **Major — R7 / D3:** a "history-size guard" / "any history payload over a size cap" is enforced by CI, but the cap value is never stated here.
- **Major — D2 vs D9:** D2's storage Protocol ships `delete` (and `list_objects`) with no consumer this slice, while D9 explicitly rejects "shipping fencing machinery with no consumer" — the same reasoning should exclude `delete`; the asymmetry is unexplained.
- **Major — D4:** "Because job/upload state is in-memory and purged" relies on unstated external-service behavior (presumably from the reference research) never summarized in this plan.
- **Nit — Impact:** lists `/health` and `/ready` endpoints; no requirement covers their behavior.
- **Nit — Open questions:** introduces "the fake OpenAI-compatible model server" as a resolved topic; it appears nowhere in the body beforehand.
- **Nit — Phases:** table lists task counts (0/13, 0/9, 0/7) but Links provides no path to phase documents.

## 7. Readability

- **Major — R5, first sentence (~48 words):** packs API `put`, activity registration, pending→present, and content-addressed convergence into one sentence; "a first activity" is ambiguous ("a" vs "the first").
- **Nit — R6:** first sentence restates its own heading verbatim ("Duplicate imports create no duplicate knowledge") — same fact twice.
- **Nit — R12 vs R1:** R12's regression test re-asserts R1's isolation scenario in different words.
- **Nit — R6, second sentence:** had to reread — how `ALLOW_DUPLICATE_FAILED_ONLY` "blocks retries of a submission without blocking a re-import after a cancel or failure" is asserted, not evident.
- **Nit — R9:** chained "Because … so … so …" reasoning in one sentence.
- **Nit — D2:** one ~90-word paragraph with nested parentheses; needs chunking.
- **Nit — D4:** "job/upload state is in-memory and purged" — reread required to find whose state is meant.
- **Nit — Rollout:** "one-step downgrade is not 'empty' for a multi-revision first schema" needed unpacking.
- **Major (multi-rule requirements):** R1 (isolation + not-found behavior + enforcement mechanism), R3 (provenance linkage + never-invent-precision), R6 (DB dedup + workflow-id dedup + API response semantics), R8 (cancellability + crash recovery), R10 (reachability + thin handlers + OpenAPI typing), R13 (no-GPU + offline fakes + service-backed split by markers), R14 (CI services + marker execution + ci_gate bookkeeping rule) — each bundles two or more independently testable rules.
