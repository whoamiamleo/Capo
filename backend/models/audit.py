"""Security audit log — append-only, root-readable forensic record.

Captures security-significant events only (auth, privilege/user-management,
registration front-door, governance, abuse signals) — never routine engagement
work. Records are written once and NEVER modified or deleted; there is no
mutation API. Actor/target are stored as a bare user id PLUS an identity snapshot
(email + name) and deliberately carry NO foreign key, so a record stays fully
attributable after the referenced account is deleted.
"""

from __future__ import annotations

from enum import Enum

from sqlalchemy import Index, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from database import Base, TimestampMixin, UUIDMixin


class AuditEventType(str, Enum):
    """The closed set of security-significant events. Stored as a string (not a
    native DB enum) so new event types need no schema migration."""

    # Auth
    LOGIN_SUCCESS = "login_success"
    LOGIN_FAILURE = "login_failure"
    LOGOUT = "logout"
    # Privilege / user management
    ROLE_CHANGE = "role_change"
    USER_CREATED = "user_created"
    USER_DELETED = "user_deleted"
    # Engagement governance
    OWNERSHIP_TRANSFERRED = "ownership_transferred"
    MEMBER_ADDED = "member_added"
    MEMBER_REMOVED = "member_removed"
    MANAGER_GRANTED = "manager_granted"
    MANAGER_REVOKED = "manager_revoked"
    ENGAGEMENT_DELETED = "engagement_deleted"
    # Registration front door
    REGISTRATION_ALLOWED = "registration_allowed"
    REGISTRATION_DUPLICATE = "registration_duplicate"
    REGISTRATION_REJECTED = "registration_rejected"
    EMAIL_VERIFIED = "email_verified"
    VERIFICATION_RESENT = "verification_resent"
    EMAIL_SEND_FAILED = "email_send_failed"
    # Password recovery. Stored as strings, so these needed no migration.
    PASSWORD_RESET_REQUESTED = "password_reset_requested"
    VERIFICATION_LINK_ISSUED = "verification_link_issued"
    PASSWORD_RESET = "password_reset"
    PASSWORD_CHANGED = "password_changed"
    # Governance
    SETTINGS_CHANGED = "settings_changed"
    CREATE_ROOT = "create_root"
    # Shared catalogue (methodologies / test cases) — instance-admin only.
    CATALOGUE_CHANGED = "catalogue_changed"
    # Abuse signal
    RATE_LIMIT_TRIGGERED = "rate_limit_triggered"


class AuditOutcome(str, Enum):
    SUCCESS = "success"
    FAILURE = "failure"
    REJECTED = "rejected"


class AuditLogEntry(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "audit_log"
    __table_args__ = (
        Index("ix_audit_log_event_type", "event_type"),
        Index("ix_audit_log_actor_user_id", "actor_user_id"),
        Index("ix_audit_log_created_at", "created_at"),
    )

    event_type: Mapped[str] = mapped_column(String(64))
    # Actor — the principal who performed the action. NO foreign key: the id is a
    # historical reference, and the email/name snapshot keeps the record readable
    # after the account is deleted. Null actor = system/CLI or unauthenticated.
    actor_user_id: Mapped[UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    actor_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    actor_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Target — the affected user/entity, snapshotted the same way.
    target_user_id: Mapped[UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    target_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    target_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)
    source_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Event-specific structured context (old→new role, rejected domain, which
    # setting changed, rate-limit bucket, …).
    detail: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<AuditLogEntry {self.event_type} actor={self.actor_email} at={self.created_at}>"
