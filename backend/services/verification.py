"""Email-verification token lifecycle.

Tokens are high-entropy (:func:`security.new_token`, ~256 bits), stored only as a
SHA-256 hash, single-use (consumed = row deleted), 24h-expiring, and one active
per user (issuing a new one replaces any prior, invalidating it). The password
reset flow uses the same primitives, from the same place.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models.credential import Credential
from models.email_verification import EmailVerificationToken
from models.enums import CredentialType
from models.user import User
from security import hash_token, new_token
from services import mailer

# Re-exported: the token primitives now live in `security` alongside the other
# crypto so the password-reset flow uses the same ones rather than its own.
__all__ = ["hash_token", "issue_token", "verify_token", "resend_verification"]


async def issue_token(db: AsyncSession, user: User) -> str:
    """Create (or replace) the user's verification token and return the RAW token.

    Deleting any existing token first enforces one-active-token-per-user and
    invalidates a previously-emailed link. Caller commits."""
    await db.execute(
        delete(EmailVerificationToken).where(
            EmailVerificationToken.user_id == user.id
        )
    )
    raw_token = new_token()
    expires_at = datetime.now(timezone.utc) + timedelta(
        hours=settings.EMAIL_VERIFICATION_EXPIRE_HOURS
    )
    db.add(
        EmailVerificationToken(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=expires_at,
        )
    )
    await db.flush()
    return raw_token


async def verify_token(db: AsyncSession, raw_token: str) -> User | None:
    """Consume ``raw_token``: if it maps to a live (unexpired) token, mark the user
    verified, delete the token (single-use), and return the User. Any invalid,
    expired, or already-used token returns None (caller surfaces a generic
    failure). The returned User lets the caller snapshot identity for the audit log."""
    if not raw_token:
        return None
    row = (
        await db.execute(
            select(EmailVerificationToken).where(
                EmailVerificationToken.token_hash == hash_token(raw_token)
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return None

    # Compare in UTC; stored value is timezone-aware.
    if row.expires_at <= datetime.now(timezone.utc):
        # Expired: clean it up so it cannot be probed further. COMMITTED, not
        # flushed: the caller answers a dead token with a 400, and an HTTPException
        # unwinds the request's transaction — a flush alone was rolled straight
        # back, so the row survived the reap this claimed to do.
        await db.delete(row)
        await db.commit()
        return None

    user = await db.get(User, row.user_id)
    if user is not None:
        user.is_verified = True
    await db.delete(row)  # single-use
    await db.flush()
    return user


async def _find_unverified_user_by_email(
    db: AsyncSession, email: str
) -> User | None:
    identifier = email.strip().lower()
    credential = (
        await db.execute(
            select(Credential).where(
                Credential.type == CredentialType.LOCAL,
                Credential.identifier == identifier,
            )
        )
    ).scalar_one_or_none()
    if credential is None:
        return None
    user = await db.get(User, credential.user_id)
    if user is None or user.is_verified:
        return None
    return user


async def resend_verification(db: AsyncSession, email: str) -> bool:
    """Resend a verification link IFF a matching *unverified* account exists.

    Returns whether an email was actually sent — for the (root-only) audit log
    only. The HTTP endpoint always responds identically regardless of this value,
    so no account state leaks to the caller."""
    user = await _find_unverified_user_by_email(db, email)
    if user is None:
        return False
    raw_token = await issue_token(db, user)
    await db.commit()
    await mailer.send_verification_email(email, raw_token)
    return True
