"""Schemas for engagement membership."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from models.enums import EngagementRole, UserRole


class MemberAdd(BaseModel):
    user_id: uuid.UUID
    role: EngagementRole = EngagementRole.MEMBER


class MemberRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    engagement_id: uuid.UUID
    user_id: uuid.UUID
    role: EngagementRole
    is_manager: bool
    created_at: datetime = Field(...)


class MemberDetail(BaseModel):
    """A member enriched for display: name, email, global role, manager status.

    ``role`` is the descriptive per-engagement label; ``user_role`` is the global
    role (used to reflect that only leads may be granted the manager right).
    """

    user_id: uuid.UUID
    name: str
    email: str | None = None
    role: EngagementRole
    user_role: UserRole
    is_manager: bool
