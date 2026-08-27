"""Notes-policy acknowledgment — a forensic, per-user, versioned record that a
user was shown the notes-usage policy and accepted it.

One row per (user, policy version): an acceptance of an old version does not
satisfy a newer one, so a policy-text change (new version) forces re-acknowledgment.
The exact accepted text is snapshotted here so the record is self-contained.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from models.user import User


class NotesPolicyAcknowledgment(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "notes_policy_acknowledgments"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "policy_version", name="uq_notes_ack_user_version"
        ),
    )

    # SET NULL (not CASCADE) on user delete: this is a forensic/liability record
    # and must SURVIVE account deletion. The user's identity is snapshotted below
    # so the record stays human-readable ("email accepted policy vN at ts") even
    # after user_id is nulled.
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    # Identity snapshot, captured at acceptance time and re-affirmed at deletion,
    # so the trail is self-contained after the account is gone.
    user_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    user_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    policy_version: Mapped[str] = mapped_column(String(32))
    # Exact policy text the user accepted (snapshot, immutable record).
    policy_text: Mapped[str] = mapped_column(Text)

    user: Mapped[User | None] = relationship()

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<NotesPolicyAck user={self.user_id} v={self.policy_version}>"
