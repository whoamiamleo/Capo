"""Credential model — authentication material, separated from User identity.

Keeping credentials in their own table (rather than putting a password hash on
``User``) is the seam that lets an external identity provider (OIDC/SSO) be
added later as a new :class:`CredentialType` without touching the User model.
A user may have several credentials (e.g. a local password plus an OIDC link).
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base, TimestampMixin, UUIDMixin
from models.enums import CredentialType, pg_enum

if TYPE_CHECKING:
    from models.user import User


class Credential(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "credentials"
    __table_args__ = (
        # An identifier is unique per mechanism (e.g. one local account per email,
        # one OIDC subject per issuer once providers are added).
        UniqueConstraint("type", "identifier", name="uq_credential_type_identifier"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
    )
    type: Mapped[CredentialType] = mapped_column(
        pg_enum(CredentialType, "credential_type"),
    )
    # Login handle for this mechanism: email for LOCAL, subject for OIDC.
    identifier: Mapped[str] = mapped_column(String(320), index=True)
    # argon2id hash for LOCAL credentials; NULL for external mechanisms.
    secret: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # Issuer/provider for external credentials; NULL for LOCAL.
    provider: Mapped[str | None] = mapped_column(String(255), nullable=True)

    user: Mapped[User] = relationship(back_populates="credentials")

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Credential {self.type}:{self.identifier}>"
