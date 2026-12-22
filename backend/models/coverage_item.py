"""CoverageItem model — the state of one test case within one engagement.

This is the heart of Capo: every (engagement, test_case) pair becomes exactly one
coverage item that the crew collaboratively updates in real time. Items may be
*linked* to one another to record realised attack chains discovered during the
engagement.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base, TimestampMixin, UUIDMixin
from models.enums import CoverageStatus, Priority, pg_enum

if TYPE_CHECKING:
    from models.engagement import Engagement
    from models.test_case import TestCase
    from models.user import User

# Undirected association between coverage items realising an attack chain.
coverage_item_links = Table(
    "coverage_item_links",
    Base.metadata,
    Column(
        "coverage_item_id",
        ForeignKey("coverage_items.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "linked_coverage_item_id",
        ForeignKey("coverage_items.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class CoverageItem(UUIDMixin, TimestampMixin, Base):
    """The state of one test case within one engagement — exactly one row.

    A test case is ONE coverage item per engagement, always, carrying the single
    state the crew works on (status, assignment, notes, Pwned). Chains do not
    create rows: a Pwned finding merely *suggests* the test cases it chains to,
    and each of those is the same single card. A test case chained to from several
    sources therefore appears in several suggestion lists but never as more than
    one card, and never has more than one state.
    """

    __tablename__ = "coverage_items"
    __table_args__ = (
        # One card per test case per engagement — the model's central invariant.
        UniqueConstraint(
            "engagement_id", "test_case_id", name="uq_coverage_engagement_test_case"
        ),
        # Backstop for the API's notes limit (migration 0002).
        CheckConstraint(
            "notes IS NULL OR char_length(notes) <= 50000",
            name="ck_coverage_items_notes_length",
        ),
    )

    engagement_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("engagements.id", ondelete="CASCADE"),
        index=True,
    )
    test_case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("test_cases.id", ondelete="CASCADE"),
        index=True,
    )
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    status: Mapped[CoverageStatus] = mapped_column(
        pg_enum(CoverageStatus, "coverage_status"),
        default=CoverageStatus.NOT_STARTED,
        index=True,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Engagement-specific priority override of the test case's base priority.
    adjusted_priority: Mapped[Priority | None] = mapped_column(
        pg_enum(Priority, "priority"),
        nullable=True,
    )
    # Flags this item as part of a (potential or realised) attack chain.
    chaining_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    # Last meaningful coverage activity (status/assignment change).
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    engagement: Mapped[Engagement] = relationship(back_populates="coverage_items")
    test_case: Mapped[TestCase] = relationship()
    assignee: Mapped[User | None] = relationship(back_populates="assigned_items")

    linked_coverage_items: Mapped[list[CoverageItem]] = relationship(
        secondary=coverage_item_links,
        primaryjoin=lambda: CoverageItem.id == coverage_item_links.c.coverage_item_id,
        secondaryjoin=lambda: CoverageItem.id
        == coverage_item_links.c.linked_coverage_item_id,
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<CoverageItem {self.id} status={self.status}>"
