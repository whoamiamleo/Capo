"""Authentication: registration, login, cookie attributes, logout."""

from __future__ import annotations

import uuid

from config import settings
from helpers import set_verified, user_id_for

API = settings.API_PREFIX
PW = "correct-horse-battery-staple"


def _email() -> str:
    # crew.internal is the test env's baseline registration-allowlist domain.
    return f"{uuid.uuid4().hex}@crew.internal"


async def _register_and_verify(client, email: str) -> str:
    r = await client.post(
        f"{API}/auth/register", json={"name": "x", "email": email, "password": PW}
    )
    assert r.status_code == 201, r.text
    user_id = await user_id_for(email)
    await set_verified(user_id)
    return user_id


async def test_register_returns_a_generic_body_naming_no_account(client):
    """The response describes no account at all — that is what lets the duplicate
    path return the same thing. It certainly never carries the secret."""
    email = _email()
    r = await client.post(
        f"{API}/auth/register",
        json={"name": "Alice", "email": email, "password": PW},
    )
    assert r.status_code == 201
    body = r.json()
    assert set(body) == {"detail"}
    for leak in ("Alice", "password", "secret", "credentials", "is_verified", "id", "role"):
        assert leak not in str(body), f"register body leaks {leak!r}"

    # The account really was created, unverified — just not described to the caller.
    from helpers import user_id_for
    from database import AsyncSessionLocal
    from models.user import User
    import uuid as _uuid

    async with AsyncSessionLocal() as session:
        user = await session.get(User, _uuid.UUID(await user_id_for(email)))
        assert user is not None and user.is_verified is False


async def test_register_weak_password_rejected(client):
    r = await client.post(
        f"{API}/auth/register",
        json={"name": "x", "email": _email(), "password": "short"},
    )
    assert r.status_code == 422


async def test_register_invalid_email_rejected(client):
    r = await client.post(
        f"{API}/auth/register",
        json={"name": "x", "email": "not-an-email", "password": PW},
    )
    assert r.status_code == 422


async def test_register_duplicate_is_indistinguishable_from_a_new_account(client):
    """The headline: a taken address answers exactly like a free one.

    Registration used to reply 409 "An account with that email already exists",
    which handed an attacker a yes/no oracle for any address on the allowlist.
    """
    from services import mailer

    taken = _email()
    body = {"name": "x", "email": taken, "password": PW}
    first = await client.post(f"{API}/auth/register", json=body)
    assert first.status_code == 201
    # A VERIFIED account is the one an attacker would want to confirm exists. (An
    # unverified one is treated as unclaimed; see test_auth_hardening.)
    from helpers import set_verified, user_id_for

    await set_verified(await user_id_for(taken))

    mailer.dev_clear()
    dup = await client.post(f"{API}/auth/register", json=body)
    fresh = await client.post(
        f"{API}/auth/register", json={"name": "x", "email": _email(), "password": PW}
    )

    # Status AND body identical — nothing to tell them apart by.
    assert dup.status_code == fresh.status_code == 201
    assert dup.json() == fresh.json()
    assert "already" not in str(dup.json()).lower()
    assert "exist" not in str(dup.json()).lower()

    # The OWNER was told; the prober was not, and got no verification link.
    assert mailer.dev_last_notice(taken) is not None
    assert mailer.dev_last_link(taken) is None


async def test_login_success_sets_cookie(make_user):
    u = await make_user()
    me = await u.client.get(f"{API}/auth/me")
    assert me.status_code == 200
    assert me.json()["id"] == u.id


async def test_login_wrong_password(client, make_user):
    u = await make_user()
    r = await client.post(
        f"{API}/auth/login", json={"email": u.email, "password": "wrong-password-123"}
    )
    assert r.status_code == 401


async def test_login_unknown_user_is_generic_401(client):
    r = await client.post(
        f"{API}/auth/login",
        json={"email": _email(), "password": "whatever-123456"},
    )
    assert r.status_code == 401
    # Same generic message as wrong-password, so accounts can't be enumerated.
    assert r.json()["detail"] == "Invalid email or password"


async def test_me_requires_authentication(client):
    assert (await client.get(f"{API}/auth/me")).status_code == 401


async def test_logout_clears_cookie(make_user):
    u = await make_user()
    r = await u.client.post(f"{API}/auth/logout")
    assert r.status_code == 200
    assert "capo_access=" in r.headers.get("set-cookie", "")


async def test_email_is_case_insensitive(client):
    email = _email()
    await _register_and_verify(client, email)
    r = await client.post(
        f"{API}/auth/login", json={"email": email.upper(), "password": PW}
    )
    assert r.status_code == 200


async def test_cookie_security_attributes(client, monkeypatch):
    # Force the production cookie posture and assert the attributes are emitted.
    monkeypatch.setattr(settings, "COOKIE_SECURE", True)
    email = _email()
    await _register_and_verify(client, email)
    r = await client.post(
        f"{API}/auth/login", json={"email": email, "password": PW}
    )
    set_cookie = r.headers["set-cookie"].lower()
    assert "httponly" in set_cookie
    assert "secure" in set_cookie
    assert "samesite=lax" in set_cookie
