"""Ending a user's sessions and outstanding reset links.

``token_version`` is the revocation counter every session token carries. It is
incremented in SQL (``SET token_version = token_version + 1``), never by writing
back a value computed in Python, so two concurrent bumps can never collapse into
one and leave a session alive that one of them meant to end.
"""

from __future__ import annotations

from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from models.password_reset import PasswordResetToken
from models.user import User


async def revoke_sessions(db: AsyncSession, user: User) -> int:
    """End every session minted for ``user`` so far. Returns the new version,
    which is also set on ``user`` so a caller can mint a fresh token at it."""
    new_version = (
        await db.execute(
            update(User)
            .where(User.id == user.id)
            .values(token_version=User.token_version + 1)
            .returning(User.token_version)
            .execution_options(synchronize_session=False)
        )
    ).scalar_one()
    set_committed_value(user, "token_version", new_version)
    return new_version


async def drop_reset_links(db: AsyncSession, user_id) -> None:
    """Invalidate any password-reset link still waiting in the user's inbox. Run
    whenever the password changes by any route, so an old link cannot undo it."""
    await db.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id == user_id))


async def password_changed(db: AsyncSession, user: User) -> int:
    """Everything that follows a new password: sessions end, reset links die."""
    await drop_reset_links(db, user.id)
    return await revoke_sessions(db, user)
