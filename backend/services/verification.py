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
from security import hash_token, new_token, verify_password_async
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


async def verify_token(db: AsyncSession, raw_token: str, password: str) -> User | None:
    """Consume ``raw_token``: if it maps to a live (unexpired) token AND ``password``
    is the one chosen at registration, mark the user verified, delete the token
    (single-use), and return the User. Anything else returns None (the caller
    answers generically).

    The password check is what makes the link safe to click. A link proves only
    that someone can read the inbox, so without it an attacker could register the
    owner's address with a password of their own and wait for the owner to click.
    A wrong password leaves the token in place, so the real registrant can still
    use it."""
    if not raw_token:
        return None
    row = (
        await db.execute(
            select(EmailVerificationToken)
            .where(EmailVerificationToken.token_hash == hash_token(raw_token))
            .with_for_update()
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
    credential = (
        await db.execute(
            select(Credential).where(
                Credential.user_id == row.user_id, Credential.type == CredentialType.LOCAL
            )
        )
    ).scalar_one_or_none()
    if (
        user is None
        or credential is None
        or credential.secret is None
        or not await verify_password_async(credential.secret, password)
    ):
        return None
    user.is_verified = True
    await db.delete(row)  # single-use
    await db.flush()
    return user


async def _find_unverified_user_by_email(
    db: AsyncSession, email: str
) -> tuple[User, str] | tuple[None, None]:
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
        return None, None
    user = await db.get(User, credential.user_id)
    if user is None or user.is_verified:
        return None, None
    return user, credential.identifier


async def resend_verification(db: AsyncSession, email: str) -> bool:
    """Resend a verification link IFF a matching *unverified* account exists.

    Returns whether an email was actually sent — for the (root-only) audit log
    only. The HTTP endpoint always responds identically regardless of this value,
    so no account state leaks to the caller."""
    user, identifier = await _find_unverified_user_by_email(db, email)
    if user is None:
        return False
    raw_token = await issue_token(db, user)
    await db.commit()
    await mailer.deliver(mailer.send_verification_email(identifier, raw_token))
    return True
