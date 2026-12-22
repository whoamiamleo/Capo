"""Notes-usage policy: the single source of truth for the policy text/version,
the enablement seam, and the per-user acknowledgment gate.

The policy text and version live here (committed text == shown text == recorded
version). ``is_enabled()`` is the deliberate seam: enforcement everywhere reads
the policy's enablement through this one function. Its body now resolves the
persisted, root-configurable instance setting — only this resolution changed; the
enforcement that reads it did not.
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from models.credential import Credential
from models.enums import CredentialType
from models.notes_policy import NotesPolicyAcknowledgment
from models.user import User
from services import instance_config

# --- Single source of truth ------------------------------------------------
# Bumping POLICY_VERSION is what forces re-acknowledgment: `is_acknowledged`
# matches on the current version, so an acceptance of an older one stops counting
# and every user is gated again until they accept this text. Change the two
# together, always.
POLICY_VERSION = "2"

# The policy says one thing only, and says it in plain sentences. It deliberately
# does NOT prescribe how to write notes: telling testers what to include invites
# them to paste an example's worth of real data to "do it properly", and every
# extra line is one more thing skimmed past. What must not go in is the whole rule.
POLICY_TEXT = (
    "Notes Policy\n"
    "\n"
    "Never put sensitive data in notes.\n"
    "\n"
    "This includes real credentials, tokens, session identifiers, personal data, "
    "customer records, and anything else extracted from a target.\n"
    "\n"
    "By continuing, you acknowledge you understand and will follow this policy. "
    "This acknowledgment is recorded."
)

REMINDER_TEXT = (
    "⚠️ Never put sensitive data in notes. No real credentials, tokens, session "
    "identifiers, personal data, customer records, or anything else extracted "
    "from a target."
)

# --- The seam: enablement resolves from the persisted instance setting. ------
async def is_enabled(db: AsyncSession) -> bool:
    """Whether the notes policy is enforced. The single configuration seam —
    resolved from the root-configurable instance-level setting (default enabled).
    Every gate funnels through here, so toggling the setting flips enforcement
    everywhere at once."""
    return await instance_config.get_notes_policy_enabled(db)


# --- Acknowledgment record -------------------------------------------------
async def has_current_acknowledgment(db: AsyncSession, user_id: uuid.UUID) -> bool:
    """True if the user has accepted the *current* policy version."""
    result = await db.execute(
        select(NotesPolicyAcknowledgment.id).where(
            NotesPolicyAcknowledgment.user_id == user_id,
            NotesPolicyAcknowledgment.policy_version == POLICY_VERSION,
        )
    )
    return result.first() is not None


async def record_acknowledgment(
    db: AsyncSession, user_id: uuid.UUID
) -> NotesPolicyAcknowledgment:
    """Record (idempotently) that the user accepted the current policy version,
    snapshotting the exact text. Re-accepting the same version is a no-op."""
    existing = (
        await db.execute(
            select(NotesPolicyAcknowledgment).where(
                NotesPolicyAcknowledgment.user_id == user_id,
                NotesPolicyAcknowledgment.policy_version == POLICY_VERSION,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    # Snapshot the accepter's identity so the forensic record is self-contained
    # and survives account deletion (when user_id is nulled).
    user = await db.get(User, user_id)
    email = await db.scalar(
        select(Credential.identifier).where(
            Credential.user_id == user_id, Credential.type == CredentialType.LOCAL
        )
    )
    # ON CONFLICT DO NOTHING: two acknowledgments sent at once (a double click,
    # two tabs) both succeed, and the record exists once.
    await db.execute(
        pg_insert(NotesPolicyAcknowledgment)
        .values(
            id=uuid.uuid4(),
            user_id=user_id,
            user_email=email,
            user_name=user.name if user else None,
            policy_version=POLICY_VERSION,
            policy_text=POLICY_TEXT,
        )
        .on_conflict_do_nothing(constraint="uq_notes_ack_user_version")
    )
    return (
        await db.execute(
            select(NotesPolicyAcknowledgment)
            .where(
                NotesPolicyAcknowledgment.user_id == user_id,
                NotesPolicyAcknowledgment.policy_version == POLICY_VERSION,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def ensure_can_write_notes(db: AsyncSession, user: User) -> None:
    """Gate: when the policy is enabled, writing notes requires a current-version
    acknowledgment on record (server-authoritative). Reading is never gated."""
    if not await is_enabled(db):
        return
    if not await has_current_acknowledgment(db, user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You must acknowledge the notes policy before writing notes",
        )
