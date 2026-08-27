# Capo backend image.
# Build context is the repository root so we can copy the shared requirements.txt.
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install dependencies first for better layer caching.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Application code (the backend/ package contents land directly in /app).
COPY backend/ ./

# The human-facing methodology folder — the same files users download and
# re-import. The seeder reads these in place, so the image ships the published
# copy itself rather than a duplicate that could drift from it.
COPY methodologies/ ./methodologies/

# Run as an unprivileged user.
RUN useradd --create-home --uid 1000 capo \
    && chmod +x /app/entrypoint.sh /app/entrypoint.prod.sh \
    && chown -R capo:capo /app
USER capo

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(0) if urllib.request.urlopen('http://localhost:8000/healthz').status==200 else sys.exit(1)"

ENTRYPOINT ["/app/entrypoint.sh"]


# --- Test image -----------------------------------------------------------
# Adds dev/test dependencies on top of the production image. Built only for the
# `test` compose service; the production `base` stage stays lean.
FROM base AS test
USER root
COPY --chmod=0644 requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt
USER capo
ENTRYPOINT []
# `python -m pytest` puts /app on sys.path so top-level modules import cleanly.
CMD ["python", "-m", "pytest", "-q"]
