# Design review · round 1 · 2026-12-08

Three independent fresh read-only reviewers were run for the whole plan (fresh reader, codebase fit, zoom out). Reports saved below; the merged findings and resolutions are in `reviews.md`.

---

## Lens: fresh reader (read plan.md only)

**From the Summary (paraphrase):** Builds the first end-to-end slice of a knowledge engine — feed it text/Markdown, it stores bytes durably and records an indexed immutable version, returned over a REST API with full-text search and provenance, no external services or LLM. Now because it's the smallest thing that proves import→persist→retrieve and the durable-processing spine (Postgres + Temporal + object store). Main risk is that spine (no shared transaction between Postgres and the object store).

**From the whole plan (paraphrase):** New `mx_knowledge` package + Postgres (system of record, FTS, reserved pgvector), pluggable content-addressed blob store (SeaweedFS + fake), FastAPI over an application-service layer, ingestion as durable Temporal workflows passing only ids/refs with all I/O in activities. Separates evidence (Source→ContentVersion→ContentChunk spans) from later AI-derived enrichment; effectively-once via checksum dedup + idempotency keys. Integrations/semantic/taxonomy/QA/auth/UI are non-goals; builds adapter interface + fake MCP server only. Deferring those de-risks the phases on top.

**How the existing system works (per plan):** greenfield, no app yet; relies on external MCP providers (not idempotent, in-memory/purged); notes MxWhisper is tested against a real DB/live LLM (what this plan avoids).

### Findings
- [Major] Summary §2 — attributes persisting artifact/recording version/indexing to the *workflow*, but R7/D3 put all I/O in activities; obscures the split.
- [Major] Summary §1 "no external services" vs D4/Non-goals building the adapter interface + fake MCP server (boundary crossed).
- [Major] Summary "isolation … at the data-access layer" — body never establishes where isolation is enforced (R12 references a "KB filter" without defining it).
- [Blocker] R1/R12 + Summary — isolation is a headline criterion + required test whose wording assumes a "KB filter" never introduced; goal with no mechanism.
- [Major] R9 vs Terms — pipeline is defined as extract→normalize→index with no "enrichment" stage; R9's Given tests a nonexistent stage.
- [Major] R5 — "concurrent sweep" referenced but no sweep process introduced.
- [Major] D3 vs D9 (both under R6) — two overlapping duplicate-rejection stacks, relationship never explained.
- [Major] D4 — decision rests on external in-memory/purged state introduced only "per research".
- Terms used, unexplained: ScanScribe/Pandoc/MixSearch/MxWhisper (which does what); "the spec" §refs; "six reference repos"; RRF / k=60 / fusion strategy; "dynamic discovery"; "history-size guard"/size cap; MxWhisper "transcription-shaped single table"; "tombstone"; "MixSearch ADR-0001".
- Multi-rule requirements (Given tests only part): R3, R5, R7, R9, R10 (R10 spans versioning/typed models/OpenAPI/errors/status/pagination/bounded/thin handlers).
- Readability: R5 "held across the upload" ambiguous; D4 packs three mechanisms + two terms in one line; Summary/Why/R10/D2 sentences >40 words; "providers are not idempotent" duplicated (Terms + R6); isolation stated 3× (Summary/R1/R12).

## Lens: codebase fit (greenfield; read plan + phases + notes + AGENTS/CLAUDE + spec + reference-research)

Repository is greenfield (only scaffold). All named paths/tables/endpoints are created by a task **except** the fake MCP server. No reuse conflicts (greenfield). Honors AGENTS.md hard constraints and reference-research cross-cutting decisions (RRF reuse, MxWhisper defect-avoidance, PraxisMesh spine, pandoc-can't-read-PDF, effectively-once).

### Findings
- [Major F1] D4 / What-changes / Impact promise "this plan builds the adapter interface + a fake MCP server", but **no task builds them** (Ph01 5.1 builds in-process provider fakes; Ph02 1.1 routes non-text to reserved adapters). Decision with no task; unscheduled artifact.
- [Major F2] `delivers` vs task citations: Ph01 3.3 cites R12 but R12 is in Phase 03's delivers; Ph02 2.2 cites R3 but R3 is in Phase 03's delivers. Ph01 3.3's isolation test runs before chunks/search exist → really the R1 data-access test.
- [Major F3] Phases-table counts wrong: actual Ph01=13, Ph02=9, Ph03=7; table says 11/9/8.
- [Nit N1] R9 enrichment-dimension vacuous this plan.
- [Nit N2] No task reserves "never log/expose capability-URL & provider-credential secrets" (ref-research #3, spec §21) — defer explicitly to the adapter plan.
- [Nit N3] SeaweedFS default + fastmcp.Client ≥4.1.3 are ADR candidates at close.
- [Nit N4] KnowledgeBase language-preference field / default FTS language not listed in Ph01 2.1.
- [Nit N5] Spec-proposed `POST /v1/ingestions/{id}/retry` absent from Ph03 1.2 (acceptable per spec §14; deferred).

## Lens: zoom out (read plan + phases + notes + spec + reference-research)

Right root risk (durable spine as acceptance criteria); deferring semantic/taxonomy/integrations is the correct first cut; directory set correctly trimmed. No Blockers (greenfield text-only, no reprocess/provider path yet → these are speculative-schema/leakage risks, not corruption).

### Findings
- [Major M1] Reserved-but-unused `Embedding` table (+ pgvector) ships untested; provenance is recorded at write time (retrieval plan), so a table now changes nothing. spec §26: no empty abstractions. Fix: create Embedding table in the retrieval plan alongside its first writer.
- [Major M2] Retriever/fusion interface with a stub fusion and no second retriever; callers are being written in this same plan, so "without reshaping callers" is fictional. Fix: implement lexical as a concrete ranked service; introduce the seam in the retrieval plan.
- [Major M3] MCP adapter interface + fake MCP server + unused provider fakes have no consumer this slice (R11 builds no inference client); speculative scaffolding. Fix: keep only the in-memory object-store fake + SeaweedFS contract suite (used by R5); defer MCP client seam + fake MCP server + unused provider fakes to the integration plan.
- [Major M4] Content-version dedup key under-specified; must name keys so R6 (dedup) and R4 (new version on reprocess) can't collide: artifact by content checksum; content_version by `(knowledge_item_id, normalized_checksum, processing_version/config_hash)`.
- [Major M5] Row lock held across the object-store upload + activity timeout is unspecified/untested: pair with `heartbeat_timeout` + Postgres `lock_timeout`/`statement_timeout` to reclaim an abandoned execution's lock; add a timeout-mid-upload-with-live-original failure-injection case; note the DB-pool implication.
- [Nit N1] R7 "all I/O in activities" vs d3 "uploaded before the workflow starts" — state the sanctioned exception.
- [Nit N2] Pre-workflow upload + failed workflow start leaves an orphan artifact row that reconcile never collects — register the artifact inside the first activity, or add an unreferenced-artifact sweep.
- [Nit N3] FTS needs a named deterministic tiebreaker (`content_chunk.id`), not just "stably ordered".
- [Nit N4] Reconcile's full bucket listing is O(all objects) — specify batching/cursor and cadence.
- [Nit N5] Rollout omits phase build order; "downgrade -1 ≠ empty" — say downgrade-to-base for full undo.
- [Nit N6] R2/R4 "after reprocessing" is proven only at the persistence layer this plan — scope the note so R4 isn't read end-to-end.
