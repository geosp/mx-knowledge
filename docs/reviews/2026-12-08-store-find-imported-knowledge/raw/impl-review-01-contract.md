# Phase 01 Implementation Review — Persistence and Storage Foundation

**Scope:** `git diff 6ebba7e6..HEAD` (HEAD f57eba91), judged against R1, R2, R4, R5, R13, R14, Decisions D1–D10, and the phase Tasks. Later-phase items (API, retrieval, Temporal/`ingestion_job`, deletion, embeddings) excluded per brief.

**Verification performed:** full `ci-ok` check set from a clean tree (ruff, ruff-format, mypy, offline pytest: 61 passed / 6 deselected); the integration set run live against Postgres+SeaweedFS (6 passed, incl. alembic downgrade/upgrade on the session fixture); SQL-level probe of the tsvector trigger (per-row `regconfig`, re-populate on UPDATE) and GIN index; FK violation confirmed; **mutation test**: removing the KB filter from `repository.py` turns `test_mandatory_kb_filter_never_leaks_cross_base` red; **race probe** and **cross-base parenting probe** against the live DB (details in findings).

## 1. Promise ledger

| Promise | Enforced at | Test that fails without it |
|---|---|---|
| R1 every object belongs to one KB | `models.py:38-43` (`KnowledgeBaseScopedMixin`, NOT NULL FK) | `test_models.py:42-44` |
| R1 no read for one base sees another | `repository.py:84-100` (filter in `get`/`list`/`find`) | `test_isolation_integration.py:182-204` — **verified red when filter removed** |
| R1 no write for one base touches another's own-kb value | `repository.py:74-82` (stamp + `KnowledgeBaseScopeMismatch`) | `test_repository_scoping.py:64-68` |
| R1 unscoped access raises | `repository.py:32-45,63-68` | `test_repository_scoping.py:37-46` |
| R1 nonexistent base → not-found, no leak | API part is Phase 03; repo returns empty | **no test** (Finding N3) |
| R2 stable item id | PK as stable id, `base.py:32-35`; no reassignment code | `test_isolation_integration.py:151-179` |
| R4 version checksummed | `models.py:120` NOT NULL, migration `:125` | `test_models.py:47-52` (key membership) |
| R4 reprocess → new version, old unchanged | unique dedup key `models.py:108-114` + migration `:142-148` | `test_isolation_integration.py:102-148` |
| R4 "never mutated" | **no enforcement anywhere** (convention only) | **none can fail** — Finding N4 |
| R5 content-addressed idempotent put | `blobstore.py:14-35`; `s3.py:109-115`; `memory.py:20-23` | contract suite both backends `test_blobstore.py:41-42`, `test_blobstore_s3_integration.py:23-24` |
| R5 retried upload → present, one row | `artifact_registration.py:26-51` (find pending → re-put → stat → present) | `test_artifact_registration_integration.py:46-83` |
| R5 **concurrent** upload converges | **not implemented** — Finding M1 | race probe raises `IntegrityError` (no test exists) |
| R5 failed put → no orphan artifact row | put precedes row, `artifact_registration.py:29-42` | **no put-failure test** — Finding N5 |
| R13 offline suite no GPU/network, marker split | `pyproject.toml` `addopts=-m 'not integration'` | observed green offline (ran it) |
| R14 CI services + `-m integration`, never silently skip | `ci.yml` `up -d --wait` + two pytest steps; `docker/ci-services.yml` | no-service ⇒ step fails on `--wait` or connection error; pytest exit 5 also fails (not independently verifiable from inside CI — rated acceptable) |
| D1 asyncpg/Postgres, license gate green | `db.py:23-24`; `ci.yml` allowlist + `docs/decision-log.md:7` | `test_config.py:16-20`; live migration |
| D1 FTS on insert, not generated column | trigger + GIN `migrations/versions/0002_schema.py:197-223` | `test_models.py:64-70` + live probe (vector, regconfig, gin confirmed) |
| D2 narrow taxonomy, no SDK types | `blobstore.py:44-61`; `s3.py:68-81` | `test_blobstore.py:25-29`; leak gap → Finding N7 |
| D6 evidence/derived separation | `models.py` six entities; `ingestion_job_id` deferral documented `models.py:7-9` | `test_models.py:30-61` |
| D8 one contract suite, both backends | `tests/blobstore_contract.py` | both runner tests |
| D9 "all `INSERT … ON CONFLICT`" | four unique keys present (`test_models.py:47-53`) but the only writer uses find-then-insert | Finding M1 |
| D3/D6 `ingestion_job_id` | deferred to Phase 02 per brief | n/a |
| Task 1.1 secrets fail-fast | `config.py:32-43,57-62` | `test_config.py:23-33` (error at use-site, not "settings load" — N9) |
| Task 1.2 compose infra | `docker-compose.yml` (live stack healthy) | observed running |
| Task 1.3 upgrade/downgrade clean | `0001_baseline.py`, `0002_schema.py` downgrade `:226-240` | exercised by `fresh_schema` (ran clean) |
| Task 4.1/4.2 mypy overrides | `pyproject.toml` overrides | `uv run mypy` green |
| Task 5.2 ci_gate unchanged | no new required job — correct | `tests/test_ci_gate.py` (passes) |

## 2. Universal claims

- **"every read"**: `get`/`list`/`find` all add the KB predicate (`repository.py:84-100`) ✓. Raw-session reads exist only in test seeding and the deliberate contrast read (`test_isolation_integration.py:202-204`, labeled) — consistent with R1's "in the data-access layer" scope.
- **"every write"**: `add` stamps/validates the entity's own `knowledge_base_id` ✓ — but **checks nothing about the parent references**; see Finding M2 (empirically: base A's UoW wrote a `content_chunk` parented to base B's `content_version`).
- **"never see SDK types"**: all four protocol methods translate; `ensure_bucket` (`s3.py:144-154`) raises raw `ClientError`/`botocore.ConnectionError` — outside the Protocol, but public on the adapter (N7).
- **"no lock/transaction across the upload"**: `put` precedes all SQL ✓; in the found-existing branch, `stat` runs while the read transaction is open (`artifact_registration.py:31,43-47`) — upload itself is never in-tx, so D2's rule holds (N6).
- **"all INSERT … ON CONFLICT"** (D9): violated by `register_artifact` (M1).
- **"at most an unreferenced blob, never an orphan artifact row"** (R5/D3): holds by ordering; unobserved by tests (N5).

## 3. Findings

**M1 — Major. `register_artifact` does not converge under concurrent uploads; violates R5 prose and D9's "all INSERT … ON CONFLICT".** `src/mx_knowledge/ingestion/artifact_registration.py:31-42` — find-then-insert, no `ON CONFLICT`. Failure scenario: two concurrent registrations of identical bytes; both sessions execute `find` (row `:31`) before either commits, first commits, second's INSERT hits the unique constraint. Forcing exactly this interleaving on the live DB: second commit raises `sqlalchemy.dialects.postgresql.asyncpgpg.UniqueViolationError` (duplicate `uq_artifact_knowledge_base_id_checksum`); the loser's whole attempt fails with a raw SQLAlchemy error rather than returning the convergent row. Only the outer Temporal retry (Phase 02) eventually converges it; in this slice no caller retries. Evidence: R5 — "a retried **or concurrent** upload converges to the same bytes with no duplicate row"; notes.md#d9 — "all `INSERT … ON CONFLICT`"; Task 4.3 — "a retried or concurrent upload … converges". Test that would expose it: the interleaved probe above as a regression test; fix is `INSERT … ON CONFLICT DO NOTHING` + re-select (or catch `IntegrityError` → re-`find`).

**M2 — Major. KB scope is not enforced across parent references; a scoped write can create cross-base rows.** `repository.py:74-82` validates only the entity's own `knowledge_base_id`; `models.py:135-137` (chunk→version), `:117-119`, `:75-77`, `:93-93-95` and the matching FKs in `migrations/versions/0002_schema.py` are single-column — no composite FK `(knowledge_base_id, parent_id) → parent(knowledge_base_id, id)`. Empirically demonstrated on the live DB: base A's `KnowledgeBaseUnitOfWork` committed a `ContentChunk` whose `content_version_id` belongs to base B — a row that simultaneously claims base A and joins base B's data, breaking "every stored object belongs to exactly one knowledge base" (plan Terms) and letting a buggy Phase 02 writer (e.g. one that resolves a parent id without the scope) corrupt the tree silently. No test would fail today. Evidence: R1 "no read **or write** for one base can see another's data"; Task 2.3 "no query path can omit it". Test that would expose it: seed a version in base B, attempt the mis-parented chunk write through base A's UoW, assert refusal — currently passes (my probe prints `LEAK…`).

**N1 — Nit (Task 5.2).** Task 5.2 still textually promises a "pinned, cached Temporal test-server" in the test job and is ticked `[x]`, but the CI job has no Temporal service; the deviation is recorded only in `plan.md`'s decision-log line, not the phase file, and AGENTS.md directs acceptance-criteria changes to `docs/decision-log.md` (which got only the license line). Reasonable deferral (an unused service is unverifiable), hence Nit — but the stale ticked task text misleads future readers.

**N2 — Nit (Task 1.2).** `docker-compose.yml` uses `temporalio/auto-setup:latest` — the only unpinned image in the stack (SeaweedFS `4.53`, UI `2.52.x`→`2.58.1`, `pg16` are pinned); `latest` + `restart: unless-stopped` silently drifts the dev stack.

**N3 — Nit (R1).** Scenario "nonexistent base → fails, never leaks" has no repository-level test; `get`/`list` on a random base id silently return empty, which a Phase 03 handler could mistake for "exists but empty". One-line test on a nonexistent id (assert empty, no rows) would pin the data-layer half of the promise.

**N4 — Nit (R4).** "never mutated" has zero enforcement: a `BEFORE UPDATE … RAISE EXCEPTION` rule on `content_version` (and chunk text/offsets) is absent; no test goes red if a future writer mutates a version in place. Acceptable this slice (no mutation code exists), but the guard is 6 lines and R4 is the marquee promise; the existing test proves the *pattern* preserves the old row, not that mutation is *impossible*.

**N5 — Nit (R5).** Scenario "workflow start fails after put → only an unreferenced blob, no orphan artifact row" is unobserved: no test injects a `put`/store failure. It holds only by statement ordering (`artifact_registration.py:29` before any write); a failing-store test asserting zero artifact rows would make that structural guarantee regression-proof.

**N6 — Nit (D2).** When an existing pending row is found, `store.stat` (`artifact_registration.py:47`) executes while the read transaction is open, so a transient-store stall briefly holds a transaction; D2's rule names the upload specifically, so the letter holds — noted for completeness.

**N7 — Nit (D2).** `ensure_bucket` (`s3.py:144-154`) leaks raw SDK errors (`ClientError`, unmapped `botocore.ConnectionError`) — test-setup-only, outside the Protocol, so rated Nit; and `CorruptError` is raised only by the fake (`memory.py:29-30`), never by the S3 adapter — a fake stricter than the real thing, untested by the contract suite per D2's scope wording.

**N8 — Nit (Task 1.1).** Root `.env.example` comment says "Comma-separated accepted content types:" while pydantic-settings requires a JSON array for `list[str]`; a user who follows the comment (`text/plain,text/markdown`) gets a startup `ValidationError`. The example value itself is valid JSON.

**N9 — Nit (Task 1.1 verify).** "settings load with no secret set → clear actionable error" holds only at use-site (`url()`/`validate_secrets()`); `get_settings()` itself succeeds with missing secrets. Error text is actionable and tested; the verify wording and behavior differ slightly.

**N10 — Nit (models.py).** Comment at `models.py:25-26` ("A text-search configuration is a plain name…") is stranded above `ARTIFACT_STATUSES`, far from `ContentChunk.regconfig` (`:146`) it describes; stale placement.

**N11 — Nit (Task 2.1, reuse).** `ARTIFACT_STATUSES` (`models.py:27`) is unused by any code — the constraint strings are duplicated at `models.py:54` and `0002_schema.py:50` — and its only "test" (`test_models.py:69`) asserts the constant equals itself; it cannot drift-guard anything.

**N12 — Nit (Task 4.3, self-duplication).** `_provider` is byte-duplicated (`test_isolation_integration.py:35-41` vs `test_artifact_registration_integration.py:29-35`) and `_make_kb` semantically duplicated (`:48-53` vs `:38-43`); `_sha` (`test_isolation_integration.py:44-45`) and the two inline `hashlib.sha256(...)` calls (`test_artifact_registration_integration.py:58-59`) re-implement `blobstore.content_key`/`BlobRef.from_bytes`. All belong in `tests/conftest.py` next to `db_url`/`fresh_schema`.

**N13 — Nit (Task 2.3).** The UoW is documented as "the single entry point" (`repository.py:66`) yet offers no way to create a `KnowledgeBase`; every test seeds KBs through a raw `session.add` (`test_isolation_integration.py:48-53`), a gap the Phase 03 create-KB handler will hit.

**N14 — Nit (Task 5.2 safety).** The `fresh_schema` fixture runs `alembic downgrade base` (`conftest.py:36-41`) against whatever DB config points at — running the integration set locally wipes that DB (it reset this machine's dev stack during this review). Safe in CI; a `DATABASE_URL`-is-a-test-DB guard would prevent footguns.

**N15 — Nit (D1/R9).** `models.py:34` comment claims KB `language` "drives the tsvector regconfig", but nothing links the two — any chunk `regconfig` is accepted under any base; the kb.language→regconfig copy is a Phase 02 writer that exists nowhere and is asserted nowhere.

## 4. Reuse and placement

New surface: `config.py` (5 classes), `base.py` (Base/mixins), `db.py`, `models.py` (6 entities), `repository.py` (UoW), `blobstore.py` (Protocol+errors+`content_key`), `memory.py`, `s3.py`, `artifact_registration.py`, migrations. The base commit contained no pre-existing config/DB/storage code to reuse — nothing in the diff duplicates a pre-existing repo equivalent. Internal duplication is confined to the two integration test files and the hashing helpers (N12), the `ARTIFACT_STATUSES` non-guard (N11), and `_translate`'s logic not reused by `ensure_bucket` (N7). Placement is coherent: registration lives in `ingestion/`, scope enforcement in `persistence/`, taxonomy in `storage/`.

## 5. Verdict

Two Major findings (M1 concurrent-registration non-convergence with a demonstrated failure; M2 cross-base parent-reference gap with a demonstrated write), both cheap to close with an ON-CONFLICT write and composite FKs respectively. Everything else the phase promises is enforced, tested, and — for the isolation filter, the FTS trigger/GIN, the migration round-trip, and the contract suite against both backends — verified live, with the KB-isolation regression test confirmed red under filter removal.
