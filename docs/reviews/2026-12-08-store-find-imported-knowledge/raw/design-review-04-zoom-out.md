# Design review round 4 · zoom out · plan · 2026-12-08
Rev: HEAD 6b0a5056497409c89086b58c47aece11ed5e3ba5 (branch docs/store-find-imported-knowledge-plan)
Input: plan.md, all three phase files, notes.md, plus the live repo (read-only). ADRs: none. Report written verbatim from the reviewer's returned text (transcribed). Final/confirming round.

## 1. Root cause
No finding. The Why is that the durable spine's correctness under retries/restarts/partial failure must be proven before later plans sit on it; the plan attacks exactly that (R6/R7/R8 as acceptance criteria, failure-injection in phase 2), narrows input to text/Markdown so the spine is the hard part, and strips tempting shortcuts with explicit rejections (D1/D9/D10).

## 2. Simplicity
- **S1 (Nit)** — plan.md D2 / phases/01 4.1: `BlobStore.delete`/`list_objects` ship on the Protocol with zero callers, explicitly untested — a consumerless abstraction the plan bans elsewhere (D10). Deferring both to the deletion plan is the smaller change.
- **S2 (Nit)** — notes.md d2: error taxonomy includes `Expired`, which no path in this slice (put/get/stat only) can produce.

## 3. Placement
No finding. Greenfield; package layout matches spec §26 and the business-logic-outside-handlers rule (D7); the KB filter sits in the data-access layer (phases/01 2.3).

## 4. Failure modes
- **C1 (Major)** — phases/02 §1–2; plan.md R8/R9: no task or workflow step owns the *workflow-side* job-state transitions. 1.2 builds the machine and 2.4 handles the API-side `failed`, but nothing specifies who writes `processing`/`ready`/`cancelled`, and `ingestion_job` (phases/02 1.3) carries only kb+artifact refs — no content-version/item link — so the final activity cannot mark *this run's* work ready, and `POST /{id}/cancel` (phases/03 1.2) has no defined settle-to-`cancelled` after `WAIT_CANCELLATION_COMPLETED`. R9, R15 and the demo all depend on this unspecified writer.
- **C2 (Major)** — notes.md d3; phases/02 2.4: "never stranded in `queued`" holds only for *visible* start failures handled in-process. Unmitigated: (a) API process dies between the job-row commit and the Temporal start → row sits `queued` forever, and a same-key retry takes the "existing job" path so start is never re-attempted; (b) start succeeds but the response is lost → service marks `failed` while the workflow runs, and the workflow's `failed → processing` transition is (per 1.2) presumably illegal → a fully-ingested item is permanently non-searchable under R15. The plan asserts Temporal idempotency for *duplicate* starts but never *ambiguous* start outcomes.
- **C3 (Major)** — phases/02 1.3: the idempotency-key UNIQUE column is not scoped to the knowledge base; `ON CONFLICT … RETURNING` on a key submitted under base B resolves to base A's job row, leaking another base's job through the duplicate-POST 200/202 response — exactly the cross-base visibility R1 forbids (R12 tests queries, not conflict paths). Must be unique on `(knowledge_base_id, idempotency_key)`, matching how `artifact`/`source` are per-base scoped.
- **C4 (Major)** — plan.md R15 vs phases/02 1.3: the ready-searchability predicate is undefined at the schema level. "Only chunks of items whose ingestion job is `ready`" needs a chunk→job join, but jobs reference only (kb, artifact) and chunks only (version, item). Ambiguous in cases the plan builds: R4 service-layer reprocessing makes a second version with **no** job row → those chunks unsearchable forever; two submissions of identical bytes under different keys create two jobs for one item → "its ingestion job" is not single-valued. Pin the rule (e.g. `content_version` records its creating `ingestion_job_id`, or an item-level readiness flag) and write the predicate against it.
- Retry-safety verdicts: job-row vs start — correct for happy/dedup paths (winner-only `INSERT ON CONFLICT` implied; see C2/C4); retried chunk writes — sound (`(content_version_id, start_offset)` unique + version+chunks in one txn); concurrent duplicate submission — sound *if* only the row-insert winner proceeds to put+start, which 2.4 implies but does not state as mutual exclusion.
- Risk mitigations: risks 1–3 have real mitigations; residual gap is that risk 1's failure-injection tests can't exercise transitions/ambiguous-start handling that isn't specified.

## 5. Rollout
No finding. Local-only Compose, build order 01→02→03 justified, forward-only Alembic with `downgrade base` full undo and the multi-revision caveat, greenfield (no backfill), code rollback = revert PR. Complete for a local-only slice.

## Findings summary

| # | Severity | Place | Issue |
|---|----------|-------|-------|
| C1 | Major | phases/02 §1–2; R8/R9 | No owner/spec for workflow-side job transitions (`processing`/`ready`/`cancelled`); no job↔version/item schema link to support them |
| C2 | Major | notes d3; phases/02 2.4 | "Never stranded in `queued`" fails under process crash between commit and start, and under ambiguous start success (`failed` vs actually-running run) |
| C3 | Major | phases/02 1.3 | Idempotency-key UNIQUE not scoped per knowledge base → cross-base job leak via duplicate POST, contradicting R1 |
| C4 | Major | R15; phases/02 1.3 | Ready-searchable predicate has no defined join; ambiguous for service-layer reprocessed versions and multi-job items |
| S1 | Nit | D2; phases/01 4.1 | Consumerless untested `delete`/`list_objects` on the Protocol, by the plan's own D10 logic |
| S2 | Nit | notes d2 | `Expired` error variant has no producer in this slice |
| P1 | Nit | phases/02 2.4; notes d3 | Caller idempotency key used as Temporal workflow id with no format/length validation (1000-char cap) |

END OF ROUND-4 ZOOM-OUT REPORT
