# impl-review · phase 01 · round 2 · failure-retry

**Lens:** failure & retry. **Diff:** `6ebba7e6..HEAD`. **Subject:** `register_artifact` convergent flow + blob-store put/stat. No Temporal workflow this slice; `register_artifact` is the only stop-and-retry unit.

**Verdict on the unit:** production convergence is **airtight** under PostgreSQL's documented `ON CONFLICT DO NOTHING` semantics. One Major (test-strength / stale comment) and three Nits. No Blocker.

---

## 1. Ordered awaits & side effects (start → completion)

`register_artifact` (`artifact_registration.py:32-73`), each step's helper cited:

1. `ref = await store.put(data)` — `:40`. Side effect: **object stored**, key = `sha256/<hex>` (`memory.py:20-23`; `s3.py:109-115`→`to_thread(_put)`). No DB txn open (D2 honored). Returns deterministic `ref`.
2. `await uow.execute_insert(stmt)` — `:59`, stmt = `INSERT … ON CONFLICT (knowledge_base_id,checksum) DO NOTHING` (`:46-58`). Side effect: within the session's open txn, **pending row inserted (uncommitted)** or **no-op** on conflict. `execute_insert` is a bare `session.execute` (`repository.py:105-114`); it stamps nothing — `knowledge_base_id` is taken from `uow.scope` at `:50`.
3. `await uow.commit()` — `:60` → `session.commit()` (`repository.py:116-117`). Side effect: **pending row durable**; txn closed.
4. `artifact = await uow.find(Artifact, checksum=ref.checksum)` — `:65` → scoped `SELECT … WHERE knowledge_base_id=:scope AND checksum=:ck` (`repository.py:96-100`). Opens a **new txn**; returns the single row (none, in theory).
5. `await store.stat(ref)` — `:68` (`memory.py:33-37`; `s3.py:123-128`). **No side effect**; existence-only (return value discarded — does not compare `size_bytes`). Runs inside the find txn.
6. `artifact.status = "present"` + `await uow.commit()` — `:71-72`. Side effect: **UPDATE status→present, committed**.

`put`/`stat` on S3 map every boto error to the narrow taxonomy (`s3.py:68-81`), so a store fault surfaces as `UnavailableError`, never an SDK type.

## 2. "Die right here" → persisted state & what a fresh/retry/next run reads

| Cut point | Persisted state | What the retry / next fresh run reads |
|---|---|---|
| **Before step 1 (put throws)** | nothing | Retry re-puts; no row. ✅ `test_put_failure_leaves_no_orphan_artifact_row` (`:27-52`). |
| **After put, before step 2/commit** | blob only, **no DB row** | Retry re-puts (idempotent), inserts fresh. Unreferenced blob = R5 2nd scenario. Converges. |
| **Step 2 INSERT throws / dies pre-commit** | txn uncommitted → **rolled back**, no row | Retry inserts. Converges. |
| **After step 3 commit, before present (step 4-6)** — the R5 case | **durable `pending`** + blob present | Retry: put no-op, `ON CONFLICT` no-op, re-find reads the **pending** row, stat OK, marks present. ✅ `test_registration_converges_after_interrupt` (`:55-93`). |
| **Step 5 stat throws** (store down) | `pending` committed; find-txn holds only a non-locking SELECT → rolls back harmlessly | Retry re-confirms; converges to present. Docstring claim (`:9-10`) holds. |
| **Between step-6 assignment and its commit** | still `pending` (UPDATE never landed) | Retry reconverges. No partial: present is one single-row UPDATE. |
| **Prev run left `pending`, same base+checksum** | existing `pending` row | `ON CONFLICT` no-op → re-find returns it → present. ✅ covered. |
| **Prev run left `pending`, same checksum, OTHER base** | row in base B | scoped `find` (`:96-100`) filters `knowledge_base_id=:scope`, so base A's run neither sees nor mutates B's row; each base gets its own row (unique key is `(kb,checksum)`, `0002:66-68`). R1 holds. Object key is shared but bytes identical → idempotent, no corruption (delete/refcount deferred, D2). |
| **Two runs overlapping, same bytes** | see §3 | one `present` row. |

No multi-statement txn can partly apply: each `commit()` is one logical write (INSERT txn, then UPDATE txn). The two-phase pending→present is the intended crash-safe boundary and every intermediate is recoverable.

## 3. Reused-helper source & the IM1 concurrency argument

- **`put`/`stat`**: verified above — `put` idempotent + content-addressed; `stat` existence-only. The `register_artifact` docstring "confirm the object really landed" (`:9`) is **existence**, not content-integrity: `stat`'s `BlobStat` is discarded (`:68`), so a hypothetical partial-land under the content key would pass `stat` and only fail later `get` with `CorruptError`. S3/SeaweedFS atomic single-object PUT makes this impractical; sha256 collision is not credible. **Nit** (see N2).
- **`INSERT … ON CONFLICT DO NOTHING` + re-find**: `ON CONFLICT` target `(knowledge_base_id,checksum)` matches a real unique index (`0002_schema.py:66-68` `uq_artifact_knowledge_base_id_checksum`), so the inference clause resolves. `execute_insert`/`find` verified above; `find` cannot return another base's row (mandatory `knowledge_base_id` filter).
- **PostgreSQL semantics relied on (documented behavior, not a repo file / not live-tested here):** for `INSERT … ON CONFLICT DO NOTHING` against a **concurrent, uncommitted** row on the same unique key, PostgreSQL *blocks the inserting transaction until the concurrent one finishes*, then **DO NOTHING if it committed** / inserts if it aborted. So the loser cannot observe a "half" row and the convergence is airtight. The loser then re-finds in a **new** txn (`expire_on_commit=False`, `db.py:28`; default READ COMMITTED), sees the winner's committed row, and the `find is None` guard (`:66-67`, `# pragma: no cover`) is genuinely unreachable: the row provably exists at that point. **Double-advance is impossible** regardless of whether the loser saw the winner committed-before or committed-after its own insert: `present` is a one-way, idempotent terminal write and there is no counter/version to bump, so two callers writing `"present"` to the one unique row is safe. I rate the *production* argument as sound but flag that the block-then-skip is asserted from PostgreSQL's documented concurrency model, which I cannot execute under `-m integration` here.

---

## Findings

### FR-1 · Major — IM1 convergence test no longer forces the insert overlap; its stated determinism is not implemented
**Location:** `tests/test_artifact_registration_integration.py:96-145` (barrier `:113`, wrapper `:122-129`), against `artifact_registration.py` (the *only* `find` is the post-commit re-find, `:65`).
**Requirement/decision:** R5 / D9 / Task 4.3 ("a retried or concurrent upload … converges with no duplicate row"); reviews.md IM1 (round-1 marked *fixed*, accepted on "verified red on the old find-then-insert, green on the fix").
**Failure scenario:** the fix removed the pre-insert find, so the wrapped "first find" is now the **post-insert re-find** — the barrier gates it *after* both `ON CONFLICT` inserts have already resolved, not "before either inserts." The loser's convergence therefore never needs the block-then-skip path to be reached *because of the barrier*: if scheduling ever lets A fully commit before B's insert runs (pool warm, single connection reuse, non-async loop), B's `ON CONFLICT` sees an already-**committed** row and skips — test still green. The test thus cannot distinguish block-then-skip-on-uncommitted from see-committed-and-skip, and would not catch a regression that reintroduces a post-insert-only find-then-insert race. In practice the two asyncpg INSERTs are usually dispatched in-flight before either commits (so the path *is* likely exercised), but the barrier — the test's claimed guarantee — does not cause that, so it is a weak, non-deterministic guard.
**Evidence:** comment at `:107-112` ("gate each task's first (pre-insert) find … the fixed path's post-insert re-find is **not blocked**") describes the *old* two-find structure and is now false: there is no pre-insert find, and the sole (post-insert) find **is** the blocked one. `artifact_registration.py:65` is the only `uow.find` call.
**Test that exposes it:** run the same test with `race()` serialized (task B awaits full completion of task A before starting) — it still passes, proving overlap is not required. A real guard would gate the `execute_insert` (or wrap `store.put`) so both inserts are provably in flight before either commit, and assert the loser's `ON CONFLICT` returned 0 rows against an uncommitted winner.
**Reopen?** No — this is *not* re-raising IM1 (the product fix is correct); it targets the strength of the test that the gate relied on. Severity Major because R5 concurrent convergence is a core acceptance and the test's determinism claim is concretely not delivered by its mechanism; if you accept that asyncio's in-flight dispatch makes it adequate in practice, downgrade to Nit.

### FR-2 · Nit — `stat` confirms existence only; discarded `BlobStat` lets a partial-land pass the "confirm landed" step
**Location:** `artifact_registration.py:68` (`await store.stat(ref)`, result ignored); `s3.py:123-128`.
**Requirement/decision:** R5 / D2.
**Scenario:** if a PUT under a content-addressed key ever left a short object (transport truncation, non-atomic backend), `register_artifact` marks `present` on existence alone; a later `get` then raises `CorruptError`. Sha256 addressing + S3 atomic single-object PUT make this impractical, and the contract suite (`blobstore_contract.py`) does round-trip `get`, so this is not reachable in the tested surface.
**Evidence:** `:68` discards the return; docstring `:9` says "confirm the object really landed." **Cannot fully verify** SeaweedFS single-PUT atomicity offline → rated Nit per instructions. One-line hardening: `assert (await store.stat(ref)).size_bytes == ref.size_bytes` before present; a failure-injection test with a store whose `put` succeeds but `stat` reports a wrong size would expose it.

### FR-3 · Nit — no test for "died after put, before the row is first saved"
**Location:** test set in `test_artifact_registration_integration.py`; gap vs R5.
**Scenario:** process killed after `store.put` (`:40`) but before `execute_insert`/`commit` (`:59-60`) leaves an unreferenced blob and **no** artifact row — the R5 2nd-scenario shape ("only an unreferenced blob remains … no orphan artifact row"). `test_put_failure_leaves_no_orphan_artifact_row` covers put-*throwing*, not put-*then-die-before-insert*; the correct outcome is structurally guaranteed by put-first ordering (`:40` precedes any DB write), so this is a coverage nit, not a defect.
**Test that would expose a regression:** inject a fault right after `put` returns (or assert, after such an injection, that `count(Artifact)==0` and the object is retrievable).

### FR-4 · Nit — brief idle-in-transaction across `store.stat`, and `find`-then-UPDATE re-enters a txn spanning a network call
**Location:** `artifact_registration.py:65-72` (find opens a txn that stays open across `await store.stat` at `:68`).
**Requirement/decision:** D2 ("no lock held across the upload").
**Assessment:** acceptable — `find` is a non-locking `SELECT` (`repository.py:96-100`), so no row-level lock is held across `stat`; the only lock is the trivial `present` UPDATE at commit, which a concurrent loser's `DO NOTHING` never contends (ON CONFLICT does not lock an existing row). D2 forbids holding a txn across the *upload* (`put`), which is correctly outside any txn (`:40`). Rated Nit because the pattern is permitted by the plan; noting it so Phase 02 (when this becomes a real activity that may also re-`get`) keeps `stat`/`get` off any locked txn.

---

**Accepted-as-correct (not findings):** put-outside-txn (D2, `:40`); two-phase pending→present commit boundary (`:60`,`:72`) with every intermediate recoverable; cross-base same-checksum isolation via `(kb,checksum)` unique (`0002:66-68`) + mandatory `find` filter (`repository.py:98`); S3 error→taxonomy translation keeps retries on `UnavailableError` (`s3.py:109-115,123-128`). These match R5/D2 and need no change.
