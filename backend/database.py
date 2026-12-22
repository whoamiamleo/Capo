"""Database engine, session management and declarative base.

Uses SQLAlchemy 2.0 in fully asynchronous mode (asyncpg driver), which suits
Capo's real-time, WebSocket-driven workload.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from datetime import datetime

from sqlalchemy import DateTime, func
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.pool import NullPool

from config import settings

# --- Engine & session factory ---------------------------------------------
# Under TESTING we use NullPool so connections are never reused across the
# per-test event loops pytest-asyncio creates (which would otherwise raise
# "attached to a different loop"); production keeps a real pool.
if settings.TESTING:
    engine = create_async_engine(
        settings.DATABASE_URL,
        echo=settings.DB_ECHO,
        poolclass=NullPool,
        future=True,
    )
else:
    engine = create_async_engine(
        settings.DATABASE_URL,
        echo=settings.DB_ECHO,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_pre_ping=True,
        future=True,
    )

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


# --- Reusable mixins -------------------------------------------------------
class UUIDMixin:
    """Adds a UUID primary key."""

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4,
    )


class TimestampMixin:
    """Adds audit timestamps maintained by the database."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


# --- FastAPI dependency ----------------------------------------------------
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Yield a transactional database session.

    Commits on success, rolls back on error, and always closes the session.
    Routes take it as ``Depends(get_db, scope="function")`` so the commit
    finishes before the response is sent. With FastAPI's default request scope
    it would run after, and a client could read its own write as missing.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
