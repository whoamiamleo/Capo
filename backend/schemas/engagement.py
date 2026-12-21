"""Pydantic schemas for the Engagement resource."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from models.enums import AppComplexity, EngagementStatus, EngagementType
from schemas.partial import reject_explicit_nulls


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

    @model_validator(mode="after")
    def _validate_dates(self) -> "EngagementBase":
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must not be before start_date")
        return self


class EngagementCreate(EngagementBase):
    # An engagement's lifecycle ALWAYS starts at planning. `status` is therefore
    # not a creatable field (it lives on EngagementRead / EngagementUpdate only):
    # the model column default supplies planning, and extra="forbid" turns a
    # client-supplied status into a loud 422 rather than a silently honoured
    # non-planning start. Transitions happen afterwards via PATCH (manager-gated).
    model_config = ConfigDict(extra="forbid")


class EngagementUpdate(BaseModel):
    client_name: str | None = Field(default=None, min_length=1, max_length=255)
    engagement_type: EngagementType | None = None
    scope: list[str] | None = None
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
