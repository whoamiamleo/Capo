"""Methodology model — a versioned catalogue of test cases.

Examples: "OWASP WSTG 4.2", "PTES 1.0", "MITRE ATT&CK Enterprise 15".
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from models.test_case import TestCase


class Methodology(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "methodologies"
    __table_args__ = (
        UniqueConstraint("name", "version", name="uq_methodology_name_version"),
    )

    name: Mapped[str] = mapped_column(String(255), index=True)
    version: Mapped[str] = mapped_column(String(50))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    test_cases: Mapped[list[TestCase]] = relationship(
        back_populates="methodology",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="TestCase.category_order, TestCase.order_index",
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Methodology {self.name} v{self.version}>"
