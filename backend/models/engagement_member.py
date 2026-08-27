"""EngagementMember model — the authorization boundary.

Membership of an engagement is the sole basis for access to that engagement and
its child objects (coverage items, etc.). A composite primary key enforces that
a user appears at most once per engagement.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base, TimestampMixin
from models.enums import EngagementRole, pg_enum

if TYPE_CHECKING:
    from models.engagement import Engagement
    from models.user import User


class EngagementMember(TimestampMixin, Base):
    __tablename__ = "engagement_members"

    engagement_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("engagements.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    role: Mapped[EngagementRole] = mapped_column(
        pg_enum(EngagementRole, "engagement_role"),
        default=EngagementRole.MEMBER,
    )
    # The per-engagement management right: may add/remove members and grant or
    # revoke this right. Distinct from ``role`` (a descriptive label) and never
    # implied by it — granting management is always explicit and opt-in. Global
    # admins manage every engagement irrespective of this flag.
    is_manager: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )

    engagement: Mapped[Engagement] = relationship(back_populates="members")
    user: Mapped[User] = relationship(back_populates="memberships")

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<EngagementMember eng={self.engagement_id} user={self.user_id}>"
