# Reviews · Store and find imported knowledge

## 2026-12-08 · design-review · plan · round 1 · passed (after fixes)
Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅ (reports: docs/reviews/2026-12-08-store-find-imported-knowledge/raw/design-review-01-lenses.md)

Merged findings (fresh reader = FR, codebase fit = CF, zoom out = ZO):

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| D-R1 | Major | FR | Summary attributes persist/recording/indexing to the workflow, not activities | fixed: Summary para 2 |
| D-R2 | Major | FR,CF | isolation mechanism ("KB filter") asserted but never defined | fixed: R1 defines mandatory KB context; Terms; Phase 01 2.3 |
| D-R3 | Blocker | FR | R1/R12 goal with no mechanism | fixed: R1 mechanism + Phase 01 2.3 (R12 stays retrieval-time, Phase 03) |
| D-R4 | Major | FR,CF,ZO | reserved Embedding table, fusion stub, MCP harness + provider fakes are empty abstractions; no task builds D4's fake MCP server | fixed: Embedding→retrieval plan (D1/d1); fusion seam deferred (D10/Ph03 2.2); MCP harness + provider fakes deferred to integration plan (D4/Non-goals/Ph01 5.1/d8); only the in-memory object-store fake stays |
| D-R5 | Major | FR,CF | R9 tests an enrichment stage this plan has none of | fixed: R9 reworded to observable ingestion stages |
| D-R6 | Major | FR | R5 references an undefined "sweep" | fixed: Terms (sweep, tombstone) |
| D-R7 | Major | FR | D3 vs D9 duplicate-rejection relationship unexplained | fixed: R6 clause (submission-rejection vs knowledge-dedup/fencing) |
| D-R8 | Major | ZO | content_version unique key ambiguous (R6 dedup vs R4 new version) | fixed: named keys in notes d9 + Phase 01 2.1 |
| D-R9 | Major | ZO | lock held across upload vs activity timeout unspecified/untested | fixed: R5 2nd scenario + Risk + notes d2 + Phase 02 3.3 |
| D-R10 | Major | CF | `delivers`↔task citations wrong (Ph01 3.3 R12; Ph02 R3) | fixed: Ph01 3.3→R1; R3 added to Ph02.delivers |
| D-R11 | Major | CF | Phases-table task counts wrong (11/9/8) | fixed: table 13/9/7 |
| D-R12 | Major | FR | many terms undefined | fixed: Terms (services, RRF, sweep, tombstone); Links gists |
| D-R13 | Major | FR | R3/R5/R7/R10 hold >1 rule | fixed R9, R10; accepted R3/R5/R7 (each Given tests its primary rule; splitting harms readability) |
| D-R14 | Nit | CF | capability-URL/credential secret handling has no task | accepted: this slice fetches no external URLs; rule carried in reference-research.md for the adapter plan |
| D-R15 | Nit | CF | KB language field not listed | fixed: Phase 01 2.1 language-preference field |
| D-R16 | Nit | ZO | pre-workflow upload contradicts "all I/O in activities" + orphan row | fixed: register artifact inside first activity (notes d2/d3) |
| D-R17 | Nit | ZO | FTS ordering needs a deterministic tiebreaker | fixed: Phase 03 2.1 (content_chunk.id) |
| D-R18 | Nit | ZO | reconcile bucket listing unbounded | fixed: notes d2 (keyset pagination + cadence) |
| D-R19 | Nit | ZO | rollout omits build order; downgrade semantics | fixed: Rollout (build order; `downgrade base`) |
| D-R20 | Nit | CF,ZO | retry endpoint absent; R2/R4 reprocess proven only at persistence layer | accepted: both deferred (spec §14 optional; reprocess workflow is a later plan), noted |

All Majors and the one Blocker fixed in-plan; accepted items carry a reason. design_review.status set to `passed` on the plan and all three phases. Round 2 with fresh reviewers for the fixed lenses is offered on request; recommended given the spine is foundational. **Superseded by round 2 below.**

## 2026-12-08 · design-review · plan · round 2 · changes-requested
Run by the owner (independent, fresh contexts). Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅ (reports: docs/reviews/2026-12-08-store-find-imported-knowledge/raw/design-review-02-{fresh-reader,codebase-fit,zoom-out}.md). Round 2 reopened round 1's `passed` (a Blocker + Majors, several introduced by round-1 fixes) and set `design_review` back to changes-requested.

| ID | Sev | Lens | Finding (short) | Proposed resolution |
| --- | --- | --- | --- | --- |
| R2-B1 | Blocker | CF,ZO | In-band request bytes have no home between the HTTP request and the first activity (round-1 fix D-R16 removed the pre-workflow upload but left no staging) | **fix (owner-confirm):** API-side application service does an idempotent content-addressed `put` (returns `sha256/<hex>`, no DB row), passes that ref to the workflow; first activity registers the artifact row. A failed start leaves only an unreferenced blob (never an orphan row). State it in D3/notes d3/Phase 02. |
| R2-M1 | Major | CF,ZO | Lock-reclaim (statement_timeout/lock_timeout + heartbeat) does **not** release an idle-in-transaction row lock; a blocked upload never beats its heartbeat timeout | **fix:** adopt R2-M2 — do not hold a transaction across the upload at all (removes this problem entirely). |
| R2-M2 | Major | ZO,CF | Tombstone/sweep/reconcile-command + `idempotency_keys`/advisory-fencing have no consumer in this slice (no DELETE, no providers) — round-1 added machinery with no goal | **fix (owner-confirm, simplification):** R5 → artifact row `pending→present` + idempotent content-addressed put; retry re-puts. Defer tombstone/sweep/reconcile and idempotency_keys/fencing to the deletion / integration plans. Shrinks D2/D3/D9. |
| R2-M3 | Major | CF,ZO | artifact unique on global checksum breaks R1 (same bytes in two KBs → cross-KB `ON CONFLICT RETURNING` leak); no key guarantees "one item" | **fix:** artifact key `(knowledge_base_id, checksum)`; note the bucket key `sha256/<hex>` is shared so any future delete counts cross-KB refs; add `source(knowledge_base_id, artifact_id)` → one item; state duplicate API response. |
| R2-M4 | Major | ZO | workflow-id derivation, reuse policy, duplicate API response, post-cancel state of committed rows all undefined; content-derived id + REJECT_DUPLICATE would block re-import after cancel/fail | **fix:** define workflow-id (client idempotency key), `ALLOW_DUPLICATE_FAILED_ONLY`, `POST /v1/ingestions` → 200/202 existing job on dup, and keep-cancelled state = stored-but-not-ready (compensation deferred with the delete plan). |
| R2-M5 | Major | FR,CF,ZO | Three inconsistent state vocabularies; "stored-but-not-indexed" is in none; state owner is item vs job; a generated `tsvector` means there is no separate index step | **fix:** one vocabulary on IngestionJob (queued → processing → ready/failed/cancelled); tsvector as a generated column (index with the row) so "stored-but-not-indexed" is dropped; rewrite R9/Terms/Phase 02 1.2 to match. |
| R2-M6 | Major | CF,ZO | CI can't run the planned tests (no Postgres/SeaweedFS services; Temporal test-server downloads a binary ⇒ "no network" false); no task edits `ci.yml`; new job would need `REQUIRED_JOBS`/`ci_gate.py`+`test_ci_gate.py` updates | **fix:** add a Phase 01 task to add CI service containers + a unit-vs-integration pytest marker split + a pinned/cached Temporal test-server; reword R13 (offline unit tests need no network; integration tests use managed services). |
| R2-M7 | Major | CF,FR | "What changes" and Impact still say pgvector/embeddings reserved — contradicts D1/Assumptions/Phase 01 1.3 (deferred) | **fix:** update those two lines to match (deferred to retrieval plan). |
| R2-M8 | Major | CF | Gate not valid: round-1 report in the wrong dir and reviews recorded no commit (rule: review a committed revision, raw reports under `docs/reviews/<plan>/raw/`) | **fixed (process):** round-1 report relocated; round-2 logged here; plan must be committed via its PR before the gate can pass. |
| R2-N | Nit | all | FTS regconfig can't read the KB row (copy onto chunk or trigger; KB-language change ⇒ reindex, no task); Phase 01 1.3 FTS migration before tables exist (merge into 2.2); "non-KB-scoped" wording inverted; inference settings must be optional (R11); demos belong in `docs/demos/<date>-<slug>/README.md` record not a bare script; psycopg is LGPL-3 (fails the license gate) → use asyncpg (Apache-2.0), boto3 needs mypy overrides; `notes.md#dN` anchors wrong; flat routes don't say how KB context is carried; no request size limit / chunking params (chunk size+overlap feed config_hash); policy-in-activity premature (use constants until a 2nd workflow); R13 provider-fake wording | **fix** the load-bearing ones (regconfig, 1.3→2.2, asyncpg/license, optional-inference, demos format, KB-context transport, request-size); **accept** the rest as writing polish for implementation. |

Triage: adopt the round-2 simplification (R2-M1/M2 fold together and shrink the plan — same reasoning that trimmed the fakes/MCP harness). No finding contested. Fixes applied on owner confirmation of the two design calls (B1 staging; M2 defer-the-machinery).


## 2026-12-08 · design-review · plan · round 2 · changes-requested
Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅ (all three lenses at the owner's request)
Revision: HEAD `b9e5011`, but the plan folder is **uncommitted** (`?? docs/plans/2026-12-08-store-find-imported-knowledge/`), so under docs/reviews/README.md gate rule 2 this round (and round 1) is an informal review, not gate evidence.
Raw reports (saved by `save-report`): `docs/reviews/2026-12-08-store-find-imported-knowledge/raw/design-review-02-{fresh-reader,codebase-fit,zoom-out}.md`.

Lenses: FR = fresh reader, CF = codebase fit, ZO = zoom out. "Reopens" = a round-1 fix that didn't hold.

| ID | Sev | Lens | Place | Finding | Resolution |
| --- | --- | --- | --- | --- | --- |
| DR2-01 | Blocker | CF,ZO | notes d3; D3; R7; Ph02 2.1/2.2; Ph03 1.2 | In-band text has nowhere to live between the HTTP request and the first activity (reopens D-R16) | open |
| DR2-02 | Major | CF,ZO | notes d2; R5 2nd Given; Risks; Ph02 3.3 | Lock reclaim doesn't work: `lock_timeout`/`statement_timeout` don't end an idle-in-transaction holder; heartbeat timeout doesn't stop a blocked upload (reopens D-R9) | open |
| DR2-03 | Major | CF,ZO,FR | R5; Risks; notes d2, d9; Ph01 4.3; Ph02 3.2 | Sweep, tombstones, reconcile command, `idempotency_keys` and fencing have no task or no consumer (nothing deletes; no external side effects) (reopens D-R6) | open |
| DR2-04 | Major | CF,ZO | notes d9; Ph01 2.1; R1; R6 | `artifact` unique on checksum alone breaks KB isolation; no unique key gives "one knowledge item" | open |
| DR2-05 | Major | CF,ZO,FR | D3; R6; R8; notes d3; Ph02 2.3, 3.1; Ph03 1.2 | Workflow id, reuse policy, API duplicate response and post-cancel state undefined; `REJECT_DUPLICATE` blocks re-import after cancel/fail; R8 has no cancel scenario | open |
| DR2-06 | Major | CF,ZO,FR | R13; D8; Risks; Ph01 3.1/3.3/4.2/5.1 | CI `tests` job has no Postgres/SeaweedFS; no task adds them or a marker split; Temporal test server download vs "no network"; R13/D8 still require provider fakes the Assumptions defer | open |
| DR2-07 | Major | CF,FR | What changes; Impact vs D1/Assumptions | Line 30 still ships pgvector + embeddings table, contradicting D1 (reopens D-R4) | open |
| DR2-08 | Major | CF,ZO,FR | R9; Terms; Ph02 1.2 | Three different state vocabularies; "stored-but-not-indexed" in none; state owner item vs job; generated tsvector makes the state impossible (reopens D-R5) | open |
| DR2-09 | Major | CF | Ph02 1.2, 2.3, 3.2 | Phase 02 tables (ingestion job, submission row, idempotency/fencing) have no migration task | open |
| DR2-10 | Major | CF | front matter; reviews.md | Rounds 1–2 not gate evidence: plan uncommitted, no HEAD recorded, round-1 reports re-typed into one file outside `docs/reviews/<plan>/raw/` | open |
| DR2-11 | Major | FR | Summary; R5; D3; D9 | Hardest mechanisms ("lock", workflow-id policy, "no newer attempt") named in the plan but explained only in notes.md | open |
| DR2-12 | Major | FR | D4; D5; R6 rationale | Provider adapter/selection decisions have no goal or task in this slice | open |
| DR2-13 | Major | FR | Phases | No requirement→phase mapping in plan.md | open |
| DR2-14 | Nit | CF,ZO | Ph01 1.3 vs 2.1/2.2 | FTS migration precedes the tables it indexes; fold into 2.2 | open |
| DR2-15 | Nit | CF | notes d1; Ph01 2.1 | Per-KB FTS language: regconfig must live on the chunk; language change needs reindex | open |
| DR2-16 | Nit | CF,ZO | Ph01 Rollout vs plan Rollout | Undo contradicts ("prior revision" vs `downgrade base`); volumes not mentioned (reopens D-R19 in part) | open |
| DR2-17 | Nit | CF | Ph01 2.1 | "each non-KB-scoped entity carries `knowledge_base_id`" is inverted | open |
| DR2-18 | Nit | CF,FR | Ph01 1.1; R11 | Inference settings must be optional or R11 breaks; R11 test proves little | open |
| DR2-19 | Nit | CF | Ph03 3.1/3.2 | Demo script doesn't follow docs/demos/README.md record format | open |
| DR2-20 | Nit | CF | Ph01 1.1/1.2 | Drivers unnamed; psycopg (LGPL-3.0) fails the CI license allowlist, asyncpg passes; boto3 needs stubs under mypy strict | open |
| DR2-21 | Nit | CF | plan.md links | `notes.md#d1`… anchors don't resolve | open |
| DR2-22 | Nit | CF | Ph03 delivers | Ph03 1.3 tests R1 but `delivers` omits R1 | open |
| DR2-23 | Nit | CF | Ph03 1.2; R1 | How flat routes carry the KB context (path/query/header) is unstated | open |
| DR2-24 | Nit | ZO | What changes; D7 | No package named for application services; ingestion/workflows/activities split undefined | open |
| DR2-25 | Nit | ZO | Ph02; Ph03 1.2 | No request size limit; chunk size/overlap unspecified and not in `config_hash` | open |
| DR2-26 | Nit | ZO | notes d3 | Policy-resolved-in-an-activity is overkill for one workflow; use code constants | open |
| DR2-27 | Nit | FR | Terms | Undefined: "expired", error format, history cap value, "pin the server tag", spec §refs, "eight phases", "owner", processing configuration | open |
| DR2-28 | Nit | FR | Summary | Omits chunks/spans; step list differs from Terms/R9 | open |
| DR2-29 | Nit | FR | Summary; Why; D2; D3; D4; Rollout | Sentences >40 words; isolation/tombstone/"no fakes" stated 3–4× | open |
| DR2-30 | Nit | FR | What changes vs Impact | "chunks" API listed, no chunks route in Impact | open |
| DR2-31 | Nit | FR | R3 | "native unit when the provider supplied one" unclear for text | open |
| DR2-32 | Nit | FR | Terms RRF; D10 | Term defined for an unbuilt component | open |
| DR2-33 | Nit | FR | Links vs Decision log | Which decision log is authoritative is unstated | open |
| DR2-34 | Nit | FR | R10 | Still holds several rules (D-R13 fix partial) | open |

## 2026-12-08 · fix · plan · post-round-2 reconciliation (coordinator, not a review)
`plan-tool next` reported one structure error and the phase/notes text still carried the pre-round-2 design that `plan.md` had already been corrected away from. This entry records the mechanical + consistency fixes applied to clear the error and reconcile the whole folder; design review stays `changes-requested` pending a confirming round 3.

Structure error fixed: `R13b` (CI) renumbered to a valid `R14`, lexical search shifted `R14`→`R15`; Ph03 `delivers`/body refs updated; R14 given a delivering task (below). `check` now reports 0 errors / 0 warnings.

Round-2 findings now fixed in the plan (mapping uses the DR2 IDs; the earlier `R2-*` block is the same round at coarser granularity):

| ID | Where fixed |
| --- | --- |
| DR2-01 / R2-B1 | already in plan.md R5/D3/notes d2–d3 (API idempotent `put` → ref → first activity registers artifact); no orphan row |
| DR2-02 / R2-M1 | Ph02 3.2 rewritten — the lock-reclaim failure scenario is gone because no transaction/lock is held across the upload |
| DR2-03 / R2-M2 | Ph01 4.3 rewritten to convergent `pending→present` (no tombstone/sweep/reconcile); Ph02 3.2 (`idempotency_keys`+fencing) removed; notes d9 restates the two-constraint + Temporal-id spine and defers the fencing machinery to the integration plan |
| DR2-04 | notes d9 + Ph02 2.3: `artifact` unique `(knowledge_base_id, checksum)`, `source` `(knowledge_base_id, artifact_id)` → one item; cross-base shared object key noted as a delete-plan concern |
| DR2-05 / R2-M4 | Ph02 2.3 + R6: workflow id = caller idempotency key, `ALLOW_DUPLICATE_FAILED_ONLY`, duplicate `POST` returns the existing job (200/202) |
| DR2-06 / R2-M6 | new Ph01 5.2 adds CI service containers + unit-vs-integration marker split + pinned/cached Temporal test-server + `ci_gate.py`/`test_ci_gate.py`; R14 delivered by Phase 01 |
| DR2-07 / R2-M7 | "What changes" line 30 already says pgvector/embeddings deferred (round-2 had applied it) |
| DR2-08 / R2-M5 | one vocabulary on the ingestion job (queued→processing→ready / failed/cancelled); generated `tsvector` ⇒ no separate index step, no stored-but-unindexed state; Terms "Ingestion job", Ph02 1.2/2.2 rewritten to match |
| DR2-09 | new Ph02 1.3 Alembic migration for the `ingestion_job` table (state + caller idempotency key) |
| DR2-16 | Ph01 Rollout aligned to plan Rollout (`alembic downgrade base`) |

Readability warnings cleared by moving each secondary fact to its single home: reprocess/retry deferral → Non-goals (R4); R5 never-deletes/no-lock (already in Non-goals + Terms "Delete path (deferred)" + D2) removed from R5; R6 cross-base-key/why-providers-not-idempotent → notes d9; R9 forward-looking "later stages reuse" cut. Writing-only nits (DR2-11, 14, 17–23, 24–34) stay deferred to implementation per the round-2 triage.

Not yet resolved (process gate, needs the engineer): DR2-10 — the plan folder and these review reports are **uncommitted**, so rounds 1–2 are informal, not gate evidence (docs/reviews/README.md gate rule 2). The plan must reach `main` via its PR before the design-review gate can pass. A confirming round-3 design review (fresh lenses) is the next lifecycle step.

## 2026-12-08 · design-review · plan · round 3 · changes-requested
Run by the coordinator against a **committed** revision: HEAD `dacfaf2c123ddc15e5dc06978bb8f54b28f78324` (branch `docs/store-find-imported-knowledge-plan`), so this round is gate evidence under docs/reviews/README.md rule 2. Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅ (reports: docs/reviews/2026-12-08-store-find-imported-knowledge/raw/design-review-03-{fresh-reader,codebase-fit,zoom-out}.md). Structure check: 0 errors / 0 warnings (no structure findings). Lens codes FR/CF/ZO.

| ID | Sev | Lens | Place | Finding | Resolution |
| --- | --- | --- | --- | --- | --- |
| R3-M1 | Major | CF | plan.md Phases table | Phase 01 count says 0/13 but the phase has 14 tasks (new 5.2 added without bumping) | fixed: Phases table → 0/14 (and Ph02 → 0/10 after M2's new task) |
| R3-M2 | Major | CF | Ph02 2.3/3.2; Ph01/Ph02 delivers | Ph02's duplicate-POST and "fails after the API put" verifies use the `/v1/ingestions` route + API-side put that only ship in Ph03; R5's API-half is delivered by Ph01, which has no API/workflow | fixed: new Ph02 2.4 stage-and-start application service (job row + put + start) that 2.3/3.2 test directly; Ph03 1.2 re-verifies the HTTP POST end-to-end and R5 added to Ph03 delivers |
| R3-M3 | Major | CF | Ph01 DB tasks; What changes/Impact | DB driver never named; psycopg is LGPL-3.0 and fails the CI `licenses` allowlist (asyncpg Apache-2.0 passes); boto3 needs a mypy override — a round-2 "fix the load-bearing ones" item under-applied | fixed: asyncpg named in Ph01 2.1 + What-changes; boto3 mypy override in Ph01 4.2 |
| R3-M4 | Major | ZO | R5/R6 + Ph02 1.3 | `ingestion_job` row lifecycle vs the Temporal start is unspecified (who writes it, order vs put/start); a start that fails after the row commits strands a `queued` job; the caller idempotency key is only indexed, not UNIQUE | fixed: D3 + notes d3 + Ph02 2.4 state write order and start-fail→`failed`; Ph02 1.3 makes the key UNIQUE (`INSERT … ON CONFLICT`); R8 gains the stranded-`queued` scenario |
| R3-M5 | Major | ZO | R7 + notes d9 + Ph02 2.2 | Retried chunk writes have no idempotency key / transaction boundary (reproduces the MxWhisper "non-idempotent chunking retry" defect the research flagged); the forced-duplicate-execution injection is named in notes but no task Verify runs it | fixed: `content_chunk` unique `(content_version_id, start_offset)` in notes d9 + D9 + Ph01 2.1; Ph02 2.2 one-transaction + forced-duplicate-execution Verify; R7 gains the duplicate-chunk scenario |
| R3-M6 | Major | ZO | POST /v1/ingestions (R10/Ph03 1.2) | No request-size / content-type limit, though spec §20 makes upload/input/content-type validation mandatory and round-2 committed to this fix — an unbounded-bytes path to exhaustion ("KB limits" is the only, unverified candidate) | fixed: new R16 (bounded + validated input, 413/415); Ph01 1.1 ingestion-limit settings with verify; Ph03 1.2 enforces and contract-tests them |
| R3-M7 | Major | FR | Summary ¶2 | Summary still says artifact persist + "indexing the text … happens in activities"; mislocates the byte write (API-side put) and implies an indexing activity R9's generated-tsvector removed | fixed: Summary ¶2 reworded (API stages bytes; generated `tsvector`; no separate indexing step) |
| R3-M8 | Major | FR | Links | `notes.md` is load-bearing (Summary + D1/D2/D3/D8/D9 cite it) but never appears in Links | fixed: `notes.md` added to Links with a one-line gist |
| R3-M9 | Major | FR | Non-goals/D1/D3/D4/D9/D10 | Later plans ("retrieval/integration/deletion plan") are cited by name with no one-line gist (writing.md rule 5) | fixed: Terms gained Retrieval/Integration/Deletion plan gists |
| R3-M10 | Major | FR,ZO | D2 vs Terms "Delete path (deferred)" | D2 ships `delete`/`list_objects` with contract suites though nothing deletes this slice — the same consumerless reasoning D9/D10 use to drop machinery — and a cross-base-keyed `delete` is unsafe while `sha256/<hex>` keys are shared | fixed: D2 + Ph01 4.1/4.2 keep `delete`/`list_objects` on the Protocol for interface completeness but ship untested; the contract suite exercises `put/get/stat` only (deletion plan owns cross-base semantics) |
| R3-M11 | Major | FR | R9 vs R15 | Nothing states that lexical search excludes chunks of not-ready/partially-ingested items (R15 says "indexed content" with no ready-only qualifier) | fixed: R15 restricted to `ready` items with a not-ready no-hit scenario; Ph03 2.1 enforces it |
| R3-N1 | Nit | FR | Summary | "no external services" overbroad (Temporal/SeaweedFS are services); should read "no external provider services" | fixed: Summary now "no external provider services" |
| R3-N2 | Nit | FR | Summary vs R8 | Summary omits R8's "committed rows stay stored-but-not-ready, no compensation" | accepted: Summary is intentionally brief; R8 carries the compensation rule |
| R3-N3 | Nit | FR | Links/R8 | Impact API list omits `/cancel` (present in Ph03 1.2) | fixed: Impact now lists `/v1/ingestions/{id}/cancel` |
| R3-N4 | Nit | FR | Non-goals/D10/D8/Links | Unexplained terms: `spec §refs`, MixSearch ADR-0001, "processing version/config", tombstone/sweep/reconcile, RRF, "reference services" vs "six reference repos" | accepted: external refs carry gists in Links/reference-research; remaining gloss is implementation polish |
| R3-N5 | Nit | FR | R5/R6/R9/D2/D4/Rollout | Readability: 40–90-word sentences, R6 heading restated, "asserted not evident" ALLOW_DUPLICATE note, D2/D4 rereads | accepted: load-bearing spots (Summary, R4/R5/R6/R9 statements) already retightened; remaining prose polish deferred to implementation |
| R3-N6 | Nit | FR | R1/R3/R6/R8/R10/R13/R14 | Multi-rule requirements (R3/R5/R7/R10 previously accepted for readability) | accepted (readability, prior D-R13/DR2-34) |
| R3-N7 | Nit | FR | R12 | R12 re-asserts R1's isolation scenario | accepted: R12 is deliberately the *test* requirement (a distinct deliverable from the R1 rule) |
| R3-N8 | Nit | FR | Impact | `/health` `/ready` have no covering requirement | accepted: R10 (typed OpenAPI endpoints) covers their shape; liveness semantics are implementation detail |
| R3-N9 | Nit | CF | notes d3/d8 | PraxisMesh filenames `history_guard.py`/`blob_contract.py` are not in the evidence base (patterns are) | fixed: notes d3/d8 now cite the patterns (64 KiB cap, storage-contract) without unverified filenames |
| R3-N10 | Nit | CF | Ph03/Ph02 delivers/cites | Ph03 delivers omits R1 (1.3) and R11 (3.1); Ph02 1.1 cites R2 not in its delivers (DR2-22 family) | fixed: Ph03 delivers gained R1 (+R5,R16); Ph02 1.1 cite changed R2→R7 |
| R3-N11 | Nit | CF | Ph01 5.2 / pyproject | After the marker split, how default `uv run pytest` selects marker sets is unspecified (risk of the silent-skip R14 forbids) | fixed: Ph01 5.2 now states unit-by-default, CI `-m integration`, missing service ⇒ fail not skip |
| R3-N12 | Nit | CF | Ph01 1.3 | FTS migration still precedes the tables it indexes (DR2-14 reopen) | fixed: Ph01 1.3 is now an empty baseline; the `tsvector`/GIN setup moved into 2.2 with the chunk table |
| R3-N13 | Nit | CF | Ph03 3.1 | Demo path should follow `docs/demos/<date>-<slug>/README.md` records (DR2-19 reopen) | fixed: Ph03 3.1 now writes a dated `README.md` record per `docs/demos/README.md` |
| R3-N14 | Nit | ZO | Ph01 1.1 | "inference placeholders" settings group has zero consumers (R11 forbids the client) | fixed: Ph01 1.1 drops the placeholder group and states no inference settings are read this slice |
| R3-N15 | Nit | ZO | R6 | "existing job (200/202)" pins no single status; same key + different payload undefined | accepted: 200/202 is a range the handler picks; same-key-different-payload reuse returns the existing job and is an implementation detail — R6 stays at "returns the existing job" |

All Majors fixed in-plan (M1–M11); N1/N3/N9/N10/N11/N12/N13/N14 fixed; N2/N4/N5/N6/N7/N8/N15 accepted with reasons above. `plan-tool check`: 0 errors / 0 warnings; task counts (14/10/7) now match the table. **Recommended next step: a confirming round 4 with fresh reviewers** for the three lenses (Majors were fixed and some were real correctness gaps), per the design-review skill. No finding contested.

## 2026-12-08 · design-review · plan · round 4 · passed (after fixes)
Final/confirming round, run by the coordinator against a committed revision HEAD `6b0a5056497409c89086b58c47aece11ed5e3ba5` (branch `docs/store-find-imported-knowledge-plan`). Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅ (reports: docs/reviews/2026-12-08-store-find-imported-knowledge/raw/design-review-04-{fresh-reader,codebase-fit,zoom-out}.md). Structure check clean. All three lenses raised Majors (mostly newly-deepened lifecycle/correctness gaps + two buildability bugs); the owner directed "fix all Majors, then approve." Every Major is fixed below; `plan-tool check` is 0 errors / 0 warnings after the fixes, so the review is passed.

| ID | Sev | Lens | Place | Finding | Resolution |
| --- | --- | --- | --- | --- | --- |
| R4-M1 | Major | FR | Summary/D2/D3/R5/R10 | "API service" vs "application service" conflated for the staging put; R10 forbids handler logic | fixed: Terms defines "application service"; R5/D3/notes d2–d3/Ph01 4.3 attribute staging to the application service |
| R4-M2 | Major | FR | R16 | "max chunk count before accepting bytes" is impossible (count unknown pre-parse) | fixed: R16 — body-size + content-type checked before accept; chunk-count cap enforced during chunking (fails, no partial version) |
| R4-M3 | Major | FR | Summary ¶2 | ~70-word sentence; ordering omitted the job-row-first step R8 depends on | fixed: Summary ¶2 split + corrected to record the job then stage bytes |
| R4-M4 | Major | ZO | R8/R9 + Ph02 1.2/2.2 | No owner for workflow-side `processing`/`ready`/`cancelled`; no job↔item/version link to support them | fixed: R9/Ph02 1.2/2.2 assign transitions to the creating activity; `ingestion_job.knowledge_item_id` + `content_version.ingestion_job_id` links added (Ph02 1.3) |
| R4-M5 | Major | ZO | notes d3; Ph02 2.4 | "never stranded in `queued`" false under crash-before-start and ambiguous start-success | fixed: notes d3/D3/R8/Ph02 2.4/3.2 — same-key retry re-attempts a `queued`/`failed` start, `failed→processing` recovers an ambiguous launch; crash-before-start auto-reconcile explicitly deferred to an ops plan (no over-claim) |
| R4-M6 | Major | ZO | Ph02 1.3 / R1 / R6 | idempotency-key UNIQUE not KB-scoped → cross-base job leak via duplicate-POST `ON CONFLICT RETURNING` | fixed: UNIQUE on `(knowledge_base_id, idempotency_key)` (Ph02 1.3, D9, notes d9) |
| R4-M7 | Major | ZO | R15 vs Ph02 1.3 | ready-searchability predicate undefined/ambiguous (reprocessed versions; multi-job items) | fixed: readiness pinned to the version — `content_version.ingestion_job_id` + join; R15/Ph03 2.1 restricted to versions from a `ready` job |
| R4-M8 | Major | CF | Ph01 2.2 / R9 / notes d1 | generated `tsvector` column is unbuildable (`to_tsvector` STABLE ≠ IMMUTABLE) — contradicted notes d1 | fixed: `tsvector` is a plain column populated on insert / BEFORE INSERT trigger (Ph01 2.2, notes d1, R9) |
| R4-M9 | Major | CF | Ph01 1.2 | Compose api/worker services defined in Phase 01 but their code ships in Ph02/03 → not executable | fixed: Phase 01 Compose is infra-only; worker joins in Ph02 Rollout, API in Ph03 1.2 |
| R4-M10 | Major | CF | Ph03 delivers | R6/R8/R11 only verifiable in Phase 03 (their GWTs need the API/search) but Ph03 `delivers` omitted them | fixed: Ph03 `delivers` now includes R6, R8, R11 |
| R4-N1 | Nit | ZO/CF | D2/Ph01 4.1; notes d2 | consumerless untested `delete`/`list_objects`; `Expired` error has no producer | accepted (round-3 decision: Protocol keeps them for interface completeness, untested; `Expired` dropped from d2) |
| R4-N2 | Nit | CF | Ph01 4.2 | asyncpg ships no `py.typed` → mypy override needed too | fixed: 4.2 adds asyncpg override / dialect-string-only |
| R4-N3 | Nit | CF | Ph02 2.1 | history-cap check form unspecified (new CI job would trigger R14 ci_gate changes) | fixed: 2.1 pins a pytest guard in the existing `tests` job |
| R4-N4 | Nit | CF | What changes | pgvector in Compose image unused this slice | fixed: one-line justification (avoid later image/data swap) |
| R4-N5 | Nit | ZO | Ph02 2.4/notes d3 | caller key used as workflow id with no length validation | fixed: validate within Temporal's 1000-char workflow-id limit (Ph02 2.4, notes d3) |
| R4-N6 | Nit | FR | Terms/refs/D4-D5 | remaining undefined terms (spec §refs, MixSearch ADR-0001, fusion seam, advisory-fencing, "demos"); D4/D5 build nothing here | accepted: external refs have gists; D4/D5 are recorded decisions for the later plans (Non-goals say so); rest is implementation polish |

No Blockers; every Major fixed in-plan. `plan-tool check`: 0 errors / 0 warnings. design_review set to `passed` (round 4). This is the second re-round; per the skill no further fresh round is run — remaining open items are the accepted Nits above, deferred to implementation.

## 2026-12-08 · approved · plan (all phases)
`plan-tool gate approve` = PASS. Plan status → approved, all three phases approved (design_review passed r4). Next: `/impl-plan start 01`. The plan folder must still reach `main` via its PR before the merge/approval is on the default branch (docs/reviews/README.md gate rule 2).

## 2026-12-09 · impl-review · phase 01 · round 1 · changes-requested
Diff base: `6ebba7e6a1852c027bd5850d8f13372e03436925` → HEAD `f57eba91` (clean tree).
Reviewers (fresh-context read-only subagents): Contract ✅ · Failure/retry ✅ · Scope/composition ✅ (reports: docs/reviews/2026-12-08-store-find-imported-knowledge/raw/impl-review-01-{contract,failure-retry,scope-composition}.md).
Mechanical check: `plan-tool check` 0 errors / 0 warnings; 14/14 tasks ticked; every delivered requirement (R1,R2,R4,R5,R13,R14) has scenarios and enforcing code; no requirement in `delivers` is undefined in plan.md.
All three lenses independently confirmed the same two Majors (M1, M2); Scope added a third (M3). The KB-isolation mutation test, the live trigger/GIN probe, the both-backend contract suite, and the migration round-trip were verified live.

| ID | Sev | Lens | Concern | Finding (one line) | Proposed action | Resolution |
| --- | --- | --- | --- | --- | --- | --- |
| IM1 | Major | Contract/Failure/Scope | R5 / D9 / Task 4.3 | `register_artifact` is find-then-insert (no `ON CONFLICT`), so two concurrent same-bytes registrations make the loser raise `IntegrityError` instead of converging inline | Fix: write the pending artifact row with `INSERT … ON CONFLICT (knowledge_base_id, checksum) DO NOTHING` then re-select; add a concurrent-`gather` convergence test | fixed: `INSERT … ON CONFLICT … DO NOTHING` + scoped re-find (add `KnowledgeBaseUnitOfWork.execute_insert`); test `tests/test_artifact_registration_integration.py::test_concurrent_same_bytes_registration_converges` (verified red on the old find-then-insert, green on the fix) |
| IM2 | Major | Contract/Failure/Scope | R1 / Task 2.3 | The KB filter guards only the entity's own `knowledge_base_id`, not parent FK targets; a scoped write can link a row to another base's parent (demonstrated on live DB) | Fix: composite FKs `(knowledge_base_id, parent_id) → parent(knowledge_base_id, id)` on source/artifact, knowledge_item/source, content_version/knowledge_item, content_chunk/content_version (+ matching parent UNIQUE `(knowledge_base_id, id)`), and a cross-base-parent write test | fixed: composite FKs + parent `UNIQUE (knowledge_base_id, id)` in `models.py` and migration `0002` (edited in place, round-trip + `alembic check` clean; `env.py` now imports the models and `ContentChunk` declares its GIN index so the drift check is meaningful); test `tests/test_isolation_integration.py::test_kb_scope_refuses_cross_base_parent_reference` |
| IM3 | Major | Scope | D1 / R9 / Task 2.2 | The `tsvector` trigger is never exercised by a test; `search_vector` population and per-row `regconfig` are only metadata-checked, so a broken trigger ships green | Fix: integration test asserting an inserted chunk's `search_vector` is populated and matches `@@ plainto_tsquery`, across two regconfigs | fixed: `tests/test_search_vector_integration.py::test_tsvector_trigger_populates_search_vector_per_row_regconfig` (english+spanish per-row vectors; verified red when the trigger is dropped from the migration) |
| IN1 | Nit | Contract | R4 | "content version never mutated" has no DB guard; only the reprocess pattern is tested | contest/defer: no mutation code exists this slice; guard is a Phase 02 writer concern | accepted as follow-up: recorded as a `follow-up (Phase 02 writer, R4)` comment in `models.py::ContentVersion` |
| IN2 | Nit | Contract/Failure/Scope | Task 5.2 / R14 | task text still says "Temporal test-server" though deferred; deviation logged only in plan.md decision log | Fix: add the phase-file note + a project decision-log line | fixed: deferral note added to phase 01 task 5.2 and a dated line in `docs/decision-log.md` |
| IN3 | Nit | Contract | Task 1.2 | `temporalio/auto-setup:latest` is the only unpinned image in the dev stack | Fix: pin to a resolved digest/tag | fixed: pinned to the digest the stack resolved to (Server 1.29.1) in `docker-compose.yml`; stack re-verified healthy |
| IN4 | Nit | Contract | R1 | no repo test for "nonexistent base → empty, no leak" | Fix: one-line nonexistent-id test | fixed: `tests/test_isolation_integration.py::test_nonexistent_base_reads_are_empty_and_leak_nothing` |
| IN5 | Nit | Contract | R5 | no test injects a put/store failure to prove "no orphan artifact row" | Fix: failing-store test asserting zero artifact rows | fixed: `tests/test_artifact_registration_integration.py::test_put_failure_leaves_no_orphan_artifact_row` |
| IN6 | Nit | Contract | D2 | `ensure_bucket` leaks raw SDK errors; `CorruptError` only produced by the fake | Fix: route `ensure_bucket` through `_translate` (or note as test-only) | open (accepted nit): left as recorded; the `ensure_bucket` path is setup-only and out of Phase 01's tested `put/get/stat` surface |
| IN7 | Nit | Contract | Task 1.1 | `.env.example` comment says comma-separated for a JSON-array `list[str]` setting | Fix: correct the comment | fixed: comment corrected to "JSON array" in `.env.example` |
| IN8 | Nit | Contract | Task 2.1 | `ARTIFACT_STATUSES` constant unused; its test asserts it equals itself | Fix: use it in the constraint or drop the tautological test | fixed: the status CHECK constraint is now derived from `ARTIFACT_STATUSES`; the tautology replaced by `test_models.py::test_artifact_status_constraint_tracks_the_constant` |
| IN9 | Nit | Contract/Failure/Scope | Task 4.3 / D8 | test helpers `_provider`/`_make_kb`/`_sha` duplicated across integration files and reimplement `content_key` | Fix: move to `tests/conftest.py` | fixed: helpers moved to `tests/conftest.py` (`_sha` now via `BlobRef`); both integration files import them |
| IN10 | Nit | Contract/Scope | D1 / R9 | chunk `regconfig` not tied to KB `language`; trigger silently defaults to english | Fix: tie regconfig to base language in the Phase 02 writer; note in code | accepted as follow-up: recorded as a `follow-up (Phase 02 writer, d1)` comment on `ContentChunk.regconfig` |
| IN11 | Nit | Contract | Task 5.2 | `fresh_schema` runs `downgrade base` against whatever DB is configured (local footgun) | Fix: guard/skip when the target is not a test DB | open (accepted nit): left as recorded; during this work the footgun was hit (a mismatched dev schema failed the fixture's downgrade), reinforcing the need for the Phase 02-era guard |
| IN12 | Nit | Failure | D2 / R16 | register puts the bytes itself; D3/d2 split put (service) from row (activity) | defer: Phase 02 reorganizes; record as a follow-up note | accepted as follow-up: recorded as a `follow-up (Phase 02, D3/d2)` comment in `artifact_registration.py` |

Status: round-1 fixes applied. All three Majors fixed (IM1/IM2/IM3, each with a test that is red on the old code); cheap Nits IN2–IN5, IN7–IN9 fixed; IN1/IN10/IN12 recorded as Phase 02 follow-up comments; IN6 and IN11 left as accepted open Nits. Re-review round 2 run on `git diff 6ebba7e6a1852c027bd5850d8f13372e03436925..HEAD` (see below).

## 2026-12-09 · impl-review · phase 01 · round 2 · passed (after fixes)
Confirming round, run by the coordinator after the round-1 Majors were fixed. Diff base: `6ebba7e6a1852c027bd5850d8f13372e03436925` → HEAD `bffd8e8` (clean tree; all three Majors + round-1 nits already in). Mechanical check: `plan-tool check` 0 errors / 0 warnings. Reviewers (fresh-context read-only subagents): Contract ✅ · Failure/retry ✅ · Scope/composition ✅ (reports: docs/reviews/2026-12-08-store-find-imported-knowledge/raw/impl-review-02-{contract,failure-retry,scope-composition}.md).

Round-1 Majors IM1/IM2/IM3 were independently confirmed present-and-holding by all three lenses (not reopened). Two NEW Majors surfaced — the test the round-1 gate relied on, and the new write path the IM2 fix added — both fixed below and re-verified red-then-green. Per the impl-review skill, the round stops here (second round); remaining items are Nits accepted with reasons or recorded as open.

| ID | Sev | Lens | Concern | Finding (one line) | Resolution |
| --- | --- | --- | --- | --- | --- |
| R2-M1 | Major | Contract/Failure/Scope | R1 / D9 / Task 2.3 | `execute_insert` (the ON-CONFLICT write path the IM2 fix added) was an unscoped write — the one path that could commit a row into another base | fixed: `execute_insert` now refuses, before the session, any statement whose bound `knowledge_base_id` ≠ scope (`repository.py`); tests `test_execute_insert_refuses_a_statement_for_another_base` / `test_execute_insert_accepts_a_statement_in_scope` |
| R2-M2 | Major (failure) / Nit (scope) | Failure/Scope | R5 / D9 / Task 4.3 / IM1 | The concurrent-same-bytes test no longer forced the INSERT overlap (only its post-insert re-find was gated) and its comment was stale | fixed: test now gates `execute_insert` with a barrier so both `ON CONFLICT` inserts are in flight before either commits (block-then-skip actually runs) while still gating the first find (red on find-then-insert); comment corrected. Verified green 8/8 on the fix, red 8/8 pre-fix. |
| R2-N1 | Nit | Contract/Scope | IN8 / D2 | enforced DB status CHECK is the migration's hand-written copy, not the derived constant; only the model side is drift-guarded | accepted: comment corrected to state the migration is an intentional point-in-time snapshot to be updated with `alembic check`; migrations are self-contained by design |
| R2-N2 | Nit | Scope | R1 / IM2 / Task 2.3 | only two of the four composite-FK edges were exercised cross-base | fixed: `test_kb_scope_refuses_cross_base_parent_reference` now covers all four edges (adds knowledge_item→source, content_version→knowledge_item) |
| R2-N3 | Nit | Contract | R5 scenario 2 / IN12 | R5's "start fails after put → only an unreferenced blob" half isn't directly observable without the Phase-02 service/workflow split | accepted: held by code ordering (put outside any txn) + adjacent `test_put_failure_leaves_no_orphan_artifact_row`; full observation deferred to the Phase-02 service split (IN12 follow-up) |
| R2-N4 | Nit | Contract | R5 observability | register/converge/`stat`-confirm run only against the in-memory fake, not SeaweedFS | accepted: DB uniqueness (the real convergence risk) is real in the integration test; store half covered by the S3 contract suite. A S3-backed register run is a Phase-02-era integration addition. |
| R2-N5 | Nit | Failure | R5 / D2 | `stat` confirms existence only (return discarded); no test injects "put succeeded, died before insert" | accepted: sha256 addressing + S3 atomic single-object PUT make a partial-land impractical and the contract suite round-trips `get`; the put-first ordering guarantees the outcome. Follow-up Phase-02 test. |
| R2-N6 | Nit | Contract | R1 reuse | the seed-chain is built twice (`_seed_item` and the search-vector test's helper) | accepted: small intentional duplication (the second test needs two regconfig chunks on one version); a shared "seed-to-version" helper is an optional future tidy |
| R2-N7 | Nit | Contract | Task 1.1 | `SecretsError` fires on first use (`url()`/`validate_secrets()`), not at import | accepted: enforced and tested (`test_config.py`); only the timing differs from literal "fail-fast at load" |

Status: both new Majors fixed and re-verified (red on the old form, green on the fix); all reviewers completed; no Blocker or Major left open. R2-N1–R2-N7 accepted with reasons (IN6/IN11 remain accepted-open from round 1). `impl_review.status` → passed; phase status → impl-reviewed.

## 2026-12-09 · impl-review · phase 02 · round 1 · changes-requested
Diff base: `b684dc2353605beb05a67488e3a2a0d42900cffd` → review commit `b1ba49f56432f7f5323acedd51c84ab45d3cf193` (clean tree; full Phase 02). Mechanical check: `plan-tool check` 0 errors / 0 warnings; no unticked tasks; every delivered requirement (R3,R6,R7,R8,R9,R11) is defined in `plan.md` with scenarios. Reviewers (fresh-context read-only subagents, run one at a time): Contract ✅ (sandbox denied `git`; reviewed the reconstructed phase-02 surface) · Failure/retry ✅ · Scope/composition ✅. Raw reports: `docs/reviews/2026-12-08-store-find-imported-knowledge/raw/impl-review-02-{contract,failure-retry,scope-composition}-r1.md`.

All three lenses independently converged on the same root defect: **only the `processing → ready` flip is a guarded/conditional write; every other job-state transition (register's `queued → processing`, `_mark_failed`, `_mark_start_failed`, and `cancel_job`'s `→ cancelled`) is a plain ORM `UPDATE … WHERE id` with no state guard**, so a concurrent cancel/completion can clobber a terminal state in either direction. The Majors are concentrated in the concurrency/cancellation boundary the current tests never drive to a *committed* competing write.

| ID | Sev | Lens | Concern | Finding (one line) | Proposed action | Resolution |
| --- | --- | --- | --- | --- | --- | --- |
| P02-M1 | Major (spine-critical) | Contract/Failure/Scope | R8/R9/D3 | Only the ready-flip is conditional; `queued→processing`, `→failed`, and `cancel_job`'s `→cancelled` are unguarded `UPDATE WHERE id`, so a concurrent cancel/completion overwrites a terminal state (a committed `ready` can be reset to `cancelled`, hiding content via R15) | Fix: make every job-state write a compare-and-set (`UPDATE … WHERE id AND knowledge_base_id AND state IN (allowed)`) with a rowcount check; route register/failed/cancel through it | open |
| P02-M2 | Major | Contract/Scope | R6/D3/Task 2.4 | A same-key loser (`created=False`, still `queued`/`failed`) falls through to `put`+`start` and returns `started=True`; with different bytes it stores Y but the workflow ingests X, and the caller is told its submission started | Fix: only the row-insert winner proceeds to put-and-start; losers return the existing job with `started=False`; test with a `_NoopClient` asserting no second `put`/`start` | open |
| P02-M3 | Major | Failure/Scope | R6/R8/R15 | A version committed under a `cancelled` job is adopted verbatim by a later same-content import (`_ensure_version` never re-points `ingestion_job_id`), so a `ready` re-import stays permanently unsearchable | Fix: on conflict, re-point the version's `ingestion_job_id` to the now-ready job (or key readiness on item, not the creating job); integration test | open |
| P02-M4 | Major | Failure | R1/R6/D9 | The per-base idempotency key is used verbatim as the namespace-global Temporal workflow id, so the same key in two bases collides (false-start, or spurious `failed` under `ALLOW_DUPLICATE_FAILED_ONLY`) | Fix: namespace the workflow id by base (e.g. `{knowledge_base_id}:{key}`, within 1000 chars); cross-KB same-key test | open |
| P02-M5 | Major | Contract | R7/Task 1.1/D5 | The ingestion contract (`normalize_ingestion`/`provider_for_content_type`/`ensure_runnable`, `accepted_content_types`) has zero callers on the ingestion path; any/invalid content-type is accepted and ingested | Fix: `stage_and_start` normalizes/refuses via the contract at the edge before recording a job; refusal + accepted-type tests | open |
| P02-M6 | Major | Contract | R7/D3 | The activity `_guard` re-raises the original exception, whose asyncpg message interpolates bound chunk text, into workflow history; a deterministically-failing payload breaches the 64 KiB cap and puts request bytes in history | Fix: record a content-free failure type in history (raise a scrubbed `ApplicationError`); failing-run history-size + no-payload test | open |
| P02-M7 | Major | Contract/Scope | R7/D8 | No committed-history replay test (D8 and R7 "retried **or replayed**" promise one); non-determinism in `IngestionWorkflow.run` ships green | Fix: add a `temporalio.worker.Replayer` test over a captured history | open |
| P02-M8 | Major | Contract | R8/D3 | Ambiguous-start recovery is half-done: `_mark_start_failed` permits `processing→failed` and the create activity's ready flip ignores rowcount, so a fully-committed job can strand `failed`/`processing` with content present | Fix: assert the flip's rowcount (re-drive/raise on 0); tighten `_mark_start_failed` guard; lost-response test | open |
| P02-M9 | Major | Contract | R9 | Activity timeout/cancel delivers `CancelledError`, which `_guard` re-raises without marking `failed`, so the job stays `processing` forever after attempts exhaust | Fix: settle the job on terminal workflow failure (fail the job in the workflow's failure path or a non-cancel guard); time-skipping timeout test | open |
| P02-M10 | Major | Contract/Scope | R1 | The ready flip and a KB-language read use raw `session.execute/scalar`, bypassing the KB-filtered repository, and `execute_insert_returning_value` duplicates the scope guard and is untested | Fix: add a scoped `execute_update`, reuse a single scope-check helper, extend `test_repository_scoping.py` | open |
| P02-M11 | Major | Contract | R5/D2 | The production register path (service `put` + `register_artifact_from_ref`) is untested; the tested `register_artifact` wrapper is now dead code, so R5's "re-put/interrupt/no-orphan" scenarios run against a path product code never takes | Fix: make the activity path the tested one (interruption + one-shot store failure via `_register`); reuse or delete the wrapper | open |
| P02-M12 | Major | Contract/Scope | R14/R13 | Temporal tests download an **unpinned** ephemeral test-server; `plan.md`'s decision log, the phase task text and the `ci.yml` comment were not updated to the self-managed decision (AGENTS.md: reflect acceptance changes in records) | Fix: pin the test-server (cached image/`test_server_existing_path`) or amend R14/task text + `ci.yml` comment in the decision records | open |
| P02-M13 | Major | Contract | R3 | No test asserts text chunks carry no fabricated `native_unit`/`native_start`/`native_end` ("precision is never invented") | Fix: assert all three are NULL for every chunk after e2e ingest | open |
| P02-M14 | Major | Contract/Scope | R6/Task 2.3 | The one-item-per-source UNIQUE is never exercised concurrently; `test_models.py` unique-key/entity-count test not extended for the new key/FK/7th table | Fix: overlap test for `_ensure_item` + extend the metadata key test | open |
| P02-M15 | Major | Contract | R9 | The R9 "still-processing is observable" scenario is never read live (the `create_reached` seam exists but is unused for it) | Fix: after the seam, read and assert `processing`, then release | open |
| P02-M16 | Major | Contract | R8/Task 3.2 | Task 3.2 needs two activity-level failure-injection tests; the store is always the infallible fake and no test kills an activity mid-request at the activity boundary | Fix: activity-interruption test (seam after the pending commit) + a `stat`/`get` one-shot failure, asserting convergence | open |
| P02-M17 | Major | Scope | R16 | The chunk-count cap "job fails, no partial version committed" guarantee is tested only as a pure-function raise; no spine test drives an over-cap import to `failed` with zero committed version | Fix: spine over-cap test asserting `failed` + zero version/chunk rows | open |
| P02-N1 | Nit | Contract | R8 | `plan.md`/phase still say cancel is Temporal `WAIT_CANCELLATION_COMPLETED`; deviation recorded but contract text not amended | contest/amend wording | open |
| P02-N2 | Nit | Contract | R9 | `ingestion_job` state CHECK not tied to the machine by a test (the IN8 pattern was not extended) | Fix: add `ck_ingestion_job_state` to the tracks-the-constant test | open |
| P02-N3 | Nit | Contract | R11 | R11 "no inference client on this path" is proven by an AST scan of `contract.py` only | Fix: scan the service/activity/worker path | open |
| P02-N4 | Nit | Contract | D3 | 1000-char key boundary untested (only the empty key) | Fix: test 1000/1001 | open |
| P02-N5 | Nit | Contract/Scope | D3 | worker does not set `max_concurrent_activities` (notes.md#d3); Compose worker has no healthcheck | Fix: set it; add a healthcheck or note | open |
| P02-N6 | Nit | Contract | Task 2.2 | `config_hash` hardcodes the `"text-v1"` literal already defined as `PROCESSING_VERSION` | Fix: reference the constant | open |
| P02-N7 | Nit | Contract | R8 | `workflows/ingestion.py` docstring says cancellation is cooperative in activities — stale, contradicts the service-authoritative design | Fix: correct the docstring | open |
| P02-N8 | Nit | Contract | Task 2.1 | `chunking.py` docstring says whitespace-only yields no chunks; the test asserts chunks are produced — one is wrong | Fix: reconcile docstring vs test | open |
| P02-N9 | Nit | Contract | — | test-only asyncio seams sit on the production `IngestionActivities` | Fix: move to a test subclass | open |
| P02-N10 | Nit | Contract | — | two near-identical stub clients belong in `conftest.py` (IN9 precedent) | Fix: consolidate | open |
| P02-N11 | Nit | Contract | R6/Task 2.3 | `test_models.py` still says "six entities" and its unique-key test omits the new key/FK/7th table | Fix: update (overlaps P02-M14) | open |
| P02-N12 | Nit | Contract | Task 2.2 | task 2.2's "activity unit tests with fakes" is unmet (all activity tests are DB-integration) | Fix: add a fake-session/fake-store unit test | open |
| P02-N13 | Nit | Contract | Task 2.2 | task 2.2's "ready only after version+chunks commit" has no distinguishing test (holds structurally) | Fix: commit-vs-ready ordering test | open |
| P02-N14 | Nit | Contract | rollout | `docker-compose.yml` header says copy `docker/.env.example`, which does not exist; `INGESTION_MAX_CHUNK_CHARS` undocumented | Fix: add the example or fix the header | open |
| P02-N15 | Nit | Contract | R8 | `contextlib.suppress(BaseException)` around `_mark_failed` also swallows `CancelledError`/`KeyboardInterrupt` | Fix: narrow to `Exception` | open |
| P02-N16 | Nit | Contract/Scope | R5 | R5 wording says the activity "re-puts the same key"; the ref-based path re-`stat`s instead (convergence still holds) | contest/amend wording | open |

Status: all three reviewers completed; 17 Majors + 16 Nits open, no fix applied yet (the engineer selects which to apply). Root cause of M1/M3/M8 and much of the Nit cluster is one mechanism inconsistency (guarded ready-flip vs unguarded ORM transitions). `impl_review.status` → changes-requested; `rounds` → 1; phase status stays `in-progress`.
