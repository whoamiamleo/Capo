"""Pydantic schemas for the Methodology resource."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from schemas.partial import reject_explicit_nulls

from schemas.test_case import TestCaseRead


class MethodologyBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    version: str = Field(..., min_length=1, max_length=50)
    description: str | None = None


class MethodologyCreate(MethodologyBase):
    pass


class MethodologyUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    version: str | None = Field(default=None, min_length=1, max_length=50)
    description: str | None = None

    @model_validator(mode="after")
    def _no_null_required(self) -> "MethodologyUpdate":
        reject_explicit_nulls(self, ("name", "version"))
        return self


class MethodologyRead(MethodologyBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    updated_at: datetime


class MethodologyReadWithTestCases(MethodologyRead):
    test_cases: list[TestCaseRead] = Field(default_factory=list)


class MethodologyUsage(BaseModel):
    """A methodology row for the root/admin management view: identity + test-case
    count + how many engagements have bootstrapped from it (>0 blocks deletion)."""

    id: uuid.UUID
    name: str
    version: str
    test_case_count: int
    engagements_using: int


class MethodologyImportResult(BaseModel):
    """Outcome of a root-only methodology JSON import (one code path with the CLI
    seeder). ``status`` is ``created`` (new (name, version)) or ``updated`` (an
    existing one was upserted)."""

    status: str
    name: str
    version: str
    cases: int  # inserted + updated
    inserted: int
    updated: int
    chains: int
    retained: int  # DB test cases absent from the file, kept (never deleted)
    in_use_engagements: int  # how many engagements had already bootstrapped from it
