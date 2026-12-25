# Build stage: has uv and caches, none of which reach the final image.
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
# Dependencies first: this slow layer is reused until uv.lock changes.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.12-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN useradd --create-home app && mkdir -p data/uploads models && chown -R app:app data models
COPY --from=build /app/.venv ./.venv
COPY alembic.ini ./
COPY alembic ./alembic
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 FASTEMBED_CACHE_PATH=/app/models
USER app
EXPOSE 8000
# The worker uses the same image with: arq specdesk.worker.WorkerSettings
# Both containers must mount the same volume at /app/data.
CMD ["uvicorn", "--factory", "specdesk.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
