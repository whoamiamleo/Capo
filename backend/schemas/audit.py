"""Schemas for the root-only security audit log (read-only surface)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class AuditEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event_type: str
    actor_user_id: uuid.UUID | None
    actor_email: str | None
    actor_name: str | None
    target_user_id: uuid.UUID | None
    target_email: str | None
    target_name: str | None
    outcome: str | None
    source_ip: str | None
    detail: dict | None
    created_at: datetime
