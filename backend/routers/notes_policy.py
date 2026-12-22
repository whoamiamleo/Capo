"""Notes-usage policy endpoints: read the policy + record acknowledgment.

Acknowledgment is server-authoritative — the client cannot assert it; only a
recorded row (written here) satisfies the notes-write gate.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from dependencies import get_current_user
from models.user import User
from schemas.notes_policy import NotesPolicyAcknowledged, NotesPolicyRead
from services import notes_policy

router = APIRouter(prefix="/notes-policy", tags=["notes-policy"])


@router.get("", response_model=NotesPolicyRead)
async def read_notes_policy(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> NotesPolicyRead:
    return NotesPolicyRead(
        version=notes_policy.POLICY_VERSION,
        text=notes_policy.POLICY_TEXT,
        reminder=notes_policy.REMINDER_TEXT,
        enabled=await notes_policy.is_enabled(db),
        acknowledged=await notes_policy.has_current_acknowledgment(db, user.id),
    )


@router.post(
    "/acknowledge",
    response_model=NotesPolicyAcknowledged,
    status_code=status.HTTP_201_CREATED,
)
async def acknowledge_notes_policy(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> NotesPolicyAcknowledged:
    ack = await notes_policy.record_acknowledgment(db, user.id)
    return NotesPolicyAcknowledged(
        version=ack.policy_version, acknowledged_at=ack.created_at
    )
