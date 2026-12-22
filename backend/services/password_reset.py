"""Password-reset token lifecycle.

The same machinery as email verification, deliberately: tokens are high-entropy
(:func:`security.new_token`, ~256 bits), stored only as a SHA-256 hash, single-use
(consumed = row deleted), expiring (``PASSWORD_RESET_EXPIRE_HOURS``, 1h — shorter
than verification's 24h, because this one authorises account takeover), and one
active per user (issuing a new one replaces any prior, invalidating it).

Nothing here is new crypto. The one thing this flow adds over verification is what
consumption DOES: it rewrites the password and bumps ``token_version``, which
revokes every outstanding session for that user. A password reset that leaves the
attacker's session alive is not a reset.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models.credential import Credential
from models.enums import CredentialType
from models.password_reset import PasswordResetToken
from models.user import User
from security import hash_password_async, hash_token, new_token
from services import mailer, sessions


async def issue_token(db: AsyncSession, user: User) -> str:
    """Create (or replace) the user's reset token and return the RAW token.

    Deleting any existing token first enforces one-active-token-per-user and
    invalidates a previously-emailed link. Caller commits."""
    await db.execute(
        delete(PasswordResetToken).where(PasswordResetToken.user_id == user.id)
    )
    raw_token = new_token()
    expires_at = datetime.now(timezone.utc) + timedelta(
        hours=settings.PASSWORD_RESET_EXPIRE_HOURS
    )
    db.add(
        PasswordResetToken(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=expires_at,
        )
    )
    await db.flush()
    return raw_token


async def _local_credential(db: AsyncSession, user_id) -> Credential | None:
    return (
        await db.execute(
            select(Credential).where(
                Credential.user_id == user_id,
                Credential.type == CredentialType.LOCAL,
            )
        )
    ).scalar_one_or_none()


async def _find_resettable_user(
    db: AsyncSession, email: str
) -> tuple[User, str] | tuple[None, None]:
    """The account a reset link may be issued for, or None.

    Unverified accounts are excluded on purpose. They cannot log in at all, so a
    reset would hand them a new password they still could not use — and honouring
    it would let the emailed link double as a verification bypass, quietly
    defeating the gate registration puts in front of them. The route back for an
    unverified account is resend-verification, then reset.
    """
    identifier = email.strip().lower()
    credential = (
        await db.execute(
            select(Credential).where(
                Credential.type == CredentialType.LOCAL,
                func.lower(Credential.identifier) == identifier,
            )
        )
    ).scalar_one_or_none()
    if credential is None or credential.secret is None:
        return None, None
    user = await db.get(User, credential.user_id)
    if user is None or not user.is_verified:
        return None, None
    return user, credential.identifier


async def request_reset(db: AsyncSession, email: str) -> bool:
    """Issue + email a reset link IFF a matching verified local account exists.

    Returns whether an email was actually sent — for the (root-only) audit log
    ONLY. The HTTP endpoint responds identically either way, so no account state
    leaks to the caller."""
    user, identifier = await _find_resettable_user(db, email)
    if user is None:
        return False
    raw_token = await issue_token(db, user)
    await db.commit()
    # To the stored address, not the string the caller typed.
    await mailer.deliver(mailer.send_password_reset_email(identifier, raw_token))
    return True


async def reset_password(db: AsyncSession, raw_token: str, new_password: str) -> User | None:
    """Consume ``raw_token`` and set ``new_password``. Returns the User, or None if
    the token is unknown, expired, or already used.

    The whole state change is one unit: rewrite the credential, revoke every
    outstanding session via ``token_version``, and delete the token so the link
    cannot be replayed. Caller commits.
    """
    if not raw_token:
        return None
    row = (
        await db.execute(
            select(PasswordResetToken)
            .where(PasswordResetToken.token_hash == hash_token(raw_token))
            # Row lock: two requests redeeming the same link serialize here, and
            # the second finds the row already gone instead of also succeeding.
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        return None

    # Compare in UTC; stored value is timezone-aware.
    if row.expires_at <= datetime.now(timezone.utc):
        # Expired: clean it up so it cannot be probed further. COMMITTED here, not
        # flushed: the caller answers a dead token with a 400, and an HTTPException
        # unwinds the request's transaction — a flush alone would be rolled straight
        # back and the row would survive the reap it just logged.
        await db.delete(row)
        await db.commit()
        return None

    user = await db.get(User, row.user_id)
    credential = await _local_credential(db, row.user_id) if user else None
    if user is None or credential is None:
        # The account (or its password credential) went away under the link. Same
        # reasoning as above: commit the cleanup, because the caller is about to
        # raise.
        await db.delete(row)
        await db.commit()
        return None

    credential.secret = await hash_password_async(new_password)
    await db.delete(row)  # single-use
    # Revoke every session minted before this moment, including whoever prompted
    # the reset by being somewhere they should not be, and any other open link.
    await sessions.password_changed(db, user)
    await db.flush()
    return user
