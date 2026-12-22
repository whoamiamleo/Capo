"""Emailed links (web AND CLI, verification AND reset) must be built from the
configured public base URL, not localhost.

Root cause of the real-deployment breakage: the deploy flow never set
FRONTEND_BASE_URL, so it stayed at its ``http://localhost:5173`` default and every
emailed link (web verification, web reset, CLI verify-link, CLI reset-link) pointed
at localhost and could not resolve on the real domain. All four paths go through the
SAME two builders (``mailer.build_verification_link`` / ``build_password_reset_link``),
so there is one place to keep honest.

These tests configure a non-localhost public base URL (mirroring production) and
assert every path honours it and that the token still resolves end to end. The
matching preflight guard (``test_preflight.py``) is what fails against the old
behaviour: it refuses to boot in production when FRONTEND_BASE_URL is unset or
localhost.
"""

from __future__ import annotations

import uuid

import pytest

import manage
from config import settings
from helpers import set_verified, user_id_for
from services import mailer

API = settings.API_PREFIX
PW = "correct-horse-battery-staple"
NEW_PW = "an-entirely-different-passphrase"
PUBLIC = "https://capo.example.com"


def _email() -> str:
    return f"{uuid.uuid4().hex}@crew.internal"


def _link_from(capsys) -> str:
    """The URL a CLI command printed, as an operator would copy it."""
    out = capsys.readouterr().out
    for word in out.split():
        if word.startswith("http"):
            return word
    raise AssertionError(f"no link printed:\n{out}")


@pytest.fixture
def public_base(monkeypatch):
    """Configure a non-localhost public base URL, mirroring a real deployment."""
    monkeypatch.setattr(settings, "FRONTEND_BASE_URL", PUBLIC)
    return PUBLIC


# --- Shared builders (the single source for web AND CLI) --------------------
def test_verification_link_builder_honors_configured_base(public_base):
    link = mailer.build_verification_link("tok-123")
    assert link.startswith(f"{PUBLIC}/verify?token=")
    assert "localhost" not in link


def test_reset_link_builder_honors_configured_base(public_base):
    link = mailer.build_password_reset_link("tok-123")
    assert link.startswith(f"{PUBLIC}/reset-password?token=")
    assert "localhost" not in link


# --- WEB: registration verification email -----------------------------------
async def test_web_registration_sends_verification_link_with_configured_base(
    client, public_base
):
    email = _email()
    mailer.dev_clear()

    r = await client.post(
        f"{API}/auth/register", json={"name": "x", "email": email, "password": PW}
    )
    assert r.status_code == 201, r.text

    # The verification email is ACTUALLY sent on registration (recorded here in the
    # dev outbox because SMTP is not configured in tests).
    link = mailer.dev_last_link(email)
    assert link is not None, "registration did not send a verification email"
    assert link.startswith(f"{PUBLIC}/verify?token="), link
    assert "localhost" not in link

    # ...and the token resolves: the account verifies and can then log in.
    token = link.split("token=", 1)[1]
    assert (
        await client.post(f"{API}/auth/verify-email", json={"token": token, "password": PW})
    ).status_code == 200
    assert (
        await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    ).status_code == 200


# --- WEB: password-reset email ----------------------------------------------
async def test_web_reset_sends_link_with_configured_base(client, public_base):
    email = _email()
    assert (
        await client.post(
            f"{API}/auth/register", json={"name": "x", "email": email, "password": PW}
        )
    ).status_code == 201
    await set_verified(await user_id_for(email))
    mailer.dev_clear()

    r = await client.post(f"{API}/auth/password-reset/request", json={"email": email})
    assert r.status_code == 200, r.text

    link = mailer.dev_last_reset_link(email)
    assert link is not None, "reset request did not send an email"
    assert link.startswith(f"{PUBLIC}/reset-password?token="), link
    assert "localhost" not in link

    token = link.split("token=", 1)[1]
    assert (
        await client.post(
            f"{API}/auth/password-reset/confirm",
            json={"token": token, "new_password": NEW_PW},
        )
    ).status_code == 200
    assert (
        await client.post(
            f"{API}/auth/login", json={"email": email, "password": NEW_PW}
        )
    ).status_code == 200


# --- CLI: verify-link -------------------------------------------------------
async def test_cli_verify_link_uses_configured_base(client, capsys, public_base):
    email = _email()
    await client.post(
        f"{API}/auth/register", json={"name": "x", "email": email, "password": PW}
    )

    await manage._verify_link_command(email)
    link = _link_from(capsys)
    assert link.startswith(f"{PUBLIC}/verify?token="), link
    assert "localhost" not in link

    token = link.split("token=", 1)[1]
    assert (
        await client.post(f"{API}/auth/verify-email", json={"token": token, "password": PW})
    ).status_code == 200


# --- CLI: reset-link --------------------------------------------------------
async def test_cli_reset_link_uses_configured_base(client, capsys, public_base):
    email = _email()
    await client.post(
        f"{API}/auth/register", json={"name": "x", "email": email, "password": PW}
    )
    await set_verified(await user_id_for(email))

    await manage._reset_link_command(email)
    link = _link_from(capsys)
    assert link.startswith(f"{PUBLIC}/reset-password?token="), link
    assert "localhost" not in link

    token = link.split("token=", 1)[1]
    assert (
        await client.post(
            f"{API}/auth/password-reset/confirm",
            json={"token": token, "new_password": NEW_PW},
        )
    ).status_code == 200
