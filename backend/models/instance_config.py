"""Instance-level configuration.

Capo is single-tenant: the deployment *is* the company, so instance-wide settings
(currently just the company name) live in one row shared by everyone — never on
the User. A CHECK constraint pins this table to a single row.
"""

from __future__ import annotations

from sqlalchemy import Boolean, CheckConstraint, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from database import Base, TimestampMixin

SINGLETON_ID = 1


class InstanceConfig(TimestampMixin, Base):
    __tablename__ = "instance_config"
    __table_args__ = (
        CheckConstraint(f"id = {SINGLETON_ID}", name="ck_instance_config_singleton"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=SINGLETON_ID)
    company: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Whether the notes-usage policy is enforced (reminder + ack gate + write
    # gate). Root-configurable from the Settings screen; defaults to enabled so a
    # fresh instance is locked down, not open.
    notes_policy_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    # Registration email-domain allowlist (list of exact, normalized domains).
    # NULL means "unset" → the read path falls back to the config default, so a
    # fresh instance is never wide open. Root-configurable from the Settings screen.
    allowed_registration_domains: Mapped[list[str] | None] = mapped_column(
        JSONB, nullable=True
    )
    # Registration explicit-email allowlist (list of exact, normalized addresses).
    # An email may register if its DOMAIN is on the domain allowlist OR its exact
    # ADDRESS is on this list. NULL/empty means "no addresses individually allowed"
    # — there is no fallback default (unlike domains). Root-configurable.
    allowed_registration_emails: Mapped[list[str] | None] = mapped_column(
        JSONB, nullable=True
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"<InstanceConfig company={self.company!r} "
            f"notes_policy_enabled={self.notes_policy_enabled!r}>"
        )
