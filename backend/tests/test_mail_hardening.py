"""Mail transport and the no-SMTP production posture.

Two guarantees:

1. Every TLS mode verifies the mail server's certificate and hostname, so a
   network attacker cannot read SMTP credentials or emailed reset links.
2. A production instance (ENFORCE_SECURE_CONFIG) with no SMTP never writes a
   link into its logs, keeps self-registration closed, and refuses to open it
   from Settings. The dev fallback stays as it was for development and tests.
"""

from __future__ import annotations

import logging
import ssl
import uuid

import pytest

from config import settings
from services import mailer

API = settings.API_PREFIX
PW = "correct-horse-battery-staple"


class _CapturingSMTP:
    contexts: list = []

    def __init__(self, host, port, timeout=None, context=None):
        if context is not None:
            _CapturingSMTP.contexts.append(context)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        _CapturingSMTP.contexts.append(context)

    def login(self, user, password):
        pass

    def send_message(self, msg):
        pass


@pytest.mark.parametrize("mode", ["ssl", "starttls"])
async def test_tls_modes_verify_the_server_certificate(monkeypatch, mode):
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(settings, "SMTP_TLS", mode)
    monkeypatch.setattr(mailer.smtplib, "SMTP", _CapturingSMTP)
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", _CapturingSMTP)
    _CapturingSMTP.contexts = []

    assert await mailer.send_verification_email("to@example.com", "tok") is True

    assert len(_CapturingSMTP.contexts) == 1, "TLS must be set up with an explicit context"
    ctx = _CapturingSMTP.contexts[0]
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True


@pytest.fixture
def prod_without_smtp(monkeypatch):
    monkeypatch.setattr(settings, "ENFORCE_SECURE_CONFIG", True)
    monkeypatch.setattr(settings, "SMTP_HOST", "")
    mailer.dev_clear()
    yield
    mailer.dev_clear()


async def test_prod_without_smtp_never_logs_a_reset_link(
    client, make_user, monkeypatch, caplog, reset_rate_limiter
):
    user = await make_user("consultant")  # registered before production mode applies
    monkeypatch.setattr(settings, "ENFORCE_SECURE_CONFIG", True)
    monkeypatch.setattr(settings, "SMTP_HOST", "")
    mailer.dev_clear()
    caplog.set_level(logging.DEBUG)

    r = await client.post(f"{API}/auth/password-reset/request", json={"email": user.email})

    assert r.status_code == 200  # same generic answer as always
    assert "token=" not in caplog.text
    assert "reset-password" not in caplog.text
    assert mailer.dev_last_reset_link(user.email) is None


async def test_prod_without_smtp_sends_return_false_without_a_link(prod_without_smtp, caplog):
    caplog.set_level(logging.DEBUG)
    assert await mailer.send_verification_email("a@example.com", "secret-tok") is False
    assert await mailer.send_password_reset_email("a@example.com", "secret-tok") is False
    assert "secret-tok" not in caplog.text
    assert mailer.dev_last_link("a@example.com") is None


async def test_dev_fallback_still_records_links(monkeypatch):
    monkeypatch.setattr(settings, "ENFORCE_SECURE_CONFIG", False)
    monkeypatch.setattr(settings, "SMTP_HOST", "")
    mailer.dev_clear()
    assert await mailer.send_password_reset_email("dev@example.com", "tok") is True
    assert mailer.dev_last_reset_link("dev@example.com") is not None
    mailer.dev_clear()


async def test_prod_without_smtp_keeps_registration_closed(
    client, prod_without_smtp, reset_instance_config, reset_rate_limiter
):
    # crew.internal is allowlisted in the test environment, so this would
    # normally register. Without a way to deliver the link it must not.
    email = f"{uuid.uuid4().hex[:8]}@crew.internal"
    r = await client.post(
        f"{API}/auth/register", json={"name": "x", "email": email, "password": PW}
    )
    assert r.status_code == 403, r.text


async def test_prod_without_smtp_refuses_to_open_registration_in_settings(
    make_user, monkeypatch, reset_instance_config
):
    root = await make_user("root")
    monkeypatch.setattr(settings, "ENFORCE_SECURE_CONFIG", True)
    monkeypatch.setattr(settings, "SMTP_HOST", "")
    c = root.client

    r = await c.post(f"{API}/settings/registration-domains", json={"domain": "new.example"})
    assert r.status_code == 409, r.text
    r = await c.post(f"{API}/settings/registration-emails", json={"email": "x@new.example"})
    assert r.status_code == 409, r.text

    current = (await c.get(f"{API}/settings")).json()
    r = await c.put(
        f"{API}/settings",
        json={**current, "allowed_registration_domains": [*current["allowed_registration_domains"], "new.example"]},
    )
    assert r.status_code == 409, r.text
    assert "new.example" not in (await c.get(f"{API}/settings")).json()["allowed_registration_domains"]

    # Closing registration and unrelated settings changes still work.
    r = await c.put(
        f"{API}/settings",
        json={**current, "notes_policy_enabled": not current["notes_policy_enabled"]},
    )
    assert r.status_code == 200, r.text
    r = await c.put(
        f"{API}/settings",
        json={**current, "allowed_registration_domains": [], "allowed_registration_emails": []},
    )
    assert r.status_code == 200, r.text


async def test_settings_open_registration_when_smtp_is_configured(
    make_user, monkeypatch, reset_instance_config
):
    root = await make_user("root")
    monkeypatch.setattr(settings, "ENFORCE_SECURE_CONFIG", True)
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.com")
    r = await root.client.post(
        f"{API}/settings/registration-domains", json={"domain": "ok.example"}
    )
    assert r.status_code == 200, r.text
