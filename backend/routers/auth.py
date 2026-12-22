"""Authentication endpoints: register, verify, login, logout, me, password recovery.

Login issues a JWT in an httpOnly, Secure, SameSite cookie. These endpoints are
rate-limited more strictly than the rest of the API (brute-force surface).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import get_db
from dependencies import authenticate_token, get_current_user
from models.user import User
from ratelimit import (
    auth_rate_limit,
    enforce_password_reset_limits,
    enforce_registration_limits,
    ensure_login_allowed,
    record_login_failure,
    user_auth_rate_limit,
)
from schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    MeResponse,
    MessageResponse,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    RegisterRequest,
    ResendVerificationRequest,
    VerifyEmailRequest,
)
from models.audit import AuditEventType, AuditOutcome
from security import create_access_token
from services import audit
from services import auth as auth_service
from services import password_reset as password_reset_service
from services import sessions
from services import verification as verification_service
from services.registration import extract_registered_domain

router = APIRouter(prefix="/auth", tags=["auth"])

# One generic response for every resend outcome, so the endpoint never reveals
# whether an account exists / is unverified / is already verified.
_RESEND_GENERIC = MessageResponse(
    detail="If an unverified account exists for that address, a verification email "
    "has been sent."
)

# One generic response for BOTH registration outcomes — a new account and an
# address that already has one. This is the whole non-enumeration property: the
# caller cannot tell which happened, so it names no account and carries no user.
# (It is also why /register no longer returns the created user: a body that
# describes the new account has nothing to say for a duplicate, and inventing one
# would be a lie the duplicate path could be caught out on.)
_REGISTER_GENERIC = MessageResponse(
    detail="Check your email to continue. If this address can be registered, a "
    "verification link is on its way."
)

# One generic response for every reset-request outcome. This is the whole
# anti-enumeration property: the caller cannot tell a real address from a typo, an
# unverified account from a verified one, or a delivered mail from a skipped one.
_RESET_REQUEST_GENERIC = MessageResponse(
    detail="If an account exists for that address, a password reset link has been sent."
)
# One generic failure for every bad token — unknown, expired, or already used.
# Distinguishing them would turn this endpoint into a token oracle.
_RESET_TOKEN_INVALID = HTTPException(
    status_code=status.HTTP_400_BAD_REQUEST,
    detail="Invalid or expired password reset link",
)


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.COOKIE_NAME,
        value=token,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        domain=settings.COOKIE_DOMAIN,
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.COOKIE_NAME,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        domain=settings.COOKIE_DOMAIN,
        path="/",
    )


@router.post(
    "/register",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth_rate_limit)],
)
async def register(
    data: RegisterRequest, request: Request, db: AsyncSession = Depends(get_db, scope="function")
) -> MessageResponse:
    """Register an account. ALWAYS returns the same generic response, whether the
    address was free or already taken — matching login, resend-verification and
    password-reset/request, which are all non-enumerating for the same reason.

    Which of the two actually happened goes to the root-only audit log, never to
    the caller."""
    # Front door: tight per-IP AND per-email limit on top of the general auth limit.
    await enforce_registration_limits(request, data.email)
    try:
        user = await auth_service.register_local_user(db, data)
    except HTTPException as exc:
        # A not-allowlisted rejection (403) is the probing signal — record it.
        # Registration is allowlist-restricted (domain OR explicit email); a 403
        # here means the address matched neither list (or registration is disabled).
        # This one still speaks: it is the allowlist refusing an address, which says
        # nothing about whether that address has an account.
        if exc.status_code == status.HTTP_403_FORBIDDEN:
            await audit.record(
                event_type=AuditEventType.REGISTRATION_REJECTED,
                actor_email=data.email,
                outcome=AuditOutcome.REJECTED,
                source_ip=audit.client_ip(request),
                detail={
                    "domain": extract_registered_domain(data.email),
                    "reason": "not_allowlisted",
                },
            )
        raise

    if user is None:
        # The address already has an account: nothing was created, and its owner
        # was emailed. Worth recording — repeated hits on one address are someone
        # checking who is registered here, which is exactly what the operator wants
        # to see and the caller must not.
        await audit.record(
            event_type=AuditEventType.REGISTRATION_DUPLICATE,
            actor_email=data.email,
            outcome=AuditOutcome.REJECTED,
            source_ip=audit.client_ip(request),
            detail={"reason": "address already registered", "notified_owner": True},
        )
        return _REGISTER_GENERIC

    await audit.record(
        event_type=AuditEventType.REGISTRATION_ALLOWED,
        actor_id=user.id,
        actor_email=data.email,
        actor_name=user.name,
        outcome=AuditOutcome.SUCCESS,
        source_ip=audit.client_ip(request),
    )
    return _REGISTER_GENERIC


@router.post(
    "/verify-email",
    response_model=MessageResponse,
    dependencies=[Depends(auth_rate_limit)],
)
async def verify_email(
    data: VerifyEmailRequest, request: Request, db: AsyncSession = Depends(get_db, scope="function")
) -> MessageResponse:
    """Consume a verification token and enable the account, on proof of the
    password chosen at registration. An invalid, expired or used token and a
    wrong password all yield the same generic failure (non-enumerating)."""
    user = await verification_service.verify_token(db, data.token, data.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification link, or the wrong password",
        )
    actor_email = await audit.email_for(db, user.id)
    actor_id, actor_name = user.id, user.name
    await db.commit()  # the record below must describe a saved change
    await audit.record(
        event_type=AuditEventType.EMAIL_VERIFIED,
        actor_id=actor_id,
        actor_email=actor_email,
        actor_name=actor_name,
        outcome=AuditOutcome.SUCCESS,
        source_ip=audit.client_ip(request),
    )
    return MessageResponse(detail="Email verified. You can now sign in.")


@router.post(
    "/resend-verification",
    response_model=MessageResponse,
    dependencies=[Depends(auth_rate_limit)],
)
async def resend_verification(
    data: ResendVerificationRequest,
    request: Request,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MessageResponse:
    """Resend the verification email. ALWAYS returns the same generic response, and
    only actually sends when a matching unverified account exists."""
    await enforce_registration_limits(request, data.email)
    sent = await verification_service.resend_verification(db, data.email)
    await audit.record(
        event_type=AuditEventType.VERIFICATION_RESENT,
        actor_email=data.email,
        outcome=AuditOutcome.SUCCESS if sent else AuditOutcome.REJECTED,
        source_ip=audit.client_ip(request),
        detail={"sent": sent},
    )
    return _RESEND_GENERIC


@router.post("/login", response_model=MeResponse, dependencies=[Depends(auth_rate_limit)])
async def login(
    data: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    await ensure_login_allowed(request, data.email)
    user = await auth_service.authenticate_local(db, data.email, data.password)
    if user is None:
        record_login_failure(data.email)
        # Single generic error for both unknown email and wrong password. The
        # audit record captures the attempt (email + ip) even though the request
        # 401s — the audit write is an independent, committed transaction.
        await audit.record(
            event_type=AuditEventType.LOGIN_FAILURE,
            actor_email=data.email,
            outcome=AuditOutcome.FAILURE,
            source_ip=audit.client_ip(request),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    _set_session_cookie(response, create_access_token(user.id, user.token_version))
    await db.commit()  # a rehashed password is saved before success is recorded
    await audit.record(
        event_type=AuditEventType.LOGIN_SUCCESS,
        actor_id=user.id,
        actor_email=data.email,
        actor_name=user.name,
        outcome=AuditOutcome.SUCCESS,
        source_ip=audit.client_ip(request),
    )
    return user


@router.post("/logout", response_model=MessageResponse)
async def logout(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MessageResponse:
    # The cookie is cleared whatever state the session is in. A session already
    # ended elsewhere (logout on another device, a password change, expiry) must
    # still be able to sign this browser out, or the tab is stuck showing data.
    _clear_session_cookie(response)
    user = await authenticate_token(db, request.cookies.get(settings.COOKIE_NAME))
    if user is None:
        return MessageResponse(detail="Logged out")
    # Bump the revocation counter so EVERY outstanding token for this user (this
    # device and any other) is rejected on its next request — logout = logged out
    # everywhere. Password reset and password change bump it too. Role changes
    # and deletion need no bump, because every request re-reads the user.
    await sessions.revoke_sessions(db, user)
    await audit.record_for_user(
        db, event_type=AuditEventType.LOGOUT, actor=user, request=request,
        outcome=AuditOutcome.SUCCESS,
    )
    return MessageResponse(detail="Logged out")


@router.get("/me", response_model=MeResponse)
async def me(user: User = Depends(get_current_user)) -> User:
    return user


# --- Password recovery ------------------------------------------------------
@router.post(
    "/password-reset/request",
    response_model=MessageResponse,
    dependencies=[Depends(auth_rate_limit)],
)
async def request_password_reset(
    data: PasswordResetRequest,
    request: Request,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MessageResponse:
    """Email a password-reset link. ALWAYS returns the same generic response, and
    only actually sends when a matching verified account exists.

    Whether an email went out is recorded to the root-only audit log, never to the
    caller — that split is what lets the operator see reality while the endpoint
    stays silent about it."""
    await enforce_password_reset_limits(request, data.email)
    sent = await password_reset_service.request_reset(db, data.email)
    await audit.record(
        event_type=AuditEventType.PASSWORD_RESET_REQUESTED,
        actor_email=data.email,
        outcome=AuditOutcome.SUCCESS if sent else AuditOutcome.REJECTED,
        source_ip=audit.client_ip(request),
        detail={"sent": sent},
    )
    return _RESET_REQUEST_GENERIC


@router.post(
    "/password-reset/confirm",
    response_model=MessageResponse,
    dependencies=[Depends(auth_rate_limit)],
)
async def confirm_password_reset(
    data: PasswordResetConfirmRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MessageResponse:
    """Consume a reset token and set the new password.

    The token is the only authority: there is no user id or email in the request,
    so this cannot be pointed at an account the caller has not been emailed a link
    for. Any invalid, expired, or already-used token yields one generic failure.

    On success every session for that user is revoked (``token_version``), so a
    reset genuinely evicts whoever prompted it. The caller is left signed out and
    signs in with the new password."""
    user = await password_reset_service.reset_password(db, data.token, data.new_password)
    if user is None:
        raise _RESET_TOKEN_INVALID

    # Snapshot identity BEFORE the commit, while the session is still loaded.
    actor_email = await audit.email_for(db, user.id)
    actor_id, actor_name = user.id, user.name
    await db.commit()

    await audit.record(
        event_type=AuditEventType.PASSWORD_RESET,
        actor_id=actor_id,
        actor_email=actor_email,
        actor_name=actor_name,
        outcome=AuditOutcome.SUCCESS,
        source_ip=audit.client_ip(request),
    )
    # Whatever cookie the caller arrived with is dead now (token_version moved);
    # clear it so the SPA does not sit on a stale session.
    _clear_session_cookie(response)
    return MessageResponse(detail="Password updated. Sign in with your new password.")


@router.post(
    "/change-password",
    response_model=MessageResponse,
    dependencies=[Depends(auth_rate_limit)],
)
async def change_password(
    data: ChangePasswordRequest,
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MessageResponse:
    """Change your own password. Requires the CURRENT password, so a stolen session
    alone cannot lock the owner out.

    Succeeds → every session minted before now is revoked, and the caller (who just
    proved they know the password) gets a fresh cookie. Net effect: other sessions
    are evicted, this one continues."""
    await user_auth_rate_limit(request, user.id)
    changed = await auth_service.change_password(
        db, user, data.current_password, data.new_password
    )
    if not changed:
        await audit.record(
            event_type=AuditEventType.PASSWORD_CHANGED,
            actor_id=user.id,
            actor_email=await audit.email_for(db, user.id),
            actor_name=user.name,
            outcome=AuditOutcome.FAILURE,
            source_ip=audit.client_ip(request),
            detail={"reason": "current password incorrect"},
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )

    actor_email = await audit.email_for(db, user.id)
    new_version = user.token_version
    await db.commit()

    await audit.record(
        event_type=AuditEventType.PASSWORD_CHANGED,
        actor_id=user.id,
        actor_email=actor_email,
        actor_name=user.name,
        outcome=AuditOutcome.SUCCESS,
        source_ip=audit.client_ip(request),
    )
    # Re-issue at the NEW token_version: this session survives, every other one is
    # already dead.
    _set_session_cookie(response, create_access_token(user.id, new_version))
    return MessageResponse(detail="Password changed. Other sessions have been signed out.")
