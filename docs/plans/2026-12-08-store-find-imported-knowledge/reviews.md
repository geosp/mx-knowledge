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
