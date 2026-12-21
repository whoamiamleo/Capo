"""SMTP email sending: TLS-mode transport selection, dev fallback, and non-fatal
send failures (logged + audited, never raised). The SMTP transport is mocked —
no real network — and credentials must never appear in logs."""

from __future__ import annotations

import smtplib
import uuid

import pytest
from sqlalchemy import func, select

from config import settings
from models.audit import AuditLogEntry
from services import mailer

API = settings.API_PREFIX
PW = "correct-horse-battery-staple"
TO = "recipient@example.com"


class FakeSMTP:
    """Records the SMTP conversation instead of touching the network."""

    last: "FakeSMTP | None" = None

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port = host, port
        self.calls: list = []
        self.fail_on_send = False
        FakeSMTP.last = self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append(("login", user, password))

    def send_message(self, msg):
        if self.fail_on_send:
            raise smtplib.SMTPRecipientsRefused({TO: (550, b"rejected")})
        self.calls.append(("send", msg["From"], msg["To"], msg["Subject"]))


def _configure_smtp(monkeypatch, *, tls="starttls"):
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(settings, "SMTP_PORT", 587)
    monkeypatch.setattr(settings, "SMTP_USERNAME", "smtp-user")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "super-secret-smtp-pw")
    monkeypatch.setattr(settings, "SMTP_FROM", "no-reply@example.com")
    monkeypatch.setattr(settings, "SMTP_TLS", tls)


def _install_fake(monkeypatch, *, fail=False):
    def factory(host, port, timeout=None, context=None):
        smtp = FakeSMTP(host, port, timeout)
        smtp.fail_on_send = fail
        return smtp

    monkeypatch.setattr(mailer.smtplib, "SMTP", factory)
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", factory)


async def test_starttls_send_uses_correct_params(monkeypatch):
    _configure_smtp(monkeypatch, tls="starttls")
    _install_fake(monkeypatch)
    ok = await mailer.send_verification_email(TO, "raw-token-123")
    assert ok is True
    smtp = FakeSMTP.last
    assert (smtp.host, smtp.port) == ("smtp.example.com", 587)
    assert "starttls" in smtp.calls
    assert ("login", "smtp-user", "super-secret-smtp-pw") in smtp.calls
    sent = [c for c in smtp.calls if c[0] == "send"][0]
    assert sent[1] == "no-reply@example.com" and sent[2] == TO


async def test_ssl_mode_uses_smtp_ssl_without_starttls(monkeypatch):
    _configure_smtp(monkeypatch, tls="ssl")
    used = {}

    def ssl_factory(host, port, timeout=None, context=None):
        used["ssl"] = True
        return FakeSMTP(host, port, timeout)

    def plain_factory(host, port, timeout=None, context=None):
        used["plain"] = True
        return FakeSMTP(host, port, timeout)

    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", ssl_factory)
    monkeypatch.setattr(mailer.smtplib, "SMTP", plain_factory)

    await mailer.send_verification_email(TO, "tok")
    assert used.get("ssl") is True and "plain" not in used
    assert "starttls" not in FakeSMTP.last.calls  # implicit TLS: no upgrade


async def test_none_mode_no_tls_upgrade(monkeypatch):
    _configure_smtp(monkeypatch, tls="none")
    _install_fake(monkeypatch)
    await mailer.send_verification_email(TO, "tok")
    assert "starttls" not in FakeSMTP.last.calls


async def test_dev_fallback_logs_link_when_smtp_unset(monkeypatch):
    monkeypatch.setattr(settings, "SMTP_HOST", "")  # dev fallback
    mailer.dev_clear()
    # If any SMTP were attempted this would blow up (no server); it must not be.
    monkeypatch.setattr(mailer.smtplib, "SMTP", lambda *a, **k: pytest.fail("SMTP used in dev fallback"))
    ok = await mailer.send_verification_email(TO, "tok-abc")
    assert ok is True
    assert "tok-abc" in (mailer.dev_last_link(TO) or "")


async def test_send_failure_is_non_fatal_and_audited(monkeypatch, db_session):
    _configure_smtp(monkeypatch)
    _install_fake(monkeypatch, fail=True)
    marker = f"fail-{uuid.uuid4().hex[:8]}@example.com"

    # Never raises, returns False.
    ok = await mailer.send_verification_email(marker, "tok")
    assert ok is False

    # A send-failure audit event was recorded (own committed session).
    count = await db_session.scalar(
        select(func.count()).select_from(AuditLogEntry).where(
            AuditLogEntry.event_type == "email_send_failed",
            AuditLogEntry.target_email == marker,
        )
    )
    assert count == 1


async def test_credentials_never_logged(monkeypatch, caplog):
    _configure_smtp(monkeypatch)
    _install_fake(monkeypatch, fail=True)
    with caplog.at_level("WARNING"):
        await mailer.send_verification_email(TO, "tok")
    assert "super-secret-smtp-pw" not in caplog.text


async def test_registration_succeeds_when_smtp_send_fails(
    client, monkeypatch, reset_instance_config
):
    """A failing SMTP send must NOT roll back registration; the account is created
    unverified and the user can retry via resend."""
    _configure_smtp(monkeypatch)
    _install_fake(monkeypatch, fail=True)
    email = f"nonfatal-{uuid.uuid4().hex[:8]}@crew.internal"

    r = await client.post(
        f"{API}/auth/register", json={"name": "NF", "email": email, "password": PW}
    )
    assert r.status_code == 201
    # The body names no account; the account itself is where the state lives.
    from helpers import user_id_for
    from database import AsyncSessionLocal
    from models.user import User
    import uuid as _uuid

    async with AsyncSessionLocal() as session:
        created = await session.get(User, _uuid.UUID(await user_id_for(email)))
    assert created is not None and created.is_verified is False

    # Resend still returns the generic 200 (send fails again, still non-fatal).
    rr = await client.post(f"{API}/auth/resend-verification", json={"email": email})
    assert rr.status_code == 200
