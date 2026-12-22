"""Pydantic schemas for the Engagement resource."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from models.enums import AppComplexity, EngagementStatus, EngagementType
from schemas.partial import reject_explicit_nulls
from schemas.text import DisplayName, FreeText


# Scope is a short list of targets (hosts, URLs, ranges), not a document.
SCOPE_MAX_ITEMS = 500
SCOPE_ITEM_MAX_LENGTH = 2_000
ScopeItem = Annotated[FreeText, Field(max_length=SCOPE_ITEM_MAX_LENGTH)]


class EngagementBase(BaseModel):
    client_name: str = Field(..., min_length=1, max_length=255)
    engagement_type: EngagementType
    scope: list[str] = Field(default_factory=list)
    start_date: date | None = None
    end_date: date | None = None
    time_budget: int | None = Field(
        default=None, ge=0, le=1_000_000, description="Budget in person-hours."
    )
    coverage_goal: int | None = Field(default=None, ge=0, le=100, description="Target coverage %.")
    app_complexity: AppComplexity | None = None


class EngagementCreate(EngagementBase):
    # An engagement's lifecycle ALWAYS starts at planning. `status` is therefore
    # not a creatable field (it lives on EngagementRead / EngagementUpdate only):
    # the model column default supplies planning, and extra="forbid" turns a
    # client-supplied status into a loud 422 rather than a silently honoured
    # non-planning start. Transitions happen afterwards via PATCH (manager-gated).
    model_config = ConfigDict(extra="forbid")

    # Input is held to the strict rules. EngagementRead keeps the plain types, so
    # a row stored before a rule existed can still be read.
    client_name: DisplayName = Field(..., min_length=1, max_length=255)
    scope: list[ScopeItem] = Field(default_factory=list, max_length=SCOPE_MAX_ITEMS)

    @model_validator(mode="after")
    def _validate_dates(self) -> "EngagementCreate":
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        return self


class EngagementUpdate(BaseModel):
    client_name: DisplayName | None = Field(default=None, min_length=1, max_length=255)
    engagement_type: EngagementType | None = None
    scope: list[ScopeItem] | None = Field(default=None, max_length=SCOPE_MAX_ITEMS)
    start_date: date | None = None
    end_date: date | None = None
    status: EngagementStatus | None = None
    time_budget: int | None = Field(default=None, ge=0, le=1_000_000)
    coverage_goal: int | None = Field(default=None, ge=0, le=100)
    app_complexity: AppComplexity | None = None

    @model_validator(mode="after")
    def _validate(self) -> "EngagementUpdate":
        reject_explicit_nulls(self, ("client_name", "engagement_type", "scope", "status"))
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        return self


class EngagementRead(EngagementBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    # The persisted lifecycle state, returned to clients. Set to planning at
    # creation (see EngagementCreate) and advanced afterwards via PATCH.
    status: EngagementStatus
    created_by: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class EngagementTransfer(BaseModel):
    """Request body for transferring engagement ownership to an existing member."""

    model_config = ConfigDict(extra="forbid")

    new_owner_id: uuid.UUID
