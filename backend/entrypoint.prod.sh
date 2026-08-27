#!/usr/bin/env bash
# Production entrypoint — fail-closed.
#
# On the serving path we (1) run the config preflight (refuses to boot on
# insecure config), (2) apply migrations, (3) load the methodology seed data
# (idempotent), (4) verify a root account exists, then (5) launch the server. Any
# admin/one-off command (e.g. create-root) still gets a migrated schema but
# bypasses the fail-closed gate so the instance can be bootstrapped.
set -euo pipefail

if [ "$#" -eq 0 ] || [ "$1" = "serve" ]; then
    echo "[capo] Verifying secure production configuration..."
    python -m preflight

    echo "[capo] Applying database migrations..."
    alembic upgrade head

    # Load the methodology catalogue (OWASP WSTG) so a fresh install has a
    # bootstrap-able methodology. Idempotent + version-aware: an already-seeded
    # DB is upserted in place (no duplicate methodologies/test cases/chains), so
    # this is safe on every restart. Without it a fresh box boots with an empty
    # methodology dropdown and no engagement can be bootstrapped.
    echo "[capo] Seeding methodology data (idempotent)..."
    python -m seeder

    echo "[capo] Verifying root account is bootstrapped..."
    python -m preflight --require-root

    echo "[capo] Starting API server (production)..."
    # --ws wsproto avoids importing the PyPI 'websockets' package (shadowed by the
    # local backend/websockets/ package). --proxy-headers so the client IP behind
    # Caddy is honoured (audit log / rate limits).
    #
    # --forwarded-allow-ips is the RFC1918 private ranges, NOT '*'. With '*' uvicorn
    # trusts the LEFTMOST X-Forwarded-For entry from ANY peer, so a client-supplied
    # header wins and the client IP (rate-limit key + audit source_ip) becomes
    # attacker-controlled. The API publishes NO host port in prod — only Caddy, on
    # the internal Docker network, can reach it — so the connecting peer is always a
    # private address, and trusting only those ranges means uvicorn honours Caddy's
    # authoritative header (see Caddyfile) while never trusting a public client to
    # set its own IP. Defense-in-depth on top of Caddy overwriting the header.
    exec uvicorn main:app \
        --host 0.0.0.0 \
        --port 8000 \
        --ws wsproto \
        --proxy-headers \
        --forwarded-allow-ips '10.0.0.0/8,172.16.0.0/12,192.168.0.0/16'
fi

# Admin / one-off command (create-root, alembic, …): ensure schema, then run it.
echo "[capo] Applying database migrations..."
alembic upgrade head
exec "$@"
