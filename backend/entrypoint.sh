#!/usr/bin/env bash
# Apply database migrations, then launch the API server.
set -euo pipefail

echo "[capo] Applying database migrations..."
alembic upgrade head

echo "[capo] Starting API server..."
# --ws wsproto avoids importing the PyPI 'websockets' package, which is shadowed
# by the local backend/websockets/ package on sys.path.
#
# NO --proxy-headers here: the dev stack publishes port 8000 directly to the host
# with NO reverse proxy in front, so the connecting peer already IS the real client
# and there is nothing trustworthy to read an X-Forwarded-For from. Enabling
# proxy-headers with a wildcard trust (as this used to) let any direct client spoof
# its own IP via the header — a fresh rate-limit budget and a forged audit
# source_ip. Prod runs behind Caddy and re-enables proxy-headers with a bounded
# trust list (see entrypoint.prod.sh).
exec uvicorn main:app \
    --host 0.0.0.0 \
    --port 8000 \
    --ws wsproto
