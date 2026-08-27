"""Password-reset token.

A short-lived, single-use secret that authorises setting a new password without a
session. Deliberately the same shape and the same guarantees as the
email-verification token: the raw token exists only in the emailed link, at rest
we store just its SHA-256 hash, at most one is active per user (``user_id`` is
unique, so requesting a new link invalidates the previous one), consumption
deletes the row, and expiry is enforced against ``expires_at``.

It is a SEPARATE table rather than a `purpose` column on the verification token
because that table's uniqueness is per-user: sharing it would mean a reset request
silently invalidating a pending verification link, and vice versa. Two tables keep
the two lifecycles independent, which is what they are.

The window is deliberately shorter than verification's (see
``PASSWORD_RESET_EXPIRE_HOURS``): this token is a bearer credential for full
account takeover, so it is worth less time in an inbox than a "confirm your
address" link.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from models.user import User


class PasswordResetToken(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "password_reset_tokens"

    # One active token per user: a new request replaces the old row.
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        index=True,
    )
    # SHA-256 hex of the raw token. Unique so confirmation is an indexed lookup by
    # hash; the raw token is never persisted.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    user: Mapped[User] = relationship(back_populates="password_reset_tokens")

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<PasswordResetToken user_id={self.user_id} expires_at={self.expires_at}>"
