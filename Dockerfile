# mx-knowledge application image. The worker runs this; the Phase 03 API service
# reuses it with a different command. Built with uv from the committed lockfile so
# the image and CI resolve the identical dependency set.

FROM python:3.12-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
# Install only the runtime dependency set (no dev tools), from the lockfile.
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev

FROM python:3.12-slim
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# Default command is the ingestion worker; override for the API service.
CMD ["python", "-m", "mx_knowledge.workers.ingestion_worker"]
