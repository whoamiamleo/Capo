"""Outbound email — verification link delivery.

Provider-agnostic: when ``SMTP_HOST`` is configured, mail is sent over standard
SMTP (any provider — SES / Postmark / SendGrid / Gmail / self-hosted; no vendor
SDK), honouring the configured TLS mode. Otherwise, in development and tests only, the
DEV FALLBACK logs the link and records it in-process so the flow is fully
exercisable without a mail server. A production instance (ENFORCE_SECURE_CONFIG)
without SMTP sends nothing and logs no link, because a link in the logs is a
credential. Credentials are read from the environment,
never the database, and are never logged.

Send failures are NON-FATAL: a configured-but-failing send is caught, logged
operationally, and recorded to the security audit log as a send-failure event —
never raised into the caller, so a transient email error can never roll back a
legitimate registration (the user can retry via the resend path).
"""

from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import quote

from config import settings

logger = logging.getLogger("capo.mailer")

# DEV-FALLBACK record: the most recent link per email address, kept per flow so a
# reset link never masks a verification link (or vice versa) in tests. Only
# populated when SMTP is not configured (dev/test); never holds tokens in prod.
_dev_outbox: dict[str, str] = {}
_dev_reset_outbox: dict[str, str] = {}
# Registration-attempt notices carry no link, so this records the subject only —
# there is nothing actionable in one by design.
_dev_notice_outbox: dict[str, str] = {}


# Sends in flight. A real SMTP round trip takes hundreds of milliseconds, and
# whether one happens depends on whether the account exists, so sends run after
# the response rather than inside it. References are kept so a task is not
# collected mid-send.
_pending: set[asyncio.Task] = set()


async def deliver(send) -> None:
    """Hand a send to the background when a real transport is configured. The dev
    fallback and the production no-SMTP path do no network I/O, so they run
    inline and stay deterministic for tests."""
    if not settings.smtp_configured():
        await send
        return
    task = asyncio.create_task(send)
    _pending.add(task)
    task.add_done_callback(_pending.discard)


def pending_sends_empty() -> bool:
    return not _pending


async def drain(timeout: float = 10.0) -> None:
    """Give in-flight sends a chance to finish at shutdown."""
    if _pending:
        await asyncio.wait(set(_pending), timeout=timeout)


def build_verification_link(raw_token: str) -> str:
    """The URL the user clicks — the SPA's /verify route carrying the raw token."""
    base = settings.FRONTEND_BASE_URL.rstrip("/")
    return f"{base}/verify?token={quote(raw_token, safe='')}"


def build_password_reset_link(raw_token: str) -> str:
    """The URL the user clicks — the SPA's /reset-password route with the token."""
    base = settings.FRONTEND_BASE_URL.rstrip("/")
    return f"{base}/reset-password?token={quote(raw_token, safe='')}"


def _smtp_send(to_email: str, subject: str, body: str) -> None:
    """Blocking SMTP send honouring the configured TLS mode. Raises on failure."""
    msg = EmailMessage()
    msg["From"] = settings.SMTP_FROM or settings.SMTP_USERNAME
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    tls = settings.SMTP_TLS.strip().lower()
    # An explicit verifying context. Without one smtplib falls back to a context
    # that checks neither the certificate nor the hostname, so anyone on the path
    # could read the credentials and every emailed link.
    context = ssl.create_default_context()
    if tls == "ssl":  # implicit TLS (typically port 465)
        client = smtplib.SMTP_SSL(
            settings.SMTP_HOST, settings.SMTP_PORT, timeout=15, context=context
        )
    else:
        client = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15)
    with client as smtp:
        if tls == "starttls":  # upgrade cleartext → TLS (typically port 587)
            smtp.starttls(context=context)
        if settings.SMTP_USERNAME:
            smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
        smtp.send_message(msg)


def _undeliverable(kind: str, to_email: str) -> bool:
    """Production with no SMTP: nothing is sent and, above all, no link is logged.
    The operator learns that mail is not configured, never the token."""
    logger.warning(
        "SMTP not configured: %s email to %s was not sent (no link is logged in production)",
        kind,
        to_email,
    )
    return False


async def _audit_send_failure(to_email: str, exc: Exception) -> None:
    # Local import avoids a load-time import cycle (audit → models → …).
    from models.audit import AuditEventType, AuditOutcome
    from services import audit

    # Record the exception type + short message ONLY — never SMTP credentials
    # (they are not present in smtplib errors, and we do not add them).
    await audit.record(
        event_type=AuditEventType.EMAIL_SEND_FAILED,
        target_email=to_email,
        outcome=AuditOutcome.FAILURE,
        detail={"error": type(exc).__name__, "message": str(exc)[:200]},
    )


async def send_verification_email(to_email: str, raw_token: str) -> bool:
    """Send (or, in dev, record) the verification link. Returns whether it was
    sent/recorded. NEVER raises: a configured-but-failing SMTP send is caught,
    logged, and audited so registration is never rolled back by an email error."""
    link = build_verification_link(raw_token)
    subject = "Verify your Capo account"
    body = (
        "Welcome to Capo.\n\n"
        "Confirm this email to activate your account (the link expires in "
        f"{settings.EMAIL_VERIFICATION_EXPIRE_HOURS} hours):\n\n"
        f"{link}\n\n"
        "If you did not request this, you can ignore this message."
    )

    if not settings.smtp_configured() and not settings.mail_dev_fallback():
        return _undeliverable("verification", to_email)
    if settings.mail_dev_fallback():
        # DEV FALLBACK — no mail server: record + log the link so the flow is
        # testable. WARNING level so it is visible without extra log config.
        _dev_outbox[to_email.lower()] = link
        logger.warning(
            "SMTP not configured (dev fallback): verification link for %s: %s",
            to_email,
            link,
        )
        return True

    try:
        # Run the blocking SMTP call off the event loop.
        await asyncio.to_thread(_smtp_send, to_email, subject, body)
        return True
    except Exception as exc:  # non-fatal: log + audit, never propagate
        logger.error("SMTP send to %s failed: %s", to_email, type(exc).__name__)
        await _audit_send_failure(to_email, exc)
        return False


async def send_password_reset_email(to_email: str, raw_token: str) -> bool:
    """Send (or, in dev, record) the password-reset link. Same delivery path and
    same non-fatal contract as verification: a failing SMTP send is caught, logged
    and audited rather than raised, so an email outage cannot roll back the token
    that was already committed (the user simply requests another).

    The body is deliberately quiet about the account: it never states that an
    account exists in some particular state, only what the link does, so a message
    delivered to the wrong inbox reveals nothing beyond "someone typed this
    address into Capo".
    """
    link = build_password_reset_link(raw_token)
    subject = "Reset your Capo password"
    body = (
        "Someone asked to reset the password for this address on Capo.\n\n"
        "Set a new password with this link (it expires in "
        f"{settings.PASSWORD_RESET_EXPIRE_HOURS} hour"
        f"{'s' if settings.PASSWORD_RESET_EXPIRE_HOURS != 1 else ''} and can only "
        "be used once):\n\n"
        f"{link}\n\n"
        "If you did not request this, you can ignore this message. Your password "
        "will not change until the link is used."
    )

    if not settings.smtp_configured() and not settings.mail_dev_fallback():
        return _undeliverable("password-reset", to_email)
    if settings.mail_dev_fallback():
        # DEV FALLBACK — no mail server: record + log the link so the flow is
        # testable. WARNING level so it is visible without extra log config.
        _dev_reset_outbox[to_email.lower()] = link
        logger.warning(
            "SMTP not configured (dev fallback): password-reset link for %s: %s",
            to_email,
            link,
        )
        return True

    try:
        await asyncio.to_thread(_smtp_send, to_email, subject, body)
        return True
    except Exception as exc:  # non-fatal: log + audit, never propagate
        logger.error("SMTP reset send to %s failed: %s", to_email, type(exc).__name__)
        await _audit_send_failure(to_email, exc)
        return False


async def send_registration_attempt_email(to_email: str) -> bool:
    """Tell an EXISTING account that someone tried to register with its address.

    This is the other half of a non-enumerating registration: the prober is told
    nothing, so the person who can actually act on it — the owner — is told
    instead. It deliberately carries no link and no token: nothing here is
    actionable by whoever typed the address, and a reset link mailed on an
    unauthenticated stranger's say-so would be a gift to them.

    Same non-fatal contract as the other sends: a failure is logged and audited,
    never raised, so an email outage cannot turn a duplicate registration into a
    500 (which would itself be an enumeration signal).
    """
    subject = "Someone tried to register with your Capo address"
    body = (
        "Someone just tried to create a Capo account with this email address.\n\n"
        "You already have an account, so nothing was created and nothing has "
        "changed.\n\n"
        "If this was you, you can simply sign in. If you have forgotten your "
        "password, use the 'Forgot password?' link on the sign-in page.\n\n"
        "If it was not you, no action is needed — whoever tried was not told that "
        "this address is registered."
    )

    if not settings.smtp_configured() and not settings.mail_dev_fallback():
        return _undeliverable("registration-attempt", to_email)
    if settings.mail_dev_fallback():
        # DEV FALLBACK — no mail server: record + log so the flow is testable.
        _dev_notice_outbox[to_email.lower()] = subject
        logger.warning(
            "SMTP not configured (dev fallback): registration-attempt notice for %s",
            to_email,
        )
        return True

    try:
        await asyncio.to_thread(_smtp_send, to_email, subject, body)
        return True
    except Exception as exc:  # non-fatal: log + audit, never propagate
        logger.error("SMTP notice to %s failed: %s", to_email, type(exc).__name__)
        await _audit_send_failure(to_email, exc)
        return False


def dev_last_notice(to_email: str) -> str | None:
    """The last registration-attempt notice recorded for an address (dev/test)."""
    return _dev_notice_outbox.get(to_email.lower())


def dev_last_link(to_email: str) -> str | None:
    """Return the last verification link recorded for an address (dev/test only)."""
    return _dev_outbox.get(to_email.lower())


def dev_last_reset_link(to_email: str) -> str | None:
    """Return the last password-reset link recorded for an address (dev/test only)."""
    return _dev_reset_outbox.get(to_email.lower())


def dev_clear() -> None:
    """Clear the dev outboxes (test isolation)."""
    _dev_outbox.clear()
    _dev_reset_outbox.clear()
    _dev_notice_outbox.clear()
