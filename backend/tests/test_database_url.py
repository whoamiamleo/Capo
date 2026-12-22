"""The database DSN must carry any password, and any user name, intact.

A hand-written .env.prod may hold a password with URL metacharacters such as
"@", "/", ":", "#", "?" or "%". Placed raw into the DSN they split it in the
wrong place, so the API connects to the wrong host or fails to start, and
Alembic's config parser rejects a lone "%".
"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import asyncpg
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from config import Settings, settings

BACKEND_DIR = Path(__file__).resolve().parents[1]
AWKWARD = "p@ss:w/rd#?%25&x$y %"


@pytest.mark.parametrize(
    "password", [AWKWARD, "plain", "a@b", "a/b", "a:b", "a#b", "a?b", "100%", "%41"]
)
def test_password_survives_the_dsn(password):
    s = Settings(POSTGRES_PASSWORD=password, POSTGRES_HOST="db", POSTGRES_PORT=5432)
    url = make_url(s.DATABASE_URL)
    assert url.password == password
    assert url.host == "db"
    assert url.port == 5432
    assert url.database == s.POSTGRES_DB
    assert url.username == s.POSTGRES_USER


async def _make_role(name: str, password: str) -> None:
    conn = await asyncpg.connect(
        user=settings.POSTGRES_USER,
        password=settings.POSTGRES_PASSWORD,
        host=settings.POSTGRES_HOST,
        port=settings.POSTGRES_PORT,
        database=settings.POSTGRES_DB,
    )
    try:
        # A role name and password cannot be bound as parameters in DDL. Both
        # are fixed here, and the password's quotes are doubled.
        quoted = password.replace("'", "''")
        await conn.execute(f'CREATE ROLE "{name}" LOGIN PASSWORD \'{quoted}\'')
        # The suite recreates the public schema, which drops the default USAGE
        # grant, so the role needs it to see alembic_version.
        await conn.execute(f'GRANT USAGE ON SCHEMA public TO "{name}"')
        await conn.execute(f'GRANT SELECT ON alembic_version TO "{name}"')
    finally:
        await conn.close()


async def _drop_role(name: str) -> None:
    conn = await asyncpg.connect(
        user=settings.POSTGRES_USER,
        password=settings.POSTGRES_PASSWORD,
        host=settings.POSTGRES_HOST,
        port=settings.POSTGRES_PORT,
        database=settings.POSTGRES_DB,
    )
    try:
        await conn.execute(f'REVOKE ALL ON alembic_version FROM "{name}"')
        await conn.execute(f'REVOKE ALL ON SCHEMA public FROM "{name}"')
        await conn.execute(f'DROP ROLE IF EXISTS "{name}"')
    finally:
        await conn.close()


async def test_app_and_alembic_connect_with_an_awkward_password():
    role = f"awkward_{uuid.uuid4().hex[:8]}"
    await _make_role(role, AWKWARD)
    try:
        s = Settings(POSTGRES_USER=role, POSTGRES_PASSWORD=AWKWARD)
        eng = create_async_engine(s.DATABASE_URL, poolclass=NullPool)
        try:
            async with eng.connect() as conn:
                assert (await conn.execute(text("SELECT current_user"))).scalar() == role
        finally:
            await eng.dispose()

        # Alembic, as the production entrypoint runs it.
        env = {**os.environ, "POSTGRES_USER": role, "POSTGRES_PASSWORD": AWKWARD}
        done = subprocess.run(  # noqa: S603  (fixed argv, no shell)
            [sys.executable, "-m", "alembic", "current"],
            cwd=BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert done.returncode == 0, done.stderr[-2000:]
        assert "(head)" in done.stdout, (done.stdout, done.stderr[-1500:])
    finally:
        await _drop_role(role)
