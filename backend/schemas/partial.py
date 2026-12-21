"""Shared rule for partial-update (PATCH) schemas.

In a PATCH body, omitting a field leaves it unchanged and sending null clears
it. Clearing only makes sense for optional columns. For a field that must
always hold a value, an explicit null is a client error (422), not something
to pass through to the database's NOT NULL constraint (500).
"""

from __future__ import annotations

from pydantic import BaseModel


def reject_explicit_nulls(model: BaseModel, fields: tuple[str, ...]) -> None:
    for field in fields:
        if field in model.model_fields_set and getattr(model, field) is None:
            raise ValueError(f"{field} cannot be null")
