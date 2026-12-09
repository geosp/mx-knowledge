# Decision log

Decisions about constraints, interfaces, tooling and process that are not recorded in an ADR. Newest first. Plans keep their own decision logs; add a line here only when a decision applies to the project as a whole.

| Date | Decision | Reason |
| --- | --- | --- |
| 2026-12-09 | Temporal ingestion tests run against the library's self-managed ephemeral test server (`WorkflowEnvironment.start_time_skipping`, which downloads and drives a throwaway server per test); the CI `tests` job needs no long-lived Temporal service | Refines the 2026-12-09 deferral note: the first Temporal tests bring their own in-process server, so the CI test job stays Postgres + SeaweedFS only, and time-skipping keeps the durable/retry/cancel tests fast |
| 2026-12-09 | Ingestion cancellation is authoritative on the service (`IngestionService.cancel_job` writes `cancelled` before `handle.cancel`); activities never write a terminal state, and the `→ ready`/failure writes are conditional `UPDATE … WHERE state = 'processing'` | Temporal Python 1.38 has no shieldable detached cancellation scope inside a cancelled activity, so a cooperative in-activity finalize cannot complete; guarding the writes on `processing` makes a concurrent cancel win without a compensation step (R8) |
| 2026-12-09 | The pinned/cached Temporal test-server is deferred out of the CI test job to Phase 02 (Phase 01 CI runs only Postgres + SeaweedFS with `-m integration`) | Phase 01 has no Temporal integration test to use it, so an unused service would be unverifiable; the test-server joins the job with the first Temporal test. Also recorded in the plan's decision log. |
| 2026-12-08 | Added `PostgreSQL` to the CI `licenses` allowlist (`.github/workflows/ci.yml`) | asyncpg (SQLAlchemy's async Postgres driver) is under the PostgreSQL License, SPDX `PostgreSQL`; the plan first mislabelled it Apache-2.0 |
| 2026-12-08 | Reviews follow the `small` profile in `docs/reviews/README.md` | Sized to the project; change it here and in that file if the project grows |
| 2026-12-08 | The project is licensed MIT | Owner's choice at setup. Revisit before inviting contributions or publishing a package. |
| 2026-12-08 | Commits use the owner's chosen address (a GitHub noreply address by default), set in the repository's local Git config | Keeps a personal address out of the history of a repository that may become public |
| 2026-12-08 | Agent harnesses: Claude Code (`ENABLED_HARNESSES` in `.agents/sync_agents.py`) | Owner's choice. Adding a harness is a one-line change plus the tooling table in `AGENTS.md`. |
| 2026-12-08 | The Claude Code deny list (`.claude/settings.json`) is in the first commit, before any other agent tooling | Guardrails exist before any agent works in the repository |
