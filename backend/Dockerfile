# FPA-QA-012: exact version tag (digest unavailable offline; see
# docs/DEPENDENCY-AUDIT.md). Bump deliberately, with lockfile review.
FROM python:3.15.3-slim
WORKDIR /app
# Pinned runtime-only lockfile (exact versions, no pytest/httpx dev deps).
# Loose requirements.txt is never installed in the image: builds must be
# reproducible and ship only what was tested (see requirements.runtime.lock.txt).
COPY requirements.runtime.lock.txt .
RUN pip install --no-cache-dir -r requirements.runtime.lock.txt
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini .
ENV STORAGE_DIR=/data/storage PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# Run as non-root; storage volume must be writable by this user.
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /data/storage \
    && chown -R appuser:appuser /app /data/storage
USER appuser
VOLUME ["/data/storage"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health')"
# SEC-FPA-007: migrations are NOT run here. The compose `migrate` service
# runs `alembic upgrade head` as fpa_migrator before `api` starts; the api
# connects as fpa_app (no DDL) and schema_guard refuses to boot off-head.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
