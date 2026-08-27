"""Schema for instance-level configuration."""

from __future__ import annotations

from pydantic import BaseModel


class InstanceConfigRead(BaseModel):
    """Instance-wide settings. ``company`` is null until set via the host CLI."""

    company: str | None = None
