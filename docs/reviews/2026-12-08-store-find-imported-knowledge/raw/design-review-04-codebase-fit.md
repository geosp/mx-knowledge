# Design review round 4 · codebase fit · plan · 2026-12-08
Rev: HEAD 6b0a5056497409c89086b58c47aece11ed5e3ba5 (branch docs/store-find-imported-knowledge-plan)
Input: plan.md, all three phase files, notes.md, AGENTS.md, and the live repo (read-only). ADRs: none. Report written verbatim from the reviewer's returned text (transcribed). Final/confirming round.

**Verified accurate (no findings):** Phase-table counts match the checkbox counts exactly (14/10/7). Every named repo artifact exists and is used correctly: `.github/scripts/ci_gate.py` (REQUIRED_JOBS/PR_ONLY_JOBS, lines 22–32), `tests/test_ci_gate.py` (`test_required_jobs_match_the_workflow`, lines 75–81 — R14's "adding a required job updates ci_gate.py + its test" matches the existing mechanism), the `licenses` allowlist (ci.yml:194–196 includes Apache-2.0), `.env.example`/Pydantic-Settings discipline and the 64 KiB history guard match `docs/reference-research.md`:43,45,47, and "MixSearch ADR-0001" and MxWhisper's unrecorded-embedding defect match reference-research.md:34,59. Spec refs (§2, §7, §14, §16–§20) exist in `docs/main-instructions.md`; §20 does mandate upload/content-type limits per R16. External claims verified live: asyncpg is Apache-2.0, and Temporal's `ALLOW_DUPLICATE_FAILED_ONLY` does permit re-start after a **cancelled** run (proto enum: final state one of [terminated, cancelled, timed out, failed]), so R6/D9's dedup claim holds. The boto3 `ignore_missing_imports` override follows the pyproject.toml placeholder pattern. The repo is greenfield, so no reuse violations. AGENTS.md hard constraints are all respected.

## Findings

**Major — phases/01 Task 1.2 (Compose) — not executable in build order.** Creates the Compose stack "API service, worker service" in Phase 01, but no API code, worker entrypoint, or image build exists until Phases 02/03, and no task in 02/03 adds service images. `docker compose up` with those services cannot succeed in Phase 01; the verify only proves the three infra services. Defer the api/worker service definitions (or stub their builds) to the phase that creates the code.

**Major — phases/01 Task 2.2 + notes.md#d1 + plan.md:17,112 — generated `tsvector` column is not buildable as specified.** PostgreSQL requires a generated column's expression to be IMMUTABLE, but `to_tsvector` is STABLE — the plain `tsvector GENERATED ALWAYS AS (to_tsvector(<regconfig column>, text))` fails `alembic upgrade head` with "generation expression is not immutable". No task/note creates the IMMUTABLE wrapper the design requires; task 2.2's verify hits this on first run.

**Major — R6/R8/R11 claimed by Phase 02 but only verifiable in Phase 03, whose `delivers` omits them.** R6's duplicate-POST GWT needs the HTTP route; R8's cancel-over-API and R11's "imported then lexically searched" GWTs need the API/search service; Phase 02 defers explicitly (2.4 "re-verifies end-to-end in Phase 03"), yet Phase 03 frontmatter `delivers` omits R6/R8/R11 while its task bodies tag them (1.2 R6, 3.2 R8/R6, 3.1 R11). Add R6, R8, R11 to Phase 03's `delivers`.

**Nit — phases/01 Task 4.2 — mypy override covers boto3 only, not asyncpg.** asyncpg ships no `py.typed`, so any direct `import asyncpg` under strict mypy errors; only safe if code never imports asyncpg directly (SQLAlchemy dialect-string only), which the plan never states.

**Nit — phases/02 Task 2.1 — the history-cap CI check's form is unspecified.** A new CI job triggers R14's ci_gate.py/test/needs update; a pytest guard in the existing `tests` job needs none. Pick one.

**Nit — plan.md:33 vs plan.md:38 — Compose image includes pgvector while pgvector usage is deferred** to the retrieval plan; defensible (avoid a later image/data swap) but unused infra this slice — deserves one justification sentence.

END OF ROUND-4 CODEBASE-FIT REPORT
