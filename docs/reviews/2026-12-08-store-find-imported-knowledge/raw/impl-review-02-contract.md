# impl-review · phase 01 · round 2 · contract

Lens: contract (promises kept everywhere they apply + reuse). Read-only review of the working tree at HEAD (greenfield phase; the base was repo-setup). Round-1 findings marked `fixed`/`accepted` (IM1/IM2/IM3, IN1–IN12) were checked but not re-raised. No `git diff` was available to me (git commands are denied in this environment); I judged the full Phase-01 surface directly.

## Promise → enforcement → test

| Promise | Enforcing code | Test that fails without it |
| --- | --- | --- |
| R1 mandatory KB context on every read | `repository.py:84-100` (`get`/`list`/`find` all add `WHERE knowledge_base_id=scope`) | `test_isolation_integration.py:106` (`test_mandatory_kb_filter_never_leaks_cross_base`) |
| R1 mandatory KB context on every write | `repository.py:74-82` (`add` stamps/validates); `execute_insert` explicitly stamps the column `repository.py:105-114` | `test_repository_scoping.py:64` (`test_add_rejects_entity_from_another_base`) |
| R1 "no query path can omit scope" | `repository.py:63-68` (`open` is the only entry; `parse` raises on None) | `test_repository_scoping.py:37` (`test_open_without_scope_raises`) |
| R1 write cannot reference another base's parent | composite FK + parent `UNIQUE(kb,id)`: `models.py:65,86-95,115-121,151-157,175-179`; migration `0002_schema.py:69-71,89-94,118-122,148-152,196-200` | `test_isolation_integration.py:135` (`test_kb_scope_refuses_cross_base_parent_reference`) — IM2 fix, verified present |
| R1 "nonexistent base → not-found, no leak" | same scoped reads | `test_isolation_integration.py:183` (`test_nonexistent_base_reads_are_empty_and_leak_nothing`) — IN4 fix |
| R2 stable id across versions | `models.py:105-126` PK-as-stable-id | `test_isolation_integration.py:75` (`test_knowledge_item_id_stable_across_versions`) |
| R4 prior version unchanged, new version on reprocess | unique key `(item,checksum,processing_version,config_hash)` `models.py:143-149` | `test_isolation_integration.py:26` (`test_content_version_immutable_and_reprocess_makes_new_version`) |
| R5 retry re-puts same key → present, no dup row | `artifact_registration.py:40-73` (put→ON-CONFLICT insert→re-find→present) | `test_artifact_registration_integration.py:55` (`test_registration_converges_after_interrupt`) |
| R5 concurrent same-bytes converge inline | `artifact_registration.py:46-60` `INSERT … ON CONFLICT DO NOTHING` | `test_artifact_registration_integration.py:96` (`test_concurrent_same_bytes_registration_converges`) — IM1 fix, verified present |
| R13 offline suite, no network/GPU | `pyproject.toml:64` addopts `-m 'not integration'`; offline tests use `InMemoryBlobStore`/fake session | offline CI step `ci.yml:78-79`; offline files import no service |
| R14 DB/isolation/storage tests run, never skip | `ci.yml:85-99` (`--wait` + `-o addopts="" -m integration`); `docker/ci-services.yml` healthchecks | `test_ci_gate.py:75` (tests job required); a dead service fails the `--wait` step |

Decision-rules verified: D2 `sha256/<hex>` idempotent put + narrow taxonomy (`blobstore.py:18-19,44-79`; `s3.py:68-81`); D6 evidence/derived split (`models.py` Source→ContentVersion→ContentChunk); D9 unique-key set (`models.py:62,85,143-149,172` + `test_models.py:47`). IM3 tsvector trigger is now exercised against the live DB (`test_search_vector_integration.py:104`, per-row english/spanish regconfig).

## Findings

**N1 — Nit · `artifact_registration.py` / R5 scenario 2 (plan.md:90)** — the second Given ("a workflow start that fails after the application service's `put` → only an unreferenced blob, no orphan artifact row") is not directly observable this phase: there is no workflow/API to fail, and `register_artifact` always inserts the row after a successful put (it only puts, IN12-accepted). The guarantee is held by code ordering (put at `:40` is outside any txn; the insert at `:46-59` is the first DB write), and the adjacent failure half is tested (`test_put_failure_leaves_no_orphan_artifact_row`), but no test injects "put succeeded, crash before insert." *Setup that would observe it:* Phase-02 service/workflow-split test (IN12) that fails the start after the service `put` and asserts `artifact` count = 0. Acceptable given phase boundaries.

**N2 — Nit · `models.py:34-37` vs `0002_schema.py:55-58` / IN8** — `ARTIFACT_STATUSES` is called "the single source of truth for the status CHECK," but migration 0002 hardcodes `status IN ('pending','present')`. `test_models.py:71` only guards that the *model* CHECK tracks the constant; a third status added to the constant would change the model but not the migration, and no pytest catches that (only a manual `alembic check`, which CI does not run). Low impact (migrations are meant to be self-contained historical artifacts), so acceptable — but the "single source of truth" claim is true only for the model side. Failing test today: none; would need an `alembic check`-style test.

**N3 — Nit · `conftest.py:89-134` vs `test_search_vector_integration.py:38-83` / reuse (IN9 residual)** — `_seed_item` and `_seed_two_regconfigs` both rebuild the artifact→source→item→version chain; the search-vector helper could reuse `_seed_item` then add its two regconfig chunks rather than re-implementing the four inserts. Duplicate seeding logic sits in two files; a schema change to that chain must be edited in both. A shared "seed chain up to a version" helper would remove the overlap.

**N4 — Nit · `test_artifact_registration_integration.py` (store is the in-memory fake) / observability of R5** — convergence, retry, and the `stat`-confirm step (`artifact_registration.py:68`) run only against `InMemoryBlobStore`; SeaweedFS never drives the register flow. A store whose `stat` briefly lags a just-completed `put` (real S3 head-after-put consistency) would not be caught here — the S3 contract suite covers `stat` after `put` in isolation, but not through `register_artifact`. The DB uniqueness (the real convergence risk) *is* real; this is the store half that is hidden by the fake. *Setup that would observe it:* run `test_registration_converges_after_interrupt` once against `S3BlobStore` under `-m integration`.

**N5 — Nit · `config.py:32-43,57-62` / task 1.1 "secrets fail-fast"** — `get_settings()` (`config.py:104-111`) constructs `DatabaseSettings`/`ObjectStoreSettings` successfully with no secret; the `SecretsError` fires only at first use (`url()` / `validate_secrets()`). The refusal is clear and actionable and *is* tested (`test_config.py:23,29`), so the promise has enforcing code and a failing test — only the timing differs from "fail-fast at load." Acceptable as-is; noted for completeness.

## Closed round-1 items — verified, not re-raised
- IM1 (ON CONFLICT convergence), IM2 (composite FKs + parent UNIQUE on all four child tables), IM3 (tsvector trigger DB test): each fix is present in the committed schema/migration and backed by a test that is red on the old form. Confirmed in source.
- IN6 (`ensure_bucket` leaks raw SDK errors): closed — `ensure_bucket` is not part of the `BlobStore` Protocol, so Protocol callers never see SDK types; the taxonomy promise still holds.
- IN1 (no DB mutation guard on ContentVersion), IN10/IN12 (Phase-02 regconfig/put-placement follow-ups), IN11 (`fresh_schema` downgrade footgun), IN2 (Temporal test-server deferral, also logged in `plan.md` decision log + `docs/decision-log.md:7`): all logged with reasons; the plan-text divergence on R14's "pinned/cached Temporal test-server" is the accepted deferral, not a regression.

No Blockers or Majors. The delivered requirements (R1, R2, R4, R5, R13, R14) and their Given/When/Then scenarios each have enforcing code and a test that would fail without it; the round-1 Majors hold.
