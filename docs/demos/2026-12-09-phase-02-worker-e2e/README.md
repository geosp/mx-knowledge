# Phase 02 manual check · durable ingestion through the shipped worker image

- **Result:** pass (after one rollout gap found and fixed — see Observations).
- **Machine:** x86_64 GNU/Linux, no GPU.
- **Versions:** commit `3c53eb4` + the compose namespace fix under test; worker image
  `python:3.12-slim` built by the repo `Dockerfile` (non-editable, P02-R3-M3);
  `temporalio` 1.38.0; Temporal Server 1.29.1 (pinned auto-setup digest);
  PostgreSQL 16.16 (pgvector/pg16); SeaweedFS 4.53.
- **Who ran it:** agent, delegated by the owner in the phase-close session.

## Commands

Dev stack up (`docker/.env` supplies credentials), worker rebuilt from the current
Dockerfile:

```bash
docker compose --env-file docker/.env up -d --build worker
```

Schema current in the stack's Postgres (already migrated to `head` by the
integration suite; `alembic check` clean). Driver on the host against the live
stack (Temporal `localhost:7233`, ns `mx-knowledge`, queue `mx-ingestion`),
activities executing **inside the worker container**:

```bash
set -a && . docker/.env && set +a
uv run python /tmp/kilo/demo_phase02.py
```

Input: one fixed Markdown payload (~90 bytes, text only) staged through
`IngestionService.stage_and_start` with idempotency key `demo-phase-02`; the
driver then awaited the workflow result and read the stored job, row counts, and
one FTS match. No inference configured anywhere (R11).

## Observations

- First run **failed**: `StartFailedError … Namespace mx-knowledge is not found`,
  and the compose worker showed `RuntimeError: Worker validation failed: Namespace
  mx-knowledge was not found` with `RestartCount=9` — **the Compose worker had
  been crash-looping ever since Phase 02 added it**: auto-setup provisions only
  the built-in `default` namespace; the dev stack never registered the app one.
- Fixed in `docker-compose.yml`: one-shot `temporal-namespace` sidecar
  (describe-then-create, idempotent, `ExitCode=0` on re-run) gating the worker via
  `service_completed_successfully`. After it, the worker container stays up
  (`Running=true`; the 9 restarts all predate the namespace registration).
- Re-run: `submitted: started=True state=queued` → workflow completed →
  `final: state=ready counts={'artifact': 1, 'knowledge_item': 1,
  'content_version': 1, 'content_chunk': 1} fts_hits=1` (`DEMO OK`).
- P02-R3-M3 live-verified: the image that ran the activities is the new
  `--no-editable` build (package under `/app/.venv`, no `/app/src`); the build
  stage's import smoke also passed during `--build`.
