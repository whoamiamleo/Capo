"""Pydantic schemas for the CoverageItem resource."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from models.enums import CoverageStatus, Priority


class CoverageItemBase(BaseModel):
    status: CoverageStatus = CoverageStatus.NOT_STARTED
    assigned_to: uuid.UUID | None = None
    notes: str | None = None
    adjusted_priority: Priority | None = None
    chaining_flag: bool = False


class CoverageItemCreate(CoverageItemBase):
    engagement_id: uuid.UUID
    test_case_id: uuid.UUID


class CoverageItemUpdate(BaseModel):
    status: CoverageStatus | None = None
    assigned_to: uuid.UUID | None = None
    notes: str | None = None
    adjusted_priority: Priority | None = None
    chaining_flag: bool | None = None
    # IDs of other coverage items this item is linked to (attack chain). Bounded,
    # since each id becomes a bind parameter and a board has a few hundred cards.
    linked_coverage_item_ids: list[uuid.UUID] | None = Field(default=None, max_length=500)


class CoverageItemRef(BaseModel):
    """Lightweight reference used when embedding linked coverage items."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    test_case_id: uuid.UUID
    status: CoverageStatus


class CoverageItemRead(CoverageItemBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    engagement_id: uuid.UUID
    test_case_id: uuid.UUID
    linked_coverage_items: list[CoverageItemRef] = Field(default_factory=list)
    timestamp: datetime
    created_at: datetime
    updated_at: datetime
