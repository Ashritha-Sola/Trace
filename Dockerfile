# Trace · UC04 Temporal Emergence — FastAPI backend + static frontend in one image.
# Standalone it uses SQLite in /app/.state; docker-compose.yml adds PostgreSQL via DATABASE_URL.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src \
    APP_PORT=8080 \
    TRACE_DATA_DIR=/app/src/data \
    TRACE_STATE_DIR=/app/.state

WORKDIR /app

# Dependencies first for layer caching (pytest is included so tests run inside the image, offline)
COPY code/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

COPY code/pytest.ini ./pytest.ini
COPY code/src ./src
COPY code/test ./test

RUN useradd --create-home --uid 10001 trace \
    && mkdir -p /app/.state \
    && chown -R trace:trace /app
USER trace

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('APP_PORT', '8080'), timeout=4)" || exit 1

CMD ["sh", "-c", "exec uvicorn backend.app.main:app --host 0.0.0.0 --port ${APP_PORT:-8080}"]
