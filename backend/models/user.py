"""User model — a member of the crew working an engagement."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base, TimestampMixin, UUIDMixin
from models.enums import UserRole, pg_enum

if TYPE_CHECKING:
    from models.coverage_item import CoverageItem
    from models.credential import Credential
    from models.email_verification import EmailVerificationToken
    from models.engagement_member import EngagementMember
    from models.password_reset import PasswordResetToken


class User(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        # At most one root, ever (migration 0002). The CLI is the only path that
        # writes the role, and this is its backstop.
        Index(
            "uq_users_single_root",
            "role",
            unique=True,
            postgresql_where=text("role = 'root'"),
        ),
    )

    name: Mapped[str] = mapped_column(String(255), index=True)
    role: Mapped[UserRole] = mapped_column(
        pg_enum(UserRole, "user_role"),
        default=UserRole.CONSULTANT,
    )
    # Account is disabled until the email is verified. Defaults to false so a
    # freshly-registered account can do nothing (no login, no session) until the
    # verification link is used. Never client-settable.
    is_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Session-revocation counter. Every minted access token carries the value
    # current at login as its ``ver`` claim; each authenticated request rejects a
    # token whose ``ver`` no longer matches. Incrementing this revokes all of the
    # user's outstanding tokens server-side at once. Logout, password reset and
    # password change bump it. Role change and deletion do not need to, because
    # every request re-reads the user from the database.
    token_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )

    # Authentication credentials (local password and/or external identities).
    credentials: Mapped[list[Credential]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    # Engagement memberships (the user's access grants).
    memberships: Mapped[list[EngagementMember]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    # Pending email-verification token (at most one active per user).
    verification_tokens: Mapped[list[EmailVerificationToken]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    # Pending password-reset token (at most one active per user). Deleting the user
    # takes any outstanding reset link with it.
    password_reset_tokens: Mapped[list[PasswordResetToken]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    # Coverage items currently assigned to this user.
    assigned_items: Mapped[list[CoverageItem]] = relationship(
        back_populates="assignee",
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<User {self.name} ({self.role})>"
