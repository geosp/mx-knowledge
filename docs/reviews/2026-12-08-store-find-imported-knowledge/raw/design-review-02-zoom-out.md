Review of /home/geo/develop/mx-knowledge/docs/plans/2026-12-08-store-find-imported-knowledge (plan.md, phases 01–03, notes.md)

Context: the repository is greenfield. `src/mx_knowledge/__init__.py` is the only package file and `dependencies = []` in pyproject.toml. That means "Placement" can only be judged against the CI and test setup and the plan's own layout. Most findings are about failure modes and simplicity.

Overall: there is 1 Blocker and 5 Majors. The core data path (where submitted text lives before the first activity) is undefined. Much of the durability machinery protects against deletion and external side effects that this slice does not have. The lock-reclaim mechanism it relies on does not work as described.

---

**B1 · Blocker · notes.md › d3 (line 17); plan.md › Decisions › D3; Phase 02 › 2.1/2.2. In-band content has nowhere to live between the HTTP request and the first activity.**
- What the plan says: notes d3 says "For an in-band text/Markdown import the content is carried to the workflow as a reference and registered/uploaded inside the first activity … (no pre-workflow upload that could leave an orphaned row if the start fails)."
- The problem: for a REST import, the bytes exist only in the API process. There is nothing for a "reference" to point at. The rules leave no valid option:
  - R7 and the history guard forbid putting the content in the workflow input.
  - The text explicitly rejects a pre-workflow upload.
  - No DB staging table is defined.
- Origin: this came from the round-1 fix D-R16 (reviews.md:29). That fix moved registration into the activity but never said where the bytes wait.
- Simpler fix: because keys are content-addressed and `put` is idempotent, the API-side application service can `put` the bytes first. That needs no DB row and returns `sha256/<hex>`. It then starts the workflow with that ref, and the first activity registers the artifact row. A failed start leaves at most an unreferenced blob, never an orphaned row, so the original concern does not apply.
- The plan must pick one path and state it. Without one, Phase 02 2.1/2.2 and Phase 03 1.2 (`POST /v1/ingestions`) cannot be built.

**M1 · Major · notes.md › d2 (line 13); plan.md › Risks (line 189); R5 second Given (line 86); Phase 02 › 3.3. The lock-reclaim mitigation does not work.**
- What the plan says: notes d2 says "The lock is paired with an activity `heartbeat_timeout` and a Postgres `lock_timeout`/`statement_timeout`, so an attempt that outlives its timeout is abandoned and its lock is reclaimed."
- Postgres side:
  - `lock_timeout` only limits how long a statement waits to acquire a lock.
  - `statement_timeout` only limits a single running statement.
  - While the worker uploads to S3, the first attempt's session is idle in transaction. Neither setting ever ends it, so its row lock stays held.
  - The retry's insert or upsert will wait on that lock. Its own `lock_timeout` fires and it fails, again and again, until the live first attempt finishes.
  - This is exactly the "first attempt still alive" case R5 promises to handle.
- Temporal side: a heartbeat timeout only cancels the Python activity when the activity next heartbeats or checks for cancellation. A blocking upload call does neither.
- Result: the Phase 02 3.3 second failure-injection test cannot pass as designed.
- Possible fixes:
  - Use `idle_in_transaction_session_timeout` on the upload pool, plus an upload that heartbeats in chunks.
  - Better, see M2: do not hold a transaction across the upload at all.

**M2 · Major · Simplicity · plan.md › D2, D9, Risks (line 188); notes.md › d2, d9; Phase 01 › 4.3; Phase 02 › 3.2. Deletion-safety and external-side-effect machinery has no consumer in this slice.**
- Nothing in the plan deletes anything:
  - Phase 03 1.2 lists no DELETE route, although the spec has `DELETE /v1/knowledge-bases/{id}` and `DELETE /v1/knowledge-items/{id}` (docs/main-instructions.md:876, 894).
  - No task builds a sweep.
  - Round 1 flagged this ("R5 — 'concurrent sweep' referenced but no sweep process introduced", reviews/round1-lenses.md:21). The fix only added glossary entries (reviews.md:15).
- These pieces therefore guard against a process that does not exist: the tombstone-first reads, `Expired`, mark-then-sweep, `finish_pending()`, the row lock held across the upload "so a concurrent sweep cannot tombstone-and-delete", and the repeatable-read reconciliation.
- R5's first Given ("a concurrent sweep cannot delete bytes before they exist") cannot be tested.
- Phase 02 3.2 builds `idempotency_keys` "for external side effects" and advisory-lock fencing. This slice has no external side effects:
  - D4 and Non-goals defer all providers.
  - Every write is already a keyed `ON CONFLICT` upsert.
  - The 3.2 Verify ("no duplicate rows") is satisfied by unique constraints alone.
  - The "no newer attempt" predicate never says what "attempt" counts: Temporal attempt number, or workflow run.
- Smaller design that gets the same R5/R6/R8 guarantees here:
  - Insert the artifact row with `state=pending`.
  - Do the idempotent put.
  - Mark the row `present`.
  - A retry simply re-puts.
- Move tombstones, sweep, reconcile, fencing and `idempotency_keys` to the plans that add deletion and provider calls. This also removes the M1 problem and the pool-headroom cost that notes d2 admits.

**M3 · Major · notes.md › d9 (line 30); Phase 01 › 2.1 (line 29). The unique keys break isolation and do not prevent duplicate items.**
- Problem 1, artifact key ignores the knowledge base:
  - `artifact` is "unique on content checksum" with no `knowledge_base_id`.
  - The same bytes imported into KB B after KB A will conflict with A's row. B then either cannot register its artifact, or `ON CONFLICT … RETURNING` hands back A's row, which leaks across knowledge bases.
  - This contradicts Terms ("every stored object belongs to exactly one [base]") and R1.
  - The key must be `(knowledge_base_id, checksum)`. The bucket key `sha256/<hex>` is still shared across bases, so any future delete must count references across bases. State that now.
- Problem 2, no key on knowledge items:
  - Neither `knowledge_item` nor `source` has a unique key.
  - Two overlapping workflows for the same content both get past the artifact upsert (one inserts, one does nothing) and then each create a knowledge item. R6 is violated.
  - The plan needs a natural key such as `source(knowledge_base_id, artifact_id)` → item. It also needs a stated policy for whether identical bytes with different provenance count as a duplicate.

**M4 · Major · plan.md › D3 (line 146), R6 (line 91); notes.md › d3 (line 19); Phase 02 › 2.3, 3.1. The duplicate and cancel semantics are not defined, and the chosen policy blocks re-import.**
- The workflow ID is never defined.
- If it is derived from content (needed for the Temporal level to reject anything), `REJECT_DUPLICATE` refuses every later start with that ID, whatever the earlier run's close status. A cancelled or failed import (Phase 02 3.1) could then never be re-imported. `ALLOW_DUPLICATE_FAILED_ONLY` is the usual choice.
- If the ID is a random job ID, the Temporal level only protects client retries of the start call.
- R6's Given says "when both finish", which assumes both submissions are accepted. D3 says the second is rejected.
- Phase 03 1.2 never says what `POST /v1/ingestions` returns for a duplicate: 409, or 200/202 with the existing job.
- Phase 02 3.1 says "without leaving half-written knowledge" but never says what happens to an artifact, version or chunks already committed when the cancel lands. The choices are to keep them as stored-but-not-indexed or to undo them with compensation, and compensation would clash with R4's immutability and with M2's missing delete path.
- Fix: state the workflow-ID derivation, the reuse policy, the API response to a duplicate, and the post-cancel state of committed rows.

**M5 · Major · Placement/Rollout · Phase 01 › 3.1, 3.3, 4.2, 5.1; plan.md › Risks (line 187), R13 (line 127). CI cannot run the planned tests, and no task changes it.**
- CI cannot host the tests:
  - The `tests` job in /home/geo/develop/mx-knowledge/.github/workflows/ci.yml (lines 66–76) runs only `uv run pytest` and has no Postgres or SeaweedFS service.
  - Several tests need those services: DB-integration tests (3.1, 3.3), the R1/R12 isolation tests (Risks: "run in every CI run"), and the SeaweedFS half of the contract suite (4.2, "wired to CI" in 5.1).
- No task adds service containers to the CI workflow or picks testcontainers, and no task defines a marker that splits unit from integration tests.
- R13 conflicts with the Temporal test server:
  - R13 says the suite passes with "no network".
  - The temporalio SDK's time-skipping environment downloads its test-server binary on first use unless `test_server_exe_path` is given. Verify this against the installed version.
- AGENTS.md also requires running the checks "from a clean checkout with only the documented setup". The plan never says whether that setup includes `docker compose up`.

**Nits**
- **plan.md R9 (line 105) vs Phase 02 1.2 (line 24): the state names do not match.** R9 has queued→extracting→indexing→ready; 1.2 has queued→extract→normalize→index→done. Pick one set, because the API exposes them.
- **Phase 02 2.2 / R9: a separate "index" step only makes sense if `tsvector` is filled in its own step.** If `tsvector` is a generated column (the usual GIN setup), it is written with the row, so "stored-but-not-indexed" never happens. State which design is meant.
- **plan.md Rollout & rollback (line 195) vs Phase 01 Rollout (line 51): the undo steps contradict each other.** One says "forward-only" with "full undo is `alembic downgrade base`"; the other says "downgrade to the prior revision". Neither mentions removing the SeaweedFS and Temporal volumes, which a schema downgrade leaves behind.
- **Phase 01 1.3 vs 2.1/2.2: task order.** 1.3 creates the "first migration with the FTS/tsvector setup" before the tables it applies to exist (they come in 2.1/2.2). Merge it into 2.2.
- **plan.md What changes (line 29) / Impact (line 204): no package is named for the application services that D7 and Phase 03 1.1 require.** The split between `ingestion/`, `workflows/` and `activities/` is also undefined, so business logic has no stated home.
- **Phase 02 / Phase 03 1.2: no request size limit and no chunking parameters (size and overlap) are specified.** reference-research §3 lists "RAM-loading uploads with no size check" as a defect to avoid. Chunking settings should also feed `config_hash`.
- **notes.md d3 ("Policy … resolved inside an activity"): this adds an extra activity per run for constants in a single-workflow slice.** That policy activity also needs its own timeouts before the policy exists. Use code constants until a second workflow needs them.
