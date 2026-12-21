"""Security audit log — the single write path.

All security-significant events funnel through :func:`record`, which writes in an
INDEPENDENT transaction (its own session, committed immediately) and is
best-effort / FAIL-OPEN:

  * It never uses the caller's request session, so a request that legitimately
    rolls back (a rejected login → 401, a blocked registration → 403, a
    rate-limit → 429) still leaves its audit record committed.
  * Any failure to write is caught and logged operationally (never re-raised), so
    an audit-write failure can NEVER roll back or block the primary security
    action. We deliberately fail open on the primary action.

Trade-off (documented): because the audit commit is decoupled from the primary
transaction, a record is written at the point of action rather than being
transactionally tied to the primary commit. For a forensic log that errs toward
recording, this is the intended behavior.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import Request
from sqlalchemy import select

from database import AsyncSessionLocal
from models.audit import AuditEventType, AuditLogEntry, AuditOutcome
from models.credential import Credential
from models.enums import CredentialType
from models.user import User
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("capo.audit")


def client_ip(request: Request | None) -> str | None:
    """Best-effort source IP. Only as accurate as the proxy / forwarded-ip config
    (uvicorn runs with --proxy-headers), so behind a misconfigured proxy this may
    be the proxy's address rather than the true client."""
    if request is None or request.client is None:
        return None
    return request.client.host


async def email_for(db: AsyncSession, user_id: uuid.UUID | None) -> str | None:
    """Resolve a user's LOCAL login email, for snapshotting into an audit record.
    Uses the caller's session (a cheap indexed read); returns None if unknown."""
    if user_id is None:
        return None
    return await db.scalar(
        select(Credential.identifier).where(
            Credential.user_id == user_id, Credential.type == CredentialType.LOCAL
        )
    )


async def record(
    *,
    event_type: AuditEventType,
    actor_id: uuid.UUID | None = None,
    actor_email: str | None = None,
    actor_name: str | None = None,
    target_id: uuid.UUID | None = None,
    target_email: str | None = None,
    target_name: str | None = None,
    outcome: AuditOutcome | None = None,
    source_ip: str | None = None,
    detail: dict | None = None,
) -> None:
    """Append one audit record in its own committed transaction. Best-effort:
    swallows and logs any failure so the primary action is never affected."""
    try:
        async with AsyncSessionLocal() as session:
            session.add(
                AuditLogEntry(
                    event_type=event_type.value,
                    actor_user_id=actor_id,
                    actor_email=actor_email,
                    actor_name=actor_name,
                    target_user_id=target_id,
                    target_email=target_email,
                    target_name=target_name,
                    outcome=outcome.value if outcome else None,
                    source_ip=source_ip,
                    detail=detail,
                )
            )
            await session.commit()
    except Exception:  # pragma: no cover - defensive; never break the primary action
        logger.error("audit write failed for event=%s", event_type, exc_info=True)


async def record_for_user(
    db: AsyncSession,
    *,
    event_type: AuditEventType,
    actor: User,
    request: Request | None = None,
    outcome: AuditOutcome | None = None,
    detail: dict | None = None,
) -> None:
    """Convenience for the common 'authenticated actor did X' case: snapshots the
    actor's id/name and resolves their email via ``db`` before the independent write.

    The caller's transaction is committed first, so a success record only ever
    describes a change that is durable. A failure at commit raises here, before
    anything is recorded."""
    actor_email = await email_for(db, actor.id)
    await db.commit()
    await record(
        event_type=event_type,
        actor_id=actor.id,
        actor_email=actor_email,
        actor_name=actor.name,
        outcome=outcome,
        source_ip=client_ip(request),
        detail=detail,
    )
