"""TestCase model — a single check within a methodology.

Test cases may declare *chaining* relationships to other test cases, capturing
known attack-path opportunities (e.g. "SSRF -> cloud metadata -> credential
theft"). This is modelled as a directed self-referential many-to-many.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base, TimestampMixin, UUIDMixin
from models.enums import Priority, pg_enum

if TYPE_CHECKING:
    from models.methodology import Methodology

# Directed association: source test case -> chained test case.
test_case_chains = Table(
    "test_case_chains",
    Base.metadata,
    Column(
        "source_test_case_id",
        ForeignKey("test_cases.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "chained_test_case_id",
        ForeignKey("test_cases.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    # WHY this edge exists — authored per-edge in the methodology file, shown to
    # the tester on the suggestion it produces so they can judge its relevance to
    # *their* engagement. NULL for edges wired ad hoc through the API, which
    # carry no authored reasoning.
    Column("rationale", Text, nullable=True),
)


class TestCaseChain(Base):
    """The chain edge itself, mapped so its per-edge ``rationale`` is readable.

    ``TestCase.chained_test_cases`` uses ``secondary=`` and therefore yields only
    the target TestCase objects — a ``secondary`` relationship cannot carry the
    association row's own columns. The rationale belongs to the EDGE, not to
    either endpoint (A→C and B→C may be unlocked for entirely different reasons),
    so it must be read from the edge row rather than hung off the shared target.

    Read-only projection of the same rows: edges are still written through
    ``chained_test_cases`` (API) and the seeder's bulk insert.
    """

    __table__ = test_case_chains


class TestCase(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "test_cases"
    __table_args__ = (
        # Stable per-methodology identifier (e.g. "WSTG-ATHZ-04"); the seeder
        # upserts on this. Nullable so ad-hoc test cases need not carry one;
        # Postgres allows multiple NULLs under a UNIQUE constraint.
        UniqueConstraint(
            "methodology_id", "external_id", name="uq_test_case_methodology_external_id"
        ),
    )

    methodology_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("methodologies.id", ondelete="CASCADE"),
        index=True,
    )
    external_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    category: Mapped[str] = mapped_column(String(255), index=True)
    # Explicit methodological ordering (first-class data, set by the seeder):
    # category_order sequences the categories; order_index sequences test cases
    # within a category. Never inferred from insertion/id order.
    category_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    order_index: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    name: Mapped[str] = mapped_column(String(512))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Direct per-case reference URL (e.g. the official OWASP WSTG v4.2 page).
    reference_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    base_priority: Mapped[Priority] = mapped_column(
        pg_enum(Priority, "priority"),
        default=Priority.MEDIUM,
    )
    # Framework -> control identifiers, e.g. {"OWASP": ["A01"], "PCI-DSS": ["6.5.1"]}.
    compliance_mappings: Mapped[dict] = mapped_column(JSONB, default=dict)

    methodology: Mapped[Methodology] = relationship(back_populates="test_cases")

    # Test cases this one can chain *into*.
    chained_test_cases: Mapped[list[TestCase]] = relationship(
        secondary=test_case_chains,
        primaryjoin=lambda: TestCase.id == test_case_chains.c.source_test_case_id,
        secondaryjoin=lambda: TestCase.id == test_case_chains.c.chained_test_case_id,
    )
    # The outgoing chain edges themselves, carrying each edge's rationale.
    # viewonly: purely a read projection alongside `chained_test_cases`, which
    # remains the single writer of these rows (so no overlapping-write conflict).
    chain_edges: Mapped[list[TestCaseChain]] = relationship(
        "TestCaseChain",
        primaryjoin=lambda: TestCase.id == TestCaseChain.source_test_case_id,
        viewonly=True,
    )


    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<TestCase {self.category} / {self.name}>"
