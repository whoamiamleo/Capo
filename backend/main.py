"""Capo API entrypoint.

Wires configuration, middleware, routers and the WebSocket layer into a single
FastAPI application via :func:`build_app`. Database schema is managed by Alembic
migrations, not created at startup.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from config import settings
from database import engine
from middleware import MaxBodySizeMiddleware, OriginCheckMiddleware
from ratelimit import RateLimitMiddleware
from routers import (
    audit_router,
    auth_router,
    coverage_router,
    engagements_router,
    instance_router,
    methodology_router,
    notes_policy_router,
    settings_router,
    users_router,
)
from websockets import coverage_ws_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Defense-in-depth backstop to the entrypoint preflight: even if the app is
    # launched directly (bypassing the production entrypoint), refuse to serve on
    # insecure config when ENFORCE_SECURE_CONFIG is set (production stack only).
    if settings.ENFORCE_SECURE_CONFIG:
        import preflight

        problems = preflight.config_problems()
        if problems:
            raise RuntimeError(
                "Refusing to start — insecure production configuration: "
                + "; ".join(problems)
            )
    # Fail fast if the database is unreachable at boot.
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    yield
    from services import mailer

    await mailer.drain()
    await engine.dispose()


def build_app() -> FastAPI:
    """Construct and configure the FastAPI application."""
    app = FastAPI(
        title=settings.PROJECT_NAME,
        description=settings.PROJECT_DESCRIPTION,
        version=settings.VERSION,
        lifespan=lifespan,
    )

    # Bound request body size (defends against memory-exhaustion DoS).
    app.add_middleware(
        MaxBodySizeMiddleware, max_body_bytes=settings.MAX_REQUEST_BODY_BYTES
    )

    # Refuse writes a browser marks as coming from another origin (CSRF).
    app.add_middleware(OriginCheckMiddleware)

    # General per-client rate limit (auth endpoints add a stricter dependency).
    app.add_middleware(RateLimitMiddleware)

    if settings.BACKEND_CORS_ORIGINS:
        # A wildcard origin combined with credentials is invalid and unsafe;
        # refuse to start rather than silently allowing it.
        if "*" in settings.BACKEND_CORS_ORIGINS:
            raise RuntimeError(
                "BACKEND_CORS_ORIGINS must list explicit origins, not '*', "
                "because credentials are allowed."
            )
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.BACKEND_CORS_ORIGINS,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    # REST API
    app.include_router(auth_router, prefix=settings.API_PREFIX)
    app.include_router(engagements_router, prefix=settings.API_PREFIX)
    app.include_router(methodology_router, prefix=settings.API_PREFIX)
    app.include_router(coverage_router, prefix=settings.API_PREFIX)
    app.include_router(users_router, prefix=settings.API_PREFIX)
    app.include_router(instance_router, prefix=settings.API_PREFIX)
    app.include_router(notes_policy_router, prefix=settings.API_PREFIX)
    app.include_router(settings_router, prefix=settings.API_PREFIX)
    app.include_router(audit_router, prefix=settings.API_PREFIX)

    # Real-time WebSocket endpoints (no version prefix).
    app.include_router(coverage_ws_router)

    @app.get("/", tags=["meta"])
    async def root() -> dict:
        return {
            "name": settings.PROJECT_NAME,
            "version": settings.VERSION,
            "tagline": "Every crew needs a Capo.",
            "docs": "/docs",
        }

    @app.get("/healthz", tags=["meta"])
    async def healthz() -> dict:
        """Liveness probe — process is up."""
        return {"status": "ok"}

    @app.get("/readyz", tags=["meta"])
    async def readyz() -> dict:
        """Readiness probe — database is reachable."""
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"status": "ready"}

    return app


app = build_app()
