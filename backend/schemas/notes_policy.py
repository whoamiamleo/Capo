"""Schemas for the notes-usage policy endpoints."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class NotesPolicyRead(BaseModel):
    """The policy as shown to a user, plus whether enforcement is on and whether
    this user has a current-version acknowledgment on record."""

    version: str
    text: str
    reminder: str
    enabled: bool
    acknowledged: bool


class NotesPolicyAcknowledged(BaseModel):
    version: str
    acknowledged_at: datetime
