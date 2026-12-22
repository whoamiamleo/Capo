# Capo backend image.
# Build context is the repository root so we can copy the shared requirements.txt.
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Pick up Debian security fixes that the upstream tag has not been rebuilt with.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

# Install dependencies first for better layer caching.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Application code (the backend/ package contents land directly in /app). The
# test suite is not part of the production image. The test stage adds it.
COPY backend/ ./
RUN rm -rf /app/tests

# The human-facing methodology folder — the same files users download and
# re-import. The seeder reads these in place, so the image ships the published
# copy itself rather than a duplicate that could drift from it.
COPY methodologies/ ./methodologies/

# Run as an unprivileged user. The code stays owned by root and read-only to
# that user, so a compromised process cannot rewrite the application. The mode
# is set here rather than taken from the build context, whose files may carry
# any permissions.
RUN useradd --create-home --uid 1000 capo \
    && chmod -R u=rwX,go=rX /app \
    && chmod 0755 /app/entrypoint.sh /app/entrypoint.prod.sh
USER 1000

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0) if urllib.request.urlopen('http://localhost:8000/healthz').status==200 else sys.exit(1)"]

ENTRYPOINT ["/app/entrypoint.sh"]


# --- Test image -----------------------------------------------------------
# Adds dev/test dependencies on top of the production image. Built only for the
# `test` compose service; the production `base` stage stays lean.
FROM base AS test
USER root
COPY --chmod=0644 requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY backend/tests/ ./tests/
# The proxy guard in tests/test_proxy_trust.py reads the production Caddyfile.
COPY deploy/Caddyfile /deploy/Caddyfile
RUN chmod -R u=rwX,go=rX /app/tests /deploy
# /app is read-only to the test user, so ruff keeps its cache elsewhere.
ENV RUFF_CACHE_DIR=/tmp/.ruff_cache
USER 1000
ENTRYPOINT []
# `python -m pytest` puts /app on sys.path so top-level modules import cleanly.
CMD ["python", "-m", "pytest", "-q"]
