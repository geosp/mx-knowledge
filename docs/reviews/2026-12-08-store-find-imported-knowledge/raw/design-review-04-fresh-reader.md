# Design review round 4 · fresh reader · plan · 2026-12-08
Rev: HEAD 6b0a5056497409c89086b58c47aece11ed5e3ba5 (branch docs/store-find-imported-knowledge-plan)
Input: plan.md only (no other files, no project instructions). Report written verbatim from the reviewer's returned text (transcribed; save-report supports only the Claude Code transcript store). Final/confirming round.

## From the Summary

The plan builds the first end-to-end vertical slice of the knowledge engine: import text/Markdown through a REST API, store it durably in PostgreSQL with bytes in a pluggable S3-compatible object store (SeaweedFS by default), and retrieve it again via full-text search, orchestrated by Temporal workflows that pass only ids/refs. It does this now because it's the smallest build that proves the import → persist → retrieve loop and the durable-processing spine every later phase reuses, with no external providers and no generative LLM. The main risk is that this durable spine (Temporal + Postgres + object store) is the hardest thing to get right and everything else rests on it, so duplicate prevention, cancellation, and recovery are pinned as explicit acceptance criteria.

## From the whole plan

The plan creates the `mx_knowledge` package and stands up PostgreSQL (system of record with full-text-search generated columns), a content-addressed object-store Protocol (SeaweedFS + in-memory fake), and a FastAPI API over an application-service layer, with Temporal workflows (ids/refs only, history-size-guarded) driving ingestion activities. It defines a modality-independent data model — Knowledge base → Source → Knowledge item → ContentVersion → ContentChunk with source spans — with immutable, checksummed versions, per-base isolation enforced by a mandatory KB filter in the data-access layer, and effectively-once semantics built from unique keys and `INSERT … ON CONFLICT`. It's scoped deliberately: lexical search only (embeddings, taxonomy, provider integrations, deletion, and auth are explicitly later plans), no generative LLM, and no GPU needed for ordinary tests. The "why" is to build and independently test the crash/retry-safe ingestion spine and evidence-vs-derived data model first, de-risking all later plans.

## How the existing system works, per this plan

Per the plan, the existing system is essentially greenfield: repository setup and reference research are done, and this plan builds the first working slice (Rollout says "No data backfill (greenfield)"). What exists, per the plan, are governance artifacts and constraints: a governing spec (main-instructions.md), verified reference research, a decision log, CI infrastructure including a `ci-ok` gate and `ci_gate.py`'s required-job list, and reference systems whose patterns are copied or avoided (e.g., MixSearch's unweighted-RRF choice and its ADR-0001, MxWhisper's transcription-shaped table explicitly rejected). The "current behavior" of the components this plan introduces (Temporal, Postgres schema, SeaweedFS, the REST API) is being defined by this plan, not pre-existing.

## Summary vs plan

- **Major** — Summary: ingestion described as "the API service first stages the incoming bytes… then activities register the artifact." D3 sequences an `ingestion_job` row write *before* staging, and that ordering is load-bearing for R8's "never stranded in queued" criterion. The Summary's ordering omits the step the recovery requirement depends on.
- **Major** — Summary attributes staging to "the API service," while D3 says "An application service… stages the bytes with the API service's idempotent `put`." The Summary inherits this ambiguity (see "Parts that don't connect").
- **Nit** — Summary implies the only risk is the durable spine; the plan's Risks section lists four.
- Otherwise the Summary matches the plan.

## Sections I couldn't paraphrase

No findings — every section could be paraphrased, though several required rereading and a few hinge on notes.md sections not in this file.

## Unexplained project-specific terms

- **Major** — D2/D3, R5, R10: "API service" (the deployed FastAPI process) vs. "application service" (the code layer per D7) used as distinct agents but never distinguished; every staging sentence is ambiguous.
- **Minor** — Non-goals, R16, D7: "spec §2/§14/§20" cited as authority; "the spec" not identified in-body.
- **Minor** — D10: "MixSearch ADR-0001" rationale cited, never summarized.
- **Minor** — R14: "`ci_gate.py`'s required list" referenced with no description.
- **Minor** — Terms (Integration plan), D9: "advisory-fencing" never explained, yet named as why a deferral is safe.
- **Minor** — Non-goals, D10, Terms (Retrieval plan): "fusion seam" used without definition.
- **Minor** — Terms (ContentVersion), R4: "processing version" (distinct from content version) never defined.
- **Nit** — Terms (Source): "native references" undefined.
- **Nit** — Non-goals, Terms: "sweep" and "reconciliation" used without definition.
- **Nit** — What changes: "the CI license gate" assumed known.
- **Nit** — Rollout: "demos" never introduced.

## Parts that don't connect

- **Major** — D3 ("stages the bytes with the API service's idempotent `put`"), R5 ("The API service writes artifact bytes"), R10/D7 ("route handlers only call application services"): which component performs the staging `put` is never resolved; R10 forbids logic in handlers, so "the API service writes" reads wrong.
- **Major** — R16: "enforces… a maximum chunk count… before accepting bytes." A chunk count cannot be known before bytes are accepted and chunked; the validation's mechanism is unstated.
- **Minor** — R15: "Only chunks of items whose ingestion job is `ready` are searchable" — no mechanism given.
- **Minor** — R8 third bullet: the retry-after-failed-start behavior works only via notes.md#d3; as written, `ALLOW_DUPLICATE_FAILED_ONLY` after a failed workflow is asserted, not connected.
- **Minor** — D4 and D5 are mechanisms with no goal in this plan (providers are non-goals); they build nothing here.
- **Nit** — Open questions resolves a "fake OpenAI-compatible model server" that appears nowhere else.
- **Nit** — Terms (Ingestion job) names extract/normalize/chunk stages, but for directly supplied text/Markdown the plan never describes what extract/normalize do.

## Readability

- **Major** — Summary ¶2: the "Ingestion runs as durable Temporal workflows…" sentence runs ~70 words across three clauses; had to be reread.
- **Minor** — D3 ~85 words, four failure cases in one sentence.
- **Minor** — D2 ~70 words with two nested parentheses.
- **Minor** — R6: body repeats the requirement heading nearly verbatim.
- **Minor** — R7: "retried DB writes are idempotent — a … chunk uniqueness key" conflates a constraint with idempotency.
- **Minor** — Multi-rule requirements: R1, R16, R13, R14, R7.
- **Minor** — "the MCP consumption harness… builds none of them" three times (Non-goals, D4, Assumptions).
- **Nit** — "no separate indexing step" twice (Summary, R9).
- **Nit** — Summary ¶3 "Why now" ~40 words.
- **Nit** — R1 "threaded down to the repository" not made explicit.

END OF ROUND-4 FRESH-READER REPORT
