# Phase 03 manual check · full slice over HTTP (task 3.1)

- **Result:** pass (twice, reproducible).
- **Machine:** x86_64 GNU/Linux, no GPU.
- **Versions:** code verified `460d18d` (+ the demo record added by this commit);
  API image built from the repo `Dockerfile` (`python:3.12-slim`, `--no-editable`);
  FastAPI 0.166.0, uvicorn 0.56.0, SQLAlchemy 2.1.10; PostgreSQL 16.16
  (pgvector/pg16); Temporal Server 1.29.1 (pinned auto-setup digest); SeaweedFS 4.53.
- **Who ran it:** agent, delegated by the owner in the phase-close session.

## Commands

Dev stack up with the new API service (image rebuilt from the current branch),
schema already at `head` from the integration suite:

```bash
docker compose --env-file docker/.env up -d --build api worker
```

The demo itself - stdlib Python, no venv, entirely over HTTP against
`http://127.0.0.1:8000`:

```bash
python3 docs/demos/2026-12-09-phase-03-api-http-e2e/demo.py
```

Input: one fixed `text/plain` and one fixed `text/markdown` payload (~100 bytes
each), per-run knowledge base and per-run idempotency keys. No inference or
embedding endpoint is configured anywhere (R11).

## Observations

- Flow as recorded: base created (201) → text import 202 → Markdown import 202
  → first status poll showed `queued`, then both settled `ready` (progress
  observable, R9) → item list `total=2` → `GET /v1/search?q=heliograph&limit=5`
  returned both chunks ranked, each hit carrying chunk text, knowledge-item and
  content-version ids (R15) → `GET /v1/chunks/{id}` text and `(start_offset,
  end_offset)` matched the hit exactly, and `native_unit` was `None` - nothing
  invented for a text import (R3).
- All thirteen checks printed `[ok]`; exit 0. Re-ran from scratch: second
  `DEMO OK`, exit 0.
- One script-only fix during authoring (an error-body helper), not a product
  defect; the API path itself was green on first execution.
