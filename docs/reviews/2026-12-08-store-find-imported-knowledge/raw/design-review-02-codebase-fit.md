I reviewed the plan "Store and find imported knowledge" (plan.md, phases 01–03, notes.md) against /home/geo/develop/mx-knowledge. It has 1 Blocker, 8 Majors and 9 Nits; the Blocker is that ingested text has no stated place to live between the HTTP request and the first activity.

**Context.** The repository has almost no application code yet. It has `src/mx_knowledge/__init__.py` (version string only), `pyproject.toml` with `dependencies = []`, CI (`.github/workflows/ci.yml`, `.github/scripts/ci_gate.py`) and docs. So nearly every path, table, workflow and endpoint the plan names is new. That is fine, because the plan says it creates them. The findings below are about contradictions, gaps and project rules.

There are no ADRs in force: `docs/adrs/` holds only README.md.

---

## Blocker

**B1 · notes.md d3 (line 17) and d2 (line 13); plan.md R7 and D3; Phase 02 tasks 2.1/2.2: in-band text has nowhere to live between the HTTP request and the first activity.**
- **What the plan says:** d3 says "For an in-band text/Markdown import the content is carried to the workflow as a reference and registered/uploaded **inside the first activity** … (no pre-workflow upload that could leave an orphaned row if the start fails)". d2 says the artifact is "keyed by a content reference the workflow carries".
- **Why it can't work as written:** the API and the worker are separate processes (plan.md line 33: "API service, worker service"). For text POSTed to `/v1/ingestions`, the worker can only reach the bytes in one of two ways:
  - **(a)** in the workflow input. That breaks R7 ("ids and refs only … enforced by a history-size guard") and fails the 64 KiB guard for large documents.
  - **(b)** staged by the API before the workflow starts, in the object store or a staging table. That is exactly the pre-workflow write that review fix D-R16 removed (reviews.md: "pre-workflow upload contradicts 'all I/O in activities' + orphan row").
- **Needed:** the plan must choose where request bytes are staged and how an orphaned stage is cleaned up when the workflow start fails. Without that, Phase 02 tasks 2.1/2.2 can't be built as specified.

## Major

**M1 · D2 and notes.md d2 (line 13); R5 scenario 2; Risks line 189; Phase 02 task 3.3: the lock-reclaim mechanism doesn't release the lock.**
- **What the plan says:** the lock is "paired with an activity `heartbeat_timeout` and a Postgres `lock_timeout`/`statement_timeout`, so an attempt that outlives its timeout is abandoned and its lock is reclaimed".
- **Problem 1, Postgres:** the holder sits idle inside its transaction during the S3 upload; it is not running a statement. `statement_timeout` only aborts running statements, so it never fires on the holder. `lock_timeout` makes the *waiting retry* fail; it does not release the holder's row lock. Only ending the holder's session or transaction releases it, for example `idle_in_transaction_session_timeout`, or the worker cancelling and rolling back.
- **Problem 2, Temporal:** a heartbeat timeout does not kill a live attempt on the worker. The attempt only learns about it at its next heartbeat call, and an attempt blocked in an upload may not make that call.
- **Result:** R5 scenario 2 ("abandoned lock is reclaimed") and the Phase 02 task 3.3 test have no working mechanism behind them. The plan must name the knob that actually ends the holder's transaction, or switch to a lease or advisory-lock design with an expiry.
- **Evidence:** this comes from PostgreSQL's documented timeout semantics and the temporalio heartbeat model. Neither library is installed here, so per AGENTS.md "Verify library and API behavior" the implementer should confirm before relying on it.

**M2 · R5 scenario 1 (plan.md line 85); Terms "Sweep"/"Tombstone"; Risks line 188; Phase 01 task 4.3: the sweep, tombstoning and reconciliation command have no task.**
- **What R5 tests:** "a concurrent sweep cannot delete bytes before they exist". Tombstone-first reads need something that writes tombstones. Risks promises "a reconciliation command (R5)". notes d2 describes mark-first removal, `finish_pending()`, and reconciliation under REPEATABLE READ with keyset pagination.
- **What the tasks build:** Phase 01 task 4.3 only builds "DB-first registration … + tombstone-first reads + an interrupted-upload reconciliation path". No task builds a sweep, a tombstone writer (the plan has no DELETE endpoint), or the reconciliation command.
- **Needed:** either add tasks for these, or cut the sweep clause from R5 and the command from Risks, and say that tombstone reads are tested with seeded tombstones.

**M3 · R6, D9 and notes.md d9 (line 30); Phase 01 task 2.1; Phase 02 task 2.3: dedup keys clash with knowledge-base isolation and are under-specified.**
- **Global key vs R1:** `artifact` is "unique on content checksum", and object keys are `sha256/<hex>` in one bucket. R1 says "Every stored object belongs to exactly one knowledge base". If the same bytes are imported into KB A and KB B, one global artifact row can't belong to both. A duplicate response to KB B would also reveal that KB A holds the content, which is cross-base leakage.
- **Per-base key vs shared bytes:** if the key is `(knowledge_base_id, checksum)`, two rows share one object key. A later tombstone-and-sweep for A would then delete bytes that B still references.
- **No key for "one item":** no unique key guarantees "one knowledge item". d9 names keys only for `artifact` and `content_version`; `knowledge_item` and `source` get none. Phase 02 task 2.3 still verifies "one artifact, one item".
- **Workflow id never defined:** the Temporal workflow id that `REJECT_DUPLICATE` relies on (D3) is never defined. It could come from a client idempotency key, the checksum, or (KB, checksum). The API's response to a duplicate submission is also unstated. R6's "when both finish" implies both submissions are accepted.

**M4 · Phases 01/02 vs the migration rule: the tables Phase 02 needs have no migration task.**
- Phase 01 task 2.1 models only "KnowledgeBase, Source, KnowledgeItem, ContentVersion, ContentChunk, Artifact", and task 2.2 migrates only "the schema in 2.1".
- Phase 02 needs new persisted tables or columns:
  - an IngestionJob state machine "as persisted, transactional state" (task 1.2);
  - the "DB unique row carrying a run id" (task 2.3, D3);
  - an `idempotency_keys` table and the attempt or fencing state for "no newer attempt" (task 3.2, D9).
- No Phase 02 task adds an Alembic revision or a migration test for any of them.

**M5 · R9 (plan.md lines 103–106) vs Phase 02 task 1.2: the R9 scenario's expected state doesn't exist in the state machine.**
- The plan gives three different state lists:
  - R9: "queued → extracting → indexing → ready, or failed/cancelled";
  - Phase 02 task 1.2: "queued → extract → normalize → index → done / failed / cancelled";
  - Terms: "extract → normalize → index".
- R9's scenario expects the state "stored-but-not-indexed", which appears in none of them.
- R9 also puts the state on the *item* ("Each item exposes an observable ingestion state"), but task 1.2 puts it on IngestionJob.
- As written, the scenario can't be tested. The plan needs one state vocabulary and one owner for the state.

**M6 · R13 (plan.md lines 124–127); Risks line 187; Phase 01 tasks 4.2/5.1/3.1/3.3; Phase 02 task 2.1: the suite as planned can't pass offline, and CI has no services.**
- **Provider fakes:** R13 says the suite "uses fakes for inference, embeddings, OCR, transcription, conversion and web" and "passes using provider fakes". Assumptions (line 179) and Phase 01 task 5.1 say "No provider fakes in this phase", and nothing in the plan builds them. R13 isn't delivered as written.
- **CI has no services:** Phase 01 task 5.1 says "storage contract suite wired to CI" and verifies "`pytest` green with no GPU and no network". Yet Phase 01 task 4.2 runs the contract suite against SeaweedFS, tasks 3.1/3.3 are DB-integration tests, and Risks says the isolation tests "run in every CI run". The CI `tests` job is only `uv run pytest` with no Postgres or SeaweedFS service (`.github/workflows/ci.yml:66-76`).
- **Temporal test server:** temporalio's `WorkflowEnvironment.start_time_skipping()` downloads its test-server binary unless given an existing path, which also contradicts "no network".
- **Needed:**
  - a task that edits `ci.yml` to add Postgres+pgvector and SeaweedFS services (or Docker/testcontainers), a pytest marker split between service-dependent and offline tests, and a pinned or cached Temporal test server;
  - if any of this becomes a new CI job, also update `REQUIRED_JOBS` in `.github/scripts/ci_gate.py:22-31`. `tests/test_ci_gate.py` checks that it matches the `needs` list in `ci.yml:207`.

**M7 · plan.md "What changes" line 30 and "Impact" line 205 vs D1 and Phase 01 task 1.3: a leftover line still ships the embeddings table.**
- Line 30 still says "pgvector extension enabled and the embeddings table reserved but unused this plan", and Impact line 205 says "schema + pgvector + FTS indexes".
- D1 says "pgvector and the embeddings table are introduced in the retrieval plan … (no empty table ships now)". Assumptions line 178 and Phase 01 task 1.3 agree with D1.
- This is a leftover from review fix D-R4 that contradicts a schema decision in the section implementers read first.

**M8 · Plan front matter `design_review: { status: passed … }`; reviews.md round 1 entry vs docs/reviews/README.md gate rules 2 and 4 (required by AGENTS.md "save their reports verbatim; see docs/reviews/README.md"): round 1 doesn't count as a gate.**
- **Uncommitted revision:** rule 2 says "Review a committed revision only. Record `git rev-parse HEAD` in the round's entry". The whole plan folder is untracked (`git status`: `?? docs/plans/2026-12-08-store-find-imported-knowledge/`), and the reviews.md round 1 entry records no commit.
- **Wrong report location:** rule 4 says raw reports go to `docs/reviews/<plan-folder>/raw/<review>-<round>-<lens>.md`. They are in the plan folder instead (`reviews/round1-lenses.md`, `reviews/round2-fresh-reader.md`), and the round 2 report has no entry in reviews.md.
- The "passed" status on the plan and all three phases is therefore not gate evidence. This review is also of uncommitted files.

## Nits

- **Phase 01 tasks 1.3/2.2 order:** task 1.3 creates "first migration with the FTS/`tsvector` setup" before task 2.1/2.2 define `content_chunk`. A tsvector column or GIN index needs that table, so fold the FTS setup into task 2.2.
- **notes d1 / Phase 01 task 2.1 (FTS language):** "a language-aware config per knowledge-base language preference" is unspecified. A tsvector generated column can't read the KB row, so the regconfig must be copied onto the chunk or set by a trigger. A KB language change would then need a reindex, which no task covers.
- **Phase 01 Rollout:** says "Forward-only migrations; rollback = downgrade to the prior revision", which contradicts plan.md Rollout ("full undo is `alembic downgrade base`; one-step downgrade is not 'empty'").
- **Phase 01 task 2.1 wording:** "each non-KB-scoped entity carries `knowledge_base_id`" is inverted; it should say every KB-scoped entity, meaning all but KnowledgeBase.
- **Phase 02 task 3.2 / D9 (`idempotency_keys`):** this slice has no external side effect (puts are content-addressed and idempotent), so the table has no writer. D1 forbids exactly this ("no empty table ships now"), and task 3.2's Verify tests only fencing.
- **Phase 01 task 1.1 vs R11:** "secrets fail-fast" with "inference placeholders" must not make an unset inference key fatal, or R11 ("no inference endpoint configured … both succeed") breaks. Say that inference settings are optional.
- **D8 (line 166):** still lists "a scripted fake OpenAI-compatible server" and "Provider fakes", which Open questions (line 200) defer to the retrieval plan.
- **Phase 03 tasks 3.1/3.2 vs docs/demos/README.md:** that directory is for manual-check records under `docs/demos/<YYYY-MM-DD>-<slug>/README.md` (Result, Machine, Versions, Who, Commands, Observations). The plan drops a script into `docs/demos/` with no record or closing manual check.
- **Dependencies (no task anywhere):** `pyproject.toml` has `dependencies = []`, and the `licenses` job allows only permissive licenses (`ci.yml:194-196`). psycopg is LGPL-3.0, so it would fail `ci-ok`; asyncpg (Apache-2.0) passes. boto3 needs stubs or a mypy override under `strict = true`. Name the drivers in Phase 01 task 1.1/1.2.

Smaller points with no separate finding:
- plan.md "Details: notes.md#d1/#d2/#d8/#d9" point to anchors that don't exist; the headings are "d1 · Persistence choice", and so on.
- Phase 03 task 1.3 covers R1's API scenarios, but Phase 03's `delivers` omits R1.
- The flat routes (`/v1/knowledge-items/{id}`, `/v1/search`) never say how the knowledge-base context is carried (path, query or header). Both R1 and R12 depend on that.

Files referenced:
- /home/geo/develop/mx-knowledge/docs/plans/2026-12-08-store-find-imported-knowledge/plan.md
- /home/geo/develop/mx-knowledge/docs/plans/2026-12-08-store-find-imported-knowledge/notes.md
- /home/geo/develop/mx-knowledge/docs/plans/2026-12-08-store-find-imported-knowledge/phases/01-persistence-storage-foundation.md
- /home/geo/develop/mx-knowledge/docs/plans/2026-12-08-store-find-imported-knowledge/phases/02-durable-ingestion.md
- /home/geo/develop/mx-knowledge/docs/plans/2026-12-08-store-find-imported-knowledge/phases/03-api-and-lexical-retrieval.md
- /home/geo/develop/mx-knowledge/docs/plans/2026-12-08-store-find-imported-knowledge/reviews.md
- /home/geo/develop/mx-knowledge/.github/workflows/ci.yml
- /home/geo/develop/mx-knowledge/.github/scripts/ci_gate.py
- /home/geo/develop/mx-knowledge/docs/reviews/README.md
- /home/geo/develop/mx-knowledge/docs/demos/README.md
- /home/geo/develop/mx-knowledge/pyproject.toml
