FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY src ./src
COPY migrations ./migrations
COPY scripts ./scripts

RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir ".[gcs]" \
    && useradd --create-home --uid 10001 omnivex \
    && chown -R omnivex:omnivex /app

USER 10001:10001

EXPOSE 8080

CMD ["sh", "-c", "exec uvicorn omnivex.api:app --host 0.0.0.0 --port ${PORT:-8080}"]
