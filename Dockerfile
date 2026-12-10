# mx-knowledge application image. The worker runs this; the Phase 03 API service
# reuses it with a different command. Built with uv from the committed lockfile so
# the image and CI resolve the identical dependency set.

FROM python:3.12-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
# Install only the runtime dependency set (no dev tools), from the lockfile.
# --no-editable builds and installs the project as a real distribution into the venv
# rather than a .pth pointing at /app/src: the runtime stage copies ONLY the venv, so
# an editable install there would dangle and `import mx_knowledge` would fail (P02-R3-M3).
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.12-slim
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# Smoke check: the copied venv must be self-sufficient - it imports the worker entry
# and its command line, and the API factory (instantiating mx_knowledge.api.main needs
# service credentials, so the factory module is what must import cleanly here).
RUN python -c "import mx_knowledge.workers.ingestion_worker as w; w.ingest_queue('x'); import mx_knowledge.api.app as api; assert callable(api.create_app); import sys; sys.exit(0)"
# Default command is the ingestion worker; the API service overrides it with uvicorn.
CMD ["python", "-m", "mx_knowledge.workers.ingestion_worker"]
