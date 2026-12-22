"""Engagement model — a single client assessment."""

from __future__ import annotations

import uuid
from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base, TimestampMixin, UUIDMixin
from models.enums import AppComplexity, EngagementStatus, EngagementType, pg_enum

if TYPE_CHECKING:
    from models.coverage_item import CoverageItem
    from models.engagement_member import EngagementMember
    from models.user import User


class Engagement(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "engagements"
    __table_args__ = (
        # Backstops for the API's own rules (migration 0002).
        CheckConstraint(
            "start_date IS NULL OR end_date IS NULL OR end_date >= start_date",
            name="ck_engagements_dates",
        ),
        CheckConstraint(
            "scope IS NULL OR CASE WHEN jsonb_typeof(scope) = 'array' "
            "THEN jsonb_array_length(scope) <= 500 ELSE false END",
            name="ck_engagements_scope_size",
        ),
    )

    client_name: Mapped[str] = mapped_column(String(255), index=True)
    engagement_type: Mapped[EngagementType] = mapped_column(
        pg_enum(EngagementType, "engagement_type"),
    )
    # Free-form list of in-scope targets (hosts, URLs, CIDRs, app names).
    scope: Mapped[list] = mapped_column(JSONB, default=list)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[EngagementStatus] = mapped_column(
        pg_enum(EngagementStatus, "engagement_status"),
        default=EngagementStatus.PLANNING,
        index=True,
    )
    # Budget in person-hours.
    time_budget: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Target methodology coverage as a percentage (0-100).
    coverage_goal: Mapped[int | None] = mapped_column(Integer, nullable=True)
    app_complexity: Mapped[AppComplexity | None] = mapped_column(
        pg_enum(AppComplexity, "app_complexity"),
        nullable=True,
    )
    # The user who created the engagement (its owner). Nullable + SET NULL so a
    # deleted account never cascades away the engagement and its coverage data.
    # The creator is also seeded as the engagement's first manager; this column
    # records ownership independently of the (mutable) membership rows.
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    creator: Mapped[User | None] = relationship(foreign_keys=[created_by])

    coverage_items: Mapped[list[CoverageItem]] = relationship(
        back_populates="engagement",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    members: Mapped[list[EngagementMember]] = relationship(
        back_populates="engagement",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Engagement {self.client_name} ({self.status})>"
