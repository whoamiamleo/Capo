"""Security audit log — ROOT-ONLY, READ-ONLY.

This router exposes exactly one capability: root querying the append-only audit
log. There is deliberately NO create/update/delete route — records are written
only by the internal audit service (``services.audit``) and are immutable. Read
access is gated to root at the chokepoint (``require_root``); admin/lead/
consultant get 403.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import get_db
from dependencies import require_root
from models.audit import AuditLogEntry
from models.user import User
from schemas.paging import MAX_OFFSET
from schemas.audit import AuditEntryRead

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("", response_model=list[AuditEntryRead])
async def list_audit_log(
    _root: User = Depends(require_root),
    db: AsyncSession = Depends(get_db, scope="function"),
    event_type: str | None = Query(default=None),
    actor_user_id: uuid.UUID | None = Query(default=None),
    start: datetime | None = Query(default=None, description="Inclusive lower bound (UTC)."),
    end: datetime | None = Query(default=None, description="Exclusive upper bound (UTC)."),
    skip: int = Query(0, ge=0, le=MAX_OFFSET),
    limit: int = Query(200, ge=1, le=settings.MAX_PAGE_LIMIT),
):
    """Query the audit log (newest first), filterable by event type, actor, and
    time range. Root only — enforced at the chokepoint."""
    query = select(AuditLogEntry)
    if event_type is not None:
        query = query.where(AuditLogEntry.event_type == event_type)
    if actor_user_id is not None:
        query = query.where(AuditLogEntry.actor_user_id == actor_user_id)
    if start is not None:
        query = query.where(AuditLogEntry.created_at >= start)
    if end is not None:
        query = query.where(AuditLogEntry.created_at < end)
    query = query.order_by(AuditLogEntry.created_at.desc(), AuditLogEntry.id.desc()).offset(skip).limit(limit)
    result = await db.execute(query)
    return list(result.scalars().all())
