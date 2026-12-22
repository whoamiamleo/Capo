"""Pydantic schemas for the User resource.

Accounts are created via the auth endpoints (which also provision a credential),
so there is no bare ``UserCreate`` here. Users may edit their own profile, but
not their role.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from models.enums import UserRole
from schemas.partial import reject_explicit_nulls
from schemas.text import DisplayName


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    role: UserRole
    is_verified: bool
    created_at: datetime
    updated_at: datetime


class UserSelfUpdate(BaseModel):
    """Fields a user may change on their own profile.

    Role is deliberately not a field, and ``extra=forbid`` rejects a smuggled
    ``role`` (or any unknown key) with a 422 — a user can never change their own
    role through self-update. Company is instance-level config, not per-user.
    """

    model_config = ConfigDict(extra="forbid")

    name: DisplayName | None = Field(default=None, min_length=1, max_length=255)

    @model_validator(mode="after")
    def _no_null_name(self) -> "UserSelfUpdate":
        reject_explicit_nulls(self, ("name",))
        return self


class UserRoleUpdate(BaseModel):
    """Admin-only: set another user's global role. The sole path by which any
    role above consultant is ever assigned over the network."""

    model_config = ConfigDict(extra="forbid")

    role: UserRole


class UserSearchResult(BaseModel):
    """A user-search hit for the member picker. The id rides along for the add
    call; the UI displays only name + email."""

    id: uuid.UUID
    name: str
    email: str | None = None


class UserAdminView(BaseModel):
    """A user row for the admin Users screen: name, email, global role. The id
    rides along for the role-change call but is never displayed."""

    id: uuid.UUID
    name: str
    email: str | None = None
    role: UserRole
