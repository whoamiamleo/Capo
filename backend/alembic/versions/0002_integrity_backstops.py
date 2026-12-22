"""Database backstops for rules the API already enforces.

- An engagement's end date is not before its start date. Rows stored inverted
  before this rule are repaired by swapping the two dates.
- At most one user holds the root role.
- Coverage notes and engagement scope stay within the sizes the API accepts.
  These two are added NOT VALID, so they bind every new write without
  rejecting the upgrade over an old oversized row.

Revision ID: 0002_integrity_backstops
Revises: 0001_initial
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_integrity_backstops"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE engagements SET start_date = end_date, end_date = start_date "
        "WHERE end_date < start_date"
    )
    op.create_check_constraint(
        "ck_engagements_dates",
        "engagements",
        "start_date IS NULL OR end_date IS NULL OR end_date >= start_date",
    )
    op.create_index(
        "uq_users_single_root",
        "users",
        ["role"],
        unique=True,
        postgresql_where=sa.text("role = 'root'"),
    )
    op.execute(
        "ALTER TABLE coverage_items ADD CONSTRAINT ck_coverage_items_notes_length "
        "CHECK (notes IS NULL OR char_length(notes) <= 50000) NOT VALID"
    )
    op.execute(
        "ALTER TABLE engagements ADD CONSTRAINT ck_engagements_scope_size "
        "CHECK (scope IS NULL OR CASE WHEN jsonb_typeof(scope) = 'array' "
        "THEN jsonb_array_length(scope) <= 500 ELSE false END) NOT VALID"
    )


def downgrade() -> None:
    op.drop_constraint("ck_engagements_scope_size", "engagements", type_="check")
    op.drop_constraint("ck_coverage_items_notes_length", "coverage_items", type_="check")
    op.drop_index("uq_users_single_root", table_name="users")
    op.drop_constraint("ck_engagements_dates", "engagements", type_="check")
