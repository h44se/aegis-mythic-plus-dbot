FROM ghcr.io/astral-sh/uv:0.8.11-python3.12-bookworm-slim AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project

COPY src ./src
RUN uv sync --locked --no-dev --no-editable


FROM python:3.12.11-slim-bookworm AS runtime

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AEGIS_CONFIG_PATH=/app/config/bot.json \
    AEGIS_DATABASE_PATH=/data/aegis.db

RUN apt-get update \
    && apt-get install --yes --no-install-recommends sqlite3 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 aegis \
    && useradd --uid 10001 --gid aegis --no-create-home --home-dir /app aegis \
    && mkdir --parents /app/config /data \
    && chown aegis:aegis /data

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv

USER 10001:10001

VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD ["python", "-m", "aegis_mythic_plus_dbot.healthcheck"]

ENTRYPOINT ["aegis-bot"]
