"""Authentication service: account registration and local credential checks.

Account creation provisions a :class:`User` (identity/profile) plus a LOCAL
:class:`Credential` (argon2id password). External identity providers would add
a different credential type here without changing User.
"""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from config import settings
from models.credential import Credential
from models.enums import CredentialType, UserRole
from models.user import User
from schemas.auth import RegisterRequest
from security import (
    dummy_verify_async,
    hash_password_async,
    needs_rehash,
    verify_password_async,
)
from services import instance_config, mailer, sessions, verification
from services.registration import is_domain_allowed, is_email_allowed

_NOT_ALLOWLISTED = HTTPException(
    status_code=status.HTTP_403_FORBIDDEN,
    detail="Registration is not permitted for this email address",
)
_REGISTRATION_DISABLED = HTTPException(
    status_code=status.HTTP_403_FORBIDDEN,
    detail="Self-service registration is disabled on this instance",
)


def _normalise_identifier(identifier: str) -> str:
    return identifier.strip().lower()


async def register_local_user(db: AsyncSession, data: RegisterRequest) -> User | None:
    """Create a DISABLED (unverified) consultant + LOCAL credential and email a
    verification link. Enforces the registration domain allowlist server-side.

    Returns the new User, or **None if the address already has a VERIFIED
    account**, in which case nothing changes and that account is emailed a notice
    that someone tried to register with it.

    An address that is registered but NOT verified is treated as unclaimed: this
    registration replaces its name and password and issues a fresh link, which
    kills the earlier one. Whoever controls the inbox therefore wins, and someone
    who registered another person's address first cannot keep it.

    That is the whole non-enumeration property, and it lives here rather than in
    the router because the caller must not be able to tell the two apart: both
    outcomes produce the same generic response. The person who can act on a
    duplicate is its owner, so they are told; the person who typed the address
    learns nothing. Raises 403 for a disallowed address (that is the allowlist
    speaking, not the account, so it leaks nothing about who is registered).
    """
    identifier = _normalise_identifier(data.email)

    # Root-only / single-admin instances disable self-service registration
    # entirely (deliberate opt-out). Takes precedence over the allowlist.
    if settings.REGISTRATION_DISABLED:
        raise _REGISTRATION_DISABLED
    # A production instance that cannot deliver the verification link keeps
    # registration closed, whatever the allowlists hold: the account could never
    # be activated, and the link must not go to the logs instead.
    if settings.registration_mail_missing():
        raise _REGISTRATION_DISABLED

    # Server-authoritative allowlist gate. Registration is ALWAYS restricted to an
    # allowlist — there is no open-registration mode. It is permitted iff the
    # email's canonical DOMAIN is on the domain allowlist OR the exact ADDRESS is
    # on the explicit-email allowlist (both use the same spoof-resistant, IDNA-
    # normalized parse). If BOTH allowlists are empty, registration is closed and
    # every attempt is rejected. A malformed/disallowed address is rejected before
    # any account is created.
    allowed_domains = await instance_config.get_allowed_registration_domains(db)
    allowed_emails = await instance_config.get_allowed_registration_emails(db)
    if not (
        is_domain_allowed(identifier, allowed_domains)
        or is_email_allowed(identifier, allowed_emails)
    ):
        raise _NOT_ALLOWLISTED

    # Hash BEFORE branching on whether the address is taken, so the duplicate path
    # pays argon2 too rather than returning the moment the lookup misses.
    #
    # This NARROWS the timing gap; it does not close it. Measured: a new address
    # takes ~69ms and a taken one ~51ms, because argon2 is only ~21ms of it and the
    # rest is the insert, the token and the commit that only the new path does. The
    # two are still separable by timing alone. Closing that needs a fixed-duration
    # response (pad every registration to a constant), which is a latency trade
    # nobody has asked for yet — the exploit is bounded by the per-IP AND per-email
    # limits either way, which cap probing at 5/hour whichever signal is read.
    secret = await hash_password_async(data.password)

    existing = (
        await db.execute(
            select(Credential)
            .where(
                Credential.type == CredentialType.LOCAL,
                func.lower(Credential.identifier) == identifier,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if existing is not None:
        owner = await db.get(User, existing.user_id)
        if owner is not None and not owner.is_verified:
            existing.secret = secret
            owner.name = data.name
            raw_token = await verification.issue_token(db, owner)
            await db.commit()
            await mailer.deliver(mailer.send_verification_email(identifier, raw_token))
            return None
        await mailer.deliver(mailer.send_registration_attempt_email(identifier))
        return None

    # Registration ALWAYS mints a consultant. The role is never taken from the
    # request — there is no request field for it, and even the model default is
    # consultant. Elevation happens only through the admin-only path. The account
    # is created UNVERIFIED (is_verified defaults false) — it can do nothing until
    # the emailed link is used.
    user = User(name=data.name, role=UserRole.CONSULTANT)
    db.add(user)
    await db.flush()

    credential = Credential(
        user_id=user.id,
        type=CredentialType.LOCAL,
        identifier=identifier,
        secret=secret,
    )
    db.add(credential)
    try:
        await db.flush()
    except IntegrityError:
        # Raced a concurrent registration for the same address between the check
        # above and this insert. Same truth, same outcome: the address is taken,
        # and the caller must not learn it from a 409 the fast one never saw.
        await db.rollback()
        await mailer.deliver(mailer.send_registration_attempt_email(identifier))
        return None

    # Issue the verification token and commit BEFORE sending, so the emailed link
    # can never reference a token that failed to persist.
    raw_token = await verification.issue_token(db, user)
    await db.commit()
    await mailer.deliver(mailer.send_verification_email(identifier, raw_token))

    await db.refresh(user)
    return user


async def authenticate_local(
    db: AsyncSession, email: str, password: str
) -> User | None:
    """Return the user on valid email+password, else None.

    Performs a dummy hash verification when no credential is found so the
    response time does not reveal whether an account exists.
    """
    identifier = _normalise_identifier(email)
    result = await db.execute(
        select(Credential)
        .where(
            Credential.type == CredentialType.LOCAL,
            func.lower(Credential.identifier) == identifier,
        )
        .options(selectinload(Credential.user))
    )
    credential = result.scalar_one_or_none()

    if credential is None or credential.secret is None:
        # Spend comparable time to a real verification to blunt user enumeration.
        await dummy_verify_async(password)
        return None

    if not await verify_password_async(credential.secret, password):
        return None

    # Unverified accounts cannot log in. This is returned as the SAME generic
    # failure as a wrong password (see the router), after a full password verify,
    # so login never reveals that an account exists-but-is-unverified.
    if not credential.user.is_verified:
        return None

    # Transparently upgrade the hash if argon2 parameters have changed.
    if needs_rehash(credential.secret):
        credential.secret = await hash_password_async(password)
        await db.flush()

    return credential.user


async def change_password(
    db: AsyncSession, user: User, current_password: str, new_password: str
) -> bool:
    """Set ``new_password`` for ``user``, but only on proof of the current one.

    Returns False if the current password is wrong (or the account has no local
    password to change), in which case nothing is written.

    Requiring the current password is what stops a hijacked SESSION from becoming
    a permanent account takeover: a stolen cookie alone cannot lock the owner out,
    because the attacker still has to know the password they are replacing.

    Like a reset, this bumps ``token_version`` and so revokes every session minted
    before now. The caller re-issues a cookie for the requester — who just proved
    they know the password — leaving every OTHER session dead, which is the point:
    changing your password is how you evict someone.
    """
    credential = (
        await db.execute(
            select(Credential).where(
                Credential.user_id == user.id,
                Credential.type == CredentialType.LOCAL,
            )
        )
    ).scalar_one_or_none()
    if credential is None or credential.secret is None:
        return False
    if not await verify_password_async(credential.secret, current_password):
        return False

    credential.secret = await hash_password_async(new_password)
    await sessions.password_changed(db, user)
    await db.flush()
    return True
