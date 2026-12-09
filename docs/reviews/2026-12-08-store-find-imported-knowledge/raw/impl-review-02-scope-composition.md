# impl-review · phase 01 · round 2 · scope-composition

Lens: scope and composition. Reviewed the committed diff `6ebba7e6..HEAD` (round-1 fixes IM1/IM2/IM3 + nits present). Closed round-1 items IM1/IM2/IM3/IN2–IN10/IN12 not re-raised; IN6/IN11 left open as recorded.

## Composition that holds (affirmative, no finding)

- **ON-CONFLICT scope (R5/D9/IM1):** `on_conflict_do_nothing(index_elements=["knowledge_base_id","checksum"])` (`artifact_registration.py:57`) matches `uq_artifact_knowledge_base_id_checksum` (`models.py:62`, migration `:66-68`); the row is inserted with `knowledge_base_id=uow.scope` (`:50`), so a conflict can only match a same-base row and can never resolve to another base's row. The post-insert `uow.find(Artifact, checksum=…)` (`:65`) is scoped (`repository.py:96-100`). The `find is None` guard (`:66`) is unreachable: after a committed insert-or-skip, exactly one committed row exists in scope-base (no delete path this slice). Cross-base same-bytes correctly yields one row per base (per-base dedup per notes#d9).
- **Composite FKs cover all four child tables (IM2/R1):** `source→artifact`, `knowledge_item→source`, `content_version→knowledge_item`, `content_chunk→content_version` each carry `(knowledge_base_id, parent_id) → parent(knowledge_base_id, id)` (`models.py:91-95,117-121,153-157,175-179`) with matching `UNIQUE(knowledge_base_id,id)` on all four parents (`:65,87,115,151`); because parent `id` is globally unique, the composite FK forces `child.kb == parent.kb`. Migration matches model-for-model, name-for-name (no drift; `op.f` outputs verified), and `env.py:19` imports `models` so `alembic check` is meaningful.
- **Per-row `regconfig` trigger (R9/IM3):** `BEFORE INSERT OR UPDATE` re-derives `search_vector` from the row's own `regconfig` (`0002_schema.py:214-233`); `test_search_vector_integration.py` proves per-row config across english+spanish at the promised scope.

## Findings

### 1. Major — `execute_insert` is an in-layer write path with no scope enforcement, and `artifact` has no composite-FK backstop
- **Location:** `repository.py:105-114` (no validation of the statement's `knowledge_base_id`); `models.py:56-77` (`Artifact`'s only FK is `knowledge_base_id → knowledge_base`, no parent composite). Req/decision: **R1 / D9 / Task 2.3** ("requires a knowledge-base context on every read and write; **no query path can omit it**"; the composite FKs were added precisely so a scoped write can't reach another base's row — IM2).
- **Failure scenario:** `uow_for_base_A.execute_insert(pg_insert(Artifact).values(knowledge_base_id=<existing_base_B>, checksum="x", …))` silently commits an `artifact` row into base B; the composite-FK backstop that protects every other table does not exist for `artifact`, and the method never checks the value against `scope`.
- **Evidence:** `repository.py:108-112` docstring concedes "the caller stamps `knowledge_base_id` from `scope` itself; the mandatory filter guards **reads**" — i.e. this write path is the documented exception to the "every read and write" promise. Current sole caller is correct (`artifact_registration.py:50`), so it is latent / defense-in-depth, not an active leak — but it is the one layer write path that omits the scope the plan promises is mandatory.
- **Test that would expose it:** a `KnowledgeBaseUnitOfWork.open(session, kb_A)` calling `execute_insert` on an `Artifact` insert whose `values()` carry `kb_B`; assert it raises (no guard exists today → red). A cheap fix is to assert the bound `knowledge_base_id` equals `scope.knowledge_base_id` inside `execute_insert` (or to make the convergent insert use ORM `add`+`on_conflict` so the stamp/mismatch check applies).

### 2. Nit — the status CHECK the DB actually enforces is a migration literal, not the derived `ARTIFACT_STATUSES`
- **Location:** `models.py:36-37` (derived) vs `0002_schema.py:55-58` (hardcoded `"status IN ('pending','present')"`). Req/decision: **IN8 / D2** (single source of truth).
- **Failure scenario:** append a third value to `ARTIFACT_STATUSES`; the ORM CHECK tracks it, but a fresh `upgrade head` DB still rejects it, and `alembic check` does not compare CHECK text by default, so the divergence ships silently.
- **Evidence:** IN8's "cannot drift" is wired only on the model side; the enforced DB constraint has a second, hand-written definition. Currently the two lists are equal → latent.
- **Test that would expose it:** add a status to `ARTIFACT_STATUSES`, `upgrade head`, insert an `Artifact` with it → live CHECK rejects it though the model accepts it.

### 3. Nit — the concurrent-same-bytes test no longer forces the INSERT race it claims to test
- **Location:** `test_artifact_registration_integration.py:107-129`. Req/decision: **R5 / D9 / IM1 / Task 4.3**.
- **Failure scenario / gap:** after the IM1 fix `register_artifact` has only one `find` — the **post-insert re-find** (`artifact_registration.py:65`); the barrier therefore gates that re-find, not a pre-insert read, so the two `INSERT … ON CONFLICT` statements are not deterministically overlapped. A true simultaneous-conflict edge is exercised only by luck of the event loop.
- **Evidence:** the comment at `:108-112` still describes the pre-fix find-then-insert shape ("gate each task's first (pre-insert) find … the fixed path's post-insert re-find is not blocked") — directly contradicted by the current code, whose only find *is* the re-find. It remains red on the old find-then-insert (its first find was gated) and green on the fix, so the IM1 regression is still caught; rated Nit only because `ON CONFLICT DO NOTHING` is DB-guaranteed and convergence is robust.
- **Test that would expose it:** move the barrier to gate just before `execute_insert` so both tasks send the INSERT while neither has committed; comment then matches the shape.

### 4. Nit — only two of the four composite-FK edges are exercised cross-base
- **Location:** `test_isolation_integration.py:135-180` tests `Source→artifact` and `ContentChunk→content_version`; `KnowledgeItem→source` and `ContentVersion→knowledge_item` cross-base writes are not individually exercised. Req/decision: **R1 / IM2 / Task 2.3** (promised scope: a cross-base parent write refused for every child).
- **Failure scenario:** a regression that drops or mis-wires the `knowledge_item→source` or `content_version→knowledge_item` composite FK ships green; those two edges rely only on the identical pattern + `alembic check`.
- **Evidence:** the model/migration define all four (verified above), but the DB-refusal test covers two.
- **Test that would expose it:** seed base B's `source` and `content_version`, then write a base-A `KnowledgeItem(source_id=B.source)` and base-A `ContentVersion(knowledge_item_id=B.item)`; assert `IntegrityError`.

## Cannot fully verify / acceptable
- `alembic upgrade/downgrade/check` round-trip and `mypy`/`pytest` are not runnable here (read-only); I matched every constraint name (uq/fk/ck/ix incl. the composite FKs and the GIN `ix_content_chunk_search_vector`) model-vs-migration by hand and found no drift, and rely on round-1's live round-trip for the build claim. The CI integration wiring (R14) correctly runs `-m integration` against live Postgres+SeaweedFS with `--wait` (fail-not-skip), and offline default deselects it via `addopts = "-m 'not integration'"`.
