"""Email-verification token.

A short-lived, single-use secret proving control of a registration email. The
raw token is only ever in the emailed link; at rest we store just its SHA-256
hash, so a database read cannot yield a usable token. At most one active token
per user (``user_id`` is unique) — requesting a new verification email replaces
any prior token, invalidating it. Consumption deletes the row (single-use), and
expiry is enforced against ``expires_at``.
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


class EmailVerificationToken(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "email_verification_tokens"

    # One active token per user: a new request replaces the old row.
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        index=True,
    )
    # SHA-256 hex of the raw token. Unique so verification is an indexed lookup by
    # hash; the raw token is never persisted.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    user: Mapped[User] = relationship(back_populates="verification_tokens")

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<EmailVerificationToken user_id={self.user_id} expires_at={self.expires_at}>"
