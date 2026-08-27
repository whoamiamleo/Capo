"""Shared pytest fixtures.

The suite runs against a dedicated ``capo_test`` Postgres database (the app
requires Postgres for JSONB/native enums/UUID, so SQLite is not an option).

The schema is built ONCE per session by running the Alembic migrations, not by
``Base.metadata.create_all``. Those two do not agree. The migrations carry
server-side defaults, named unique constraints on the token tables, and explicit
constraint names that the model metadata does not, so a create_all schema is not
the schema production runs on. Building from the migrations means the suite
tests what actually ships, and a broken migration fails the suite instead of
sailing through it.

Per-test isolation comes from each test using freshly registered users, since
authorization is per-user, so a new user sees only its own data regardless of
what other tests created.
"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from types import SimpleNamespace

import asyncpg
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

import models  # noqa: F401  (registers every model, and so every enum, for import side effects)
from config import settings
from database import engine
from main import app

# backend/ — the directory holding alembic.ini and the alembic/ script tree.
BACKEND_DIR = Path(__file__).resolve().parents[1]

API = settings.API_PREFIX
DEFAULT_PASSWORD = "correct-horse-battery-staple"


async def _ensure_database() -> None:
    """Create the test database if it does not already exist."""
    sys_conn = await asyncpg.connect(
        user=settings.POSTGRES_USER,
        password=settings.POSTGRES_PASSWORD,
        host=settings.POSTGRES_HOST,
        port=settings.POSTGRES_PORT,
        database="postgres",
    )
    try:
        exists = await sys_conn.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1", settings.POSTGRES_DB
        )
        if not exists:
            await sys_conn.execute(f'CREATE DATABASE "{settings.POSTGRES_DB}"')
    finally:
        await sys_conn.close()


async def _reset_schema() -> None:
    """Drop every object so the migrations run against an empty database.

    Dropping the schema itself (rather than the metadata's tables) also clears
    the enum types and the ``alembic_version`` table, so the upgrade always
    starts from base and can never half-apply onto a previous run's leftovers.
    """
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
    await engine.dispose()


def _apply_migrations() -> None:
    """Build the schema by running the migrations, exactly as production does.

    This is the whole point of the session setup. The schema under test is the
    migration's output, so the migration is exercised on every run.
    """
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    # Absolute, so the script tree resolves no matter what the working directory is.
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session", autouse=True)
def _db_setup() -> None:
    assert settings.TESTING, "Tests must run with TESTING=true (see compose 'test' service)"
    # Belt and braces on top of TESTING. The reset below is destructive, so it
    # must never be pointed at a database that is not the disposable test one.
    assert settings.POSTGRES_DB.endswith("_test"), (
        f"Refusing to reset {settings.POSTGRES_DB!r}: the test database name must end in '_test'"
    )
    asyncio.run(_ensure_database())
    asyncio.run(_reset_schema())
    _apply_migrations()
    yield


@pytest_asyncio.fixture
async def client() -> AsyncClient:
    """Unauthenticated client."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest_asyncio.fixture
async def make_user():
    """Factory returning an authenticated client + identity for a fresh user.

    Returns a SimpleNamespace(client, id, email, password, role). Each user has
    its own cookie jar, so multiple users can be driven independently in one
    test. The default role is ``lead`` (the common case: someone who can create
    an engagement); pass ``role`` for ``consultant`` or ``admin``. Since role is
    never client-settable, any role above ``consultant`` is applied via the DB
    after registration (standing in for an admin's deliberate promotion).
    """
    clients: list[AsyncClient] = []

    async def _make(role: str | None = None) -> SimpleNamespace:
        requested = role or "lead"
        # Registration ALWAYS mints a consultant — role is never client-settable.
        # Any role above consultant is applied out-of-band here (simulating an
        # admin's deliberate promotion via the role-management endpoint), so
        # tests can obtain leads/admins without a self-service escalation path.
        # crew.internal is the baseline allowed domain for the test environment
        # (set via REGISTRATION_ALLOWED_DOMAINS on the compose `test` service — the
        # product ships no default domain), so fresh test users register against an
        # allowed domain.
        email = f"{uuid.uuid4().hex}@crew.internal"
        payload = {"name": "Tester", "email": email, "password": DEFAULT_PASSWORD}
        c = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        clients.append(c)
        r = await c.post(f"{API}/auth/register", json=payload)
        assert r.status_code == 201, r.text
        # Registration answers generically and names no account (non-enumeration),
        # so the id is read from the DB rather than the response.
        from helpers import user_id_for

        user_id = await user_id_for(email)
        # Accounts register unverified (login-gated); verify out-of-band so the
        # user can obtain a session, standing in for clicking the email link.
        from helpers import set_verified

        await set_verified(user_id)
        if requested != "consultant":
            from helpers import set_role

            await set_role(user_id, requested)
        r = await c.post(
            f"{API}/auth/login", json={"email": email, "password": DEFAULT_PASSWORD}
        )
        assert r.status_code == 200, r.text
        me = await c.get(f"{API}/auth/me")
        return SimpleNamespace(
            client=c,
            id=me.json()["id"],
            email=email,
            password=DEFAULT_PASSWORD,
            role=me.json()["role"],
        )

    yield _make
    for c in clients:
        await c.aclose()


@pytest_asyncio.fixture
async def root_env():
    """Zero-root slate for create-root tests. The shared test DB may hold leftover
    root rows from role-actor tests; demote any roots before and after so the CLI
    sees a clean, root-free instance."""
    from sqlalchemy import update

    from database import AsyncSessionLocal
    from models.enums import UserRole
    from models.user import User

    async def _demote():
        async with AsyncSessionLocal() as session:
            await session.execute(
                update(User).where(User.role == UserRole.ROOT).values(role=UserRole.CONSULTANT)
            )
            await session.commit()

    await _demote()
    yield
    await _demote()


@pytest_asyncio.fixture
async def reset_instance_config():
    """The instance_config row is a shared singleton; clear it around tests that
    mutate instance settings (notes-policy enablement / company) so the default
    (notes policy enabled) is restored and nothing leaks across tests."""
    from database import AsyncSessionLocal
    from models.instance_config import SINGLETON_ID, InstanceConfig

    async def _clear():
        async with AsyncSessionLocal() as session:
            row = await session.get(InstanceConfig, SINGLETON_ID)
            if row is not None:
                await session.delete(row)
                await session.commit()

    await _clear()
    yield
    await _clear()


@pytest.fixture
def reset_rate_limiter():
    """Clear in-memory rate-limit state before and after a test."""
    from ratelimit import limiter

    limiter._hits.clear()
    yield limiter
    limiter._hits.clear()


@pytest_asyncio.fixture
async def db_session():
    """A committing database session for seeding test data directly."""
    from database import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        yield session
