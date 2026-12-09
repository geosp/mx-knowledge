# Phase 01 implementation review — failure / partial-run / resume lens

## Ordered trace of the side-effecting units

**`register_artifact`** (`artifact_registration.py:26`):
1. `await store.put(data)` (`:29`) → `S3BlobStore.put` runs `put_object` on a worker thread; no DB transaction open yet.
2. `await uow.find(Artifact, checksum=ref.checksum)` (`:31`) → `repository.py:96` `SELECT … WHERE knowledge_base_id=:scope AND checksum=…` (this SELECT begins the session's transaction).
3. If `existing is None`: `add` (`:40`, `repository.py:74` stamps/validates `knowledge_base_id`), `flush` (`:41` → issues the `INSERT artifact`), `commit` (`:42`, transaction #1 durable).
4. `await store.stat(ref)` (`:47`) → `head_object`.
5. set `status="present"` then `commit` (`:50`, transaction #2).

**S3 put/get/stat** (`s3.py:109/117/123`): `to_thread` of `put_object`/`get_object.read`/`head_object`, each wrapped `except (ClientError, BotoCoreError) → _translate` (`s3.py:68-81`). In-memory fake (`memory.py`) mirrors the taxonomy.

**Alembic** (`env.py:45-59`): each revision's `upgrade()`/`downgrade()` runs inside `context.begin_transaction()`; on Postgres DDL this is atomic per revision.

**UoW writes**: `add` is the only mutator and stamps/validates the scope (`repository.py:74-82`); `get/list/find` always add `WHERE knowledge_base_id=:scope` (`:84-100`).

---

## Findings

### Major — concurrent registration of identical bytes makes the loser raise `IntegrityError` instead of converging
- Location: `src/mx_knowledge/ingestion/artifact_registration.py:31-42` (find-then-`add`-then-`flush`).
- Requirement / decision: **R5** ("a retried **or concurrent** upload converges to the same bytes with no duplicate row"), **D9/R6** (dedup mechanism is "both via `INSERT … ON CONFLICT`").
- Scenario: KB `kb1`, bytes `b"x"`, two overlapping `register_artifact` calls on sessions s1 and s2, no prior artifact row. Both `put` the same `sha256/<hex>` key (idempotent, fine). Both `find` → `None` (READ COMMITTED: neither's `INSERT` is committed yet). s1 flushes+commits its pending row; s2's `flush` at `:41` violates `uq_artifact_knowledge_base_id_checksum` (`0002_schema.py:60-62`) and the `IntegrityError` propagates out of `register_artifact`. s2 never reaches `present`; it must be retried — but the retry loop is Phase 02 (Temporal activity), which does not exist in this phase, so as shipped the concurrent caller does not converge inline.
- Outcome check: "no duplicate row" *is* preserved (the unique constraint blocks it), so this is not corruption — but the plan's literal "concurrent … converges" is met only because a future outer retry hides the failure. The code uses SELECT-then-INSERT, contrary to D9's prescribed `INSERT … ON CONFLICT` for `artifact`.
- Evidence: `artifact_registration.py:31-42`; `notes.md#d9` ("identical bytes dedup … via `INSERT … ON CONFLICT`"); `plan.md` R5 prose "retried or concurrent upload converges".
- Test that would expose it: `asyncio.gather` two `register_artifact` calls on one base with identical bytes over two sessions, then assert both return `status == "present"` and the DB holds exactly one artifact row. The current code fails the second `gather` branch with `IntegrityError`. (The existing `test_registration_converges_after_interrupt` only covers the **sequential** crash+retry, `tests/test_artifact_registration_integration.py:46`.)
- Why not a Blocker: no duplicate row is ever persisted, the winner reaches `present`, and the loser is recoverable by a retry; the gap is the absence of inline convergence + the missing concurrency test, not data corruption. Fix options: `INSERT … ON CONFLICT (knowledge_base_id, checksum) DO NOTHING` then refetch, or catch `IntegrityError` at `:41` and fall through to a re-`find`.

---

## Nits (one line each, with reason)

- Nit — `artifact_registration.py:47`: in the `else`/existing path the read transaction opened by `find` (`repository.py:96`) is still open across `store.stat`'s network call (external I/O inside a DB txn); no row locks under READ COMMITTED, but the connection is held.
- Nit — `s3.py:88-95` vs `memory.py:29-30`: `CorruptError` is raised by the in-memory `get` (re-hashes bytes vs key) but is unreachable on S3 (no sha256 re-verification), a backend divergence the contract suite can't exercise; acceptable since real S3 won't silently return wrong bytes.
- Nit — `repository.py:74-82`: `add` validates only the entity's own `knowledge_base_id`, not FK targets, so a buggy writer can link a `Source`/`ContentVersion`/`ContentChunk` to another base's `artifact_id`/`source_id`/`content_version_id`; no scoped-FK guard.
- Nit — `tests/test_isolation_integration.py:202-204`: KB isolation is enforced only in the UoW data-access layer, not by Postgres RLS, so a raw `session.execute(select(...))` bypasses the filter (the test demonstrates this); matches the plan's stated enforcement point, but no defense-in-depth.
- Nit — `s3.py:144`: `ensure_bucket` is only wired into the test fixture (`test_blobstore_s3_integration.py:19`); the store-construction path doesn't create the bucket, so a fresh SeaweedFS without `mx-knowledge` fails `put` until created out-of-band (product wiring is Phase 03).
- Nit — `artifact_registration.py:29`: S3 `put` runs via `asyncio.to_thread` and is not actually cancellable — a cancellation mid-put leaves the worker completing the upload (unreferenced blob), tolerated by D2/D3's "at most an unreferenced blob" clause but not interruptible.
- Nit — `0002_schema.py:47` vs `models.py:63`: `artifact.status` has a client-side ORM default (`default="pending"`) but the migration column carries no `server_default` (unlike `created_at`), so any non-ORM insert must supply it.
- Nit — `artifact_registration.py:31`: re-registering identical bytes with a different `content_type` silently keeps the first row's `content_type` (existing branch ignores `content_type`/`size_bytes`); correct for content-addressing, just an undocumented silent override.
- Nit — `0002_schema.py:200`: `mx_populate_search_vector()` and the trigger are created unqualified in the default `public` schema; fine for the single-schema local stack, but a multi-schema/shared-schema deployment would collide.
- Nit — acceptable / verified, reported for completeness: the Alembic upgrade/downgrade is wrapped per-revision in `context.begin_transaction()` (`env.py:47`) and Postgres DDL is transactional, so a crash mid-`upgrade`/`downgrade` rolls back cleanly (no half-applied schema) — positive finding, not a defect.
- Nit — acceptable / reported: `register_artifact` performs the content-addressed `put` itself, whereas plan D3/d2 split the `put` (application service) from the row registration (first activity); the Phase 01 consolidation is fine for testing the convergent path but Phase 02 should decide whether the activity re-puts or receives the service's `sha256/<hex>` ref.

---

## Coverage summary against the asked failure cases
- **Failure before any state saved** (crash in `put`): only an unreferenced blob, no row; a fresh run re-puts and converges. OK
- **Death after last save before completion** (crash after `:42` pending commit, before `present`): pending row + blob durable; retry `find`s the pending row, `stat`s, marks present, one row. OK (tested).
- **Partly-applied write**: pending insert is its own atomic txn (`:41-42`); present is a second txn — no torn row. OK
- **Previous run left same key / same `(kb,checksum)`**: present→idempotent re-confirm; pending→promoted; different base + same bytes → separate per-base rows (scope-filtered `find`). OK
- **Cancellation**: at each await point the durable state is either "blob only" or "pending+blob", both recoverable by re-put. OK
- **Two runs OVERLAPPING (identical bytes)**: loser raises `IntegrityError` rather than converging inline — **Major** finding above.
