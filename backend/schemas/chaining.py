"""Schemas for the live chain-unlocked WebSocket toast."""

from __future__ import annotations

import uuid

from pydantic import BaseModel


class ChainNode(BaseModel):
    """Identifies one finding — its coverage item and test case — for display."""

    coverage_item_id: uuid.UUID
    test_case_id: uuid.UUID
    external_id: str | None
    name: str
