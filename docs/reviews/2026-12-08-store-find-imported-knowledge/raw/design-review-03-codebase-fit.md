# Design review round 3 · codebase fit · plan · 2026-12-08
Rev: HEAD dacfaf2c123ddc15e5dc06978bb8f54b28f78324 (branch docs/store-find-imported-knowledge-plan)
Input: plan.md, all three phase files, notes.md, AGENTS.md (CLAUDE.md symlink), and the live repo/.github (read-only). ADRs: none in force. Report written verbatim from the reviewer's returned text (transcribed; save-report supports only the Claude Code transcript store).

## Verification of existence claims (near-greenfield repo)

Everything the plan names as to-be-built is indeed absent from the repo and explicitly marked as being created: `src/mx_knowledge/` exists only as a stub `__init__.py` (no `domain/`, `config.py`, `api/`, `persistence/`, `storage/`, `ingestion/`, `retrieval/`, `workflows/`, `activities/`); there are no Alembic migrations, no Docker Compose, no FastAPI routes, no Temporal code, no pytest markers, no runtime dependencies (`pyproject.toml:8` `dependencies = []`). Spec cross-references check out: §14 exists and calls the endpoint list "proposed capabilities, not mandatory endpoint paths" (`docs/main-instructions.md:942`), consistent with "spec §14, optional"; §7 does say avoid unjustified infra (`main-instructions.md:360`); §2's exclusion list matches the plan's Non-goals (`main-instructions.md:43–55`). notes d9's "verified: ScanScribe `start_ocr_job`" non-idempotence is backed by `docs/reference-research.md:15`; `fastmcp.Client` floor `>=4.1.3` by `reference-research.md:39`; MixSearch ADR-0001 / unweighted RRF k=60 by `reference-research.md:34`.

**R14 / Phase 01 5.2 dependency confirmed sound:** `.github/scripts/ci_gate.py` exists with `REQUIRED_JOBS` (line 22, includes `"tests"`) and `PR_ONLY_JOBS`; `tests/test_ci_gate.py` exists and `test_required_jobs_match_the_workflow` (lines 75–81) enforces every job in `ci.yml` is in `REQUIRED_JOBS` and matches `ci-ok`'s `needs`. The `tests` job is currently a plain `uv run pytest` with no service containers (`ci.yml:66–76`), exactly the gap 5.2 says it fills. The plan's "adding a new required job also updates `ci_gate.py`'s required list and `test_ci_gate.py`" matches the mechanism as it exists.

**Reuse:** no existing code duplicates anything the plan builds (the repo has only `ci_gate.py`, `sync_agents.py` and the package stub). The `test_ci_gate.py` YAML-asserts-config pattern is correctly mirrored by 5.2's "update both files" instruction.

No blockers found. Findings:

## Major

1. **Phase 02 verifies behavior whose surfaces ship in Phase 03, and two requirements' acceptance scenarios are deliverable-listed in phases that cannot run them.**
   - Location: `phases/02-durable-ingestion.md` tasks 2.3 and 3.2; `plan.md` R5/R6; `phases/01` and `phases/02` front-matter `delivers`.
   - What is wrong: Phase 02 task 2.3's Verify is "a duplicate `POST /v1/ingestions` returns the existing job (200/202)" (phases/02:31), but the `/v1/ingestions` route and the ingestion application service that performs the API-side idempotent `put` and workflow start are first built in Phase 03 (`phases/03:23–24`, task 1.1/1.2, "services callable without FastAPI"). Task 3.2's Verify likewise needs "the API's `put`" (phases/02:36). Yet R6 — whose second Given is exactly the duplicate-POST scenario (`plan.md:92`) — is delivered only by Phase 02 (`phases/02:7`), and R5 — whose second Given is "a workflow start that fails after the API's `put`" (`plan.md:86`) — is delivered only by Phase 01 (`phases/01:7`), which has neither the API nor an activity (Temporal arrives in Phase 02, Phase 01 has no tasks naming a workflow or handler). As written, Phase 02 cannot go green on 2.3/3.2 at its own completion, and R5's full acceptance is unowned by any phase that can execute it.
   - Evidence: `phases/02:31` `POST /v1/ingestions` vs `phases/03:24` which first creates that router; `phases/02:36` "fails after the API's `put`" vs `phases/03:23`; `plan.md:86,92` vs `phases/01:7` / `phases/02:7` delivers lists.
   - Fix: add R5 (and the API-side halves of R6) to Phase 03's delivers/re-verifies, or land a minimal Phase 02 application-service (`stage-and-start`) task that 2.3/3.2 test directly, with the POST-level scenario explicitly re-verified in Phase 03.

2. **plan.md phases table task count for Phase 01 is wrong: says 13, the phase has 14 tasks.**
   - Location: `plan.md:224` (`| 01 | Persistence and storage foundation | draft | 0/13 |`).
   - What is wrong: `phases/01-persistence-storage-foundation.md` has 14 checkboxes (1.1–1.3, 2.1–2.3, 3.1–3.3, 4.1–4.3, 5.1–5.2). Round-1 fix D-R11 corrected the counts once (`reviews.md:20`), then the post-round-2 reconciliation added new task 5.2 (`reviews.md:110`) without bumping the count; the reconciliation even claims "`check` now reports 0 errors / 0 warnings" (`reviews.md:99`). Phase 02 (9) and Phase 03 (7) match.
   - Evidence: `plan.md:224`; the 14 `- [ ]` lines in phases/01.

3. **DB driver and dependency licenses remain unnamed, despite the round-2 triage committing to fix it; psycopg would fail the `licenses` gate.**
   - Location: `phases/01` tasks 1.1/1.2/2.1–2.3 (DB layer, no driver named anywhere in plan/phases/notes); `plan.md` "What changes"/Impact.
   - What is wrong: the plan adds a PostgreSQL client, S3 client and Temporal SDK but never names the driver. The `licenses` CI job allowlist (`ci.yml:194–196`) contains no LGPL, so psycopg 3 (LGPL-3.0) turns the gate red; asyncpg (Apache-2.0) passes. Round 2 explicitly listed this among "fix the load-bearing ones (regconfig, 1.3→2.2, asyncpg/license, optional-inference, demos format, KB-context transport, request-size)" (`reviews.md:47`), but no plan/phase text mentions a driver, while the reconciliation re-deferred it as a writing nit (`reviews.md:116`, DR2-20) — the agreed fix was never applied. The same DR2-20 also flagged that boto3 needs a mypy `ignore_missing_imports` override under the repo's strict mypy (`pyproject.toml:32–35`); no task carries that either.
   - Evidence: `ci.yml:194–196`; `reviews.md:47,116`; absence of any driver mention in the plan folder.

## Nits

- `notes.md:17` and `notes.md:24` cite PraxisMesh filenames `history_guard.py` / `blob_contract.py` that the evidence base never names — `docs/reference-research.md:43,45` describes the patterns ("CI history-size guard", "storage contract suite") without filenames; the file names are unverified.
- Deliver/cite mismatches already recorded but still open in-plan: Ph03 `delivers` omits R1 (tested by 1.3) and R11 (cited by 3.1) (DR2-22, `reviews.md:82`); Ph02 task 1.1 cites R2, which is not in Ph02 `delivers` (`phases/02:23`).
- After 5.2's marker split, the default `uv run pytest` (AGENTS.md Checks; `ci.yml:76`; `pyproject.toml:43–45` has no `addopts`/markers) is unspecified: if integration tests skip on absent env vars, that is exactly the "silently skipped" outcome R14 forbids; 5.2 should state how the default run selects marker sets.
- Ph01 task 1.3 still puts "first migration with the FTS/`tsvector` setup" before the tables it indexes exist (recorded as DR2-14, unfixed; `reviews.md:74`).
- Ph03 3.1 says demos go "in `docs/demos/`" as scripts, but `docs/demos/README.md:3` requires `docs/demos/<YYYY-MM-DD>-<slug>/README.md` records (recorded as DR2-19, unfixed).

END OF CODEBASE-FIT REPORT
