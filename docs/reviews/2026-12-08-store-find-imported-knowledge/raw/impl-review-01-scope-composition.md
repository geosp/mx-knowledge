# Implementation Review — Phase 01 (Persistence & Storage Foundation)

**Lens:** scope — does each mechanism hold at the scope the plan promises, and do individually-correct parts stay correct together?
**Diff reviewed:** `6ebba7e6..f57eba91` (HEAD). Requirements judged: R1, R2, R4, R5, R13, R14; D1–D10; phase Tasks 1–5.

Overall this is a clean, well-scoped Phase 01. The marker split (offline default `addopts = "-m 'not integration'"`, CI offline step runs *before* service containers, integration step overrides with `-o addopts="" -m integration`), the CI service scope, the per-base unique keys, the shared contract suite over both backends, and the forward-only migration/`downgrade base` ordering are all correct at the scope promised. The findings below are scope gaps in the *isolation filter*, the *artifact convergence* mechanism, and the *tsvector-per-chunk* mechanism, plus a set of Nits.

---

## Findings

### 1. Major — KB write isolation is enforced only on the entity's own `knowledge_base_id`, not on parent references

- **Location:** `src/mx_knowledge/persistence/repository.py:74-82` (`add`); FK definitions `migrations/versions/0002_schema.py:80-85, 108-113, 135-140, 180-185` (all single-column, no composite `(knowledge_base_id, parent_id)` guard).
- **Requirement / Task:** R1 ("no read or write for one base can see another's data"); Task 2.3 ("no query path can omit the scope").
- **Scenario:** In base scope B, `uow.add(Source(artifact_id=<artifact belonging to base A>))`. `add` (repository.py:75-81) only checks `entity.knowledge_base_id` (stamped/validated to B) and never checks that `artifact_id` resolves to a row inside B. The DB FK only proves the artifact id exists somewhere. The commit succeeds, leaving a base-B row linked to base-A data. A later retrieval join that keys on the parent id (Phase 03) surfaces base-A content to base B — the exact leak R1 forbids. Reads are safe (get/list/find filter on own kb_id; no ORM relationships are defined so lazy-traversal can't leak), so the gap is write-only.
- **Evidence:** plan.md R1; repository.py `add` body validates only `kb_id`, never any `*_id` parent; `test_isolation_integration.py` seeds each entity chain entirely within one base (`_seed_item`), so a cross-base parent write is never exercised.
- **Test that would expose it:** integration test — create base A + base B; open uow in B; `await uow.add(Source(artifact_id=<A's artifact id>))`; assert it is refused (or that the persisted row's parent is provably in B). Currently it commits.

### 2. Major — `register_artifact` uses check-then-insert, not `INSERT … ON CONFLICT`; concurrent duplicate registration raises instead of converging

- **Location:** `src/mx_knowledge/ingestion/artifact_registration.py:31-42`.
- **Requirement / Task / Decision:** R5 ("a retried **or concurrent** upload … converges … with no duplicate row"); notes.md#d9 ("all `INSERT … ON CONFLICT`"); D3; Task 4.3.
- **Scenario:** Two activity executions for the same bytes to the same base run concurrently. Both `await uow.find(Artifact, checksum=…)` see `None` (neither committed yet); both take the `existing is None` branch, insert a `pending` row, and `commit()`. The first commits; the second's commit hits the `uq_artifact_knowledge_base_id_checksum` constraint and propagates an `IntegrityError` rather than returning the existing row. The "no duplicate row" invariant still holds (constraint enforced) but the promised *convergence* does not — the second execution fails hard. notes.md#d9 and D3 prescribe `ON CONFLICT` precisely to avoid this; the code does a SELECT-then-INSERT, which is racy.
- **Evidence:** artifact_registration.py uses `find` + `add` + commit with no `ON CONFLICT`/`ON CONFLICT DO UPDATE`; the only test (`test_artifact_registration_integration.py:46-83`) pre-inserts the `pending` row and bypasses the insert branch entirely, so it exercises sequential retry only, never the concurrent insert collision.
- **Test that would expose it:** integration test launching two `register_artifact(...)` calls for identical bytes on two sessions concurrently, asserting both return a single present artifact and no exception — currently one raises `IntegrityError`.

### 3. Major — The per-chunk `tsvector` trigger is never exercised; nothing asserts `search_vector` is populated or driven by the row's own `regconfig`

- **Location:** trigger `migrations/versions/0002_schema.py:197-217`; `src/mx_knowledge/models.py:143-146`.
- **Requirement / Task / Decision:** D1 / notes.md#d1 ("regconfig chosen … copied onto each chunk row at write time"); R9 premise; Task 2.2.
- Scenario: `_seed_item` (`test_isolation_integration.py:84-91`) inserts a chunk with `regconfig="english"` and never checks the outcome. If the trigger function name mismatched, the trigger failed to attach, or the regconfig cast were wrong, `search_vector` would silently stay `NULL` and every test would still pass — breaking the whole "version is immediately searchable" property that Phase 03's retrieval and R9/R15 depend on. The only `search_vector` assertions are offline metadata checks (`test_models.py:64-69`) that confirm it is a plain nullable column, not that the mechanism runs.
- **Evidence:** grep of `tests/` finds `search_vector` only in metadata tests; no query asserts a populated vector or a `@@ tsquery` match; Task 2.2's own "verify" is presence-only ("tsvector column + GIN index present"), so the substance of D1 ships unverified at any scope.
- **Test that would expose it:** integration test — insert a chunk with `regconfig='english'`, read it back and assert `search_vector IS NOT NULL` and matches a `to_tsvector('english', text)` / `search_vector @@ plainto_tsquery(...)`; ideally a second chunk with a different regconfig to prove per-row config, not a fixed one.

---

## Nits

- **Nit — R16 ingestion limits are only defaulted + bound-validated in config, never enforced in this phase** (`config.py:76-92`; only tested by `test_config.py:36-41`). By design (R16 is not in `delivers`; the enforcing endpoint is Phase 03, chunking is Phase 02) — acceptable, but no knob is wired, so Phase 02/03 carry the entire R16 burden; flag so it isn't half-implemented.
- **Nit — R14 prose requires a "pinned/cached Temporal test-server" in the CI test job, which is absent** (`ci.yml:80-99`, `docker/ci-services.yml`). Deferred by the recorded decision-log line (plan.md:246) because no Phase 01 test consumes it; R14's testable acceptance (DB-integration/isolation/storage run, not skipped) is fully met, but R14 is not literally satisfied in full until Phase 02.
- **Nit — per-row `regconfig` is not tied to the owning base's language; the trigger silently defaults to `english`** (`0002_schema.py:204-205` `coalesce(NEW.regconfig,'english')`; `ContentChunk.regconfig` nullable `models.py:146`). A chunk written without `regconfig` for a non-English base gets an English vector with no error — a Phase 03 correctness trap the model permits silently.
- **Nit — backend divergence in `get` corruption handling is untested by the shared contract suite** (`memory.py:29-30` raises `CorruptError` on key/bytes mismatch; `s3.py:117-121` never verifies the checksum). The contract (`blobstore_contract.py`) deliberately omits `CorruptError`, so the "adapters interchangeable" claim (D8) doesn't actually cover this differing behavior.
- **Nit — integration tests share one session-scoped `fresh_schema` reset with no per-test cleanup** (`conftest.py:35-41`). Safe today because every seed uses uuid names, but a mid-run test that errors after partial writes leaves residue for later tests in the same run; relies on uuid uniqueness for isolation rather than teardown.
- **Nit — two bases importing identical bytes (shared `sha256/<hex>` object key, separate per-base artifact rows) is not exercised** (design is correct per notes.md#d9: unique key is `(knowledge_base_id, checksum)`, object key shared). No test proves base A and base B each get their own artifact row over the same shared blob — the cross-base-ref-count concern the deletion plan inherits is currently unverified.
