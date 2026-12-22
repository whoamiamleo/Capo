"""Account-security hardening.

- Verification proves knowledge of the password, so an attacker who registers
  someone else's address cannot have the owner activate the attacker's password.
- Registering again for an unverified address replaces its password and link.
- Every password change ends sessions and outstanding reset links.
- token_version is bumped atomically and one-time tokens are consumed atomically.
- Hashing runs off the event loop. Change-password is throttled, and failed logins
  are limited per account as well as per IP (IPv6 keyed by /64).
"""

from __future__ import annotations

import asyncio
import threading
import time
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from config import settings
from database import AsyncSessionLocal
from main import app
from models.password_reset import PasswordResetToken
from models.user import User
from services import mailer

API = settings.API_PREFIX
PW = "correct-horse-battery-staple"
ATTACKER_PW = "attacker-chosen-pass-2026"


def _email() -> str:
    return f"{uuid.uuid4().hex[:10]}@crew.internal"


def _token(link: str) -> str:
    return link.split("token=", 1)[1]


async def _register(client, email, password, name="x"):
    return await client.post(
        f"{API}/auth/register", json={"name": name, "email": email, "password": password}
    )


async def _login(client, email, password):
    return await client.post(f"{API}/auth/login", json={"email": email, "password": password})


async def _reset_tokens(user_id: str) -> int:
    async with AsyncSessionLocal() as s:
        return await s.scalar(
            select(func.count()).select_from(PasswordResetToken).where(
                PasswordResetToken.user_id == uuid.UUID(user_id)
            )
        )


async def _version(user_id: str) -> int:
    async with AsyncSessionLocal() as s:
        return (await s.get(User, uuid.UUID(user_id))).token_version


# --- Squatting an unverified address ----------------------------------------
async def test_verification_link_alone_cannot_activate_someone_elses_password(client):
    victim = _email()
    assert (await _register(client, victim, ATTACKER_PW)).status_code == 201
    token = _token(mailer.dev_last_link(victim))

    # The owner clicks the link they never asked for. Without the password that
    # was chosen at registration, nothing is activated and the link survives.
    r = await client.post(f"{API}/auth/verify-email", json={"token": token, "password": PW})
    assert r.status_code == 400, r.text
    assert (await _login(client, victim, ATTACKER_PW)).status_code == 401
    r = await client.post(f"{API}/auth/verify-email", json={"token": token})
    assert r.status_code == 422  # the password is required

    # The person who chose the password can still verify with the same link.
    r = await client.post(
        f"{API}/auth/verify-email", json={"token": token, "password": ATTACKER_PW}
    )
    assert r.status_code == 200, r.text


async def test_registering_again_replaces_an_unverified_accounts_password(client):
    victim = _email()
    first = await _register(client, victim, ATTACKER_PW, name="Squatter")
    attacker_token = _token(mailer.dev_last_link(victim))

    second = await _register(client, victim, PW, name="Owner")
    assert second.status_code == first.status_code == 201
    assert second.json() == first.json()  # indistinguishable answers

    owner_token = _token(mailer.dev_last_link(victim))
    assert owner_token != attacker_token
    r = await client.post(
        f"{API}/auth/verify-email", json={"token": attacker_token, "password": ATTACKER_PW}
    )
    assert r.status_code == 400  # the squatter's link is dead
    r = await client.post(f"{API}/auth/verify-email", json={"token": owner_token, "password": PW})
    assert r.status_code == 200, r.text

    assert (await _login(client, victim, ATTACKER_PW)).status_code == 401
    me = await _login(client, victim, PW)
    assert me.status_code == 200 and me.json()["name"] == "Owner"


async def test_registering_a_verified_address_changes_nothing(client, make_user):
    owner = await make_user("consultant")
    r = await _register(client, owner.email, ATTACKER_PW)
    assert r.status_code == 201
    assert (await _login(client, owner.email, ATTACKER_PW)).status_code == 401
    assert (await _login(client, owner.email, owner.password)).status_code == 200


# --- Sessions and reset links end on every password change --------------------
async def test_change_password_drops_outstanding_reset_links(client, make_user):
    u = await make_user("consultant")
    await client.post(f"{API}/auth/password-reset/request", json={"email": u.email})
    token = _token(mailer.dev_last_reset_link(u.email))

    r = await u.client.post(
        f"{API}/auth/change-password",
        json={"current_password": u.password, "new_password": "brand-new-pass-2026"},
    )
    assert r.status_code == 200
    assert await _reset_tokens(u.id) == 0
    r = await client.post(
        f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": ATTACKER_PW}
    )
    assert r.status_code == 400


async def test_create_root_recovery_revokes_sessions_and_reset_links(
    client, make_user, root_env
):
    import manage

    email = _email()
    async with AsyncSessionLocal() as db:
        root, created = await manage.create_root(db, email, PW)
        await db.commit()
    assert created
    rc = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
    assert (await _login(rc, email, PW)).status_code == 200
    await client.post(f"{API}/auth/password-reset/request", json={"email": email})
    assert await _reset_tokens(str(root.id)) == 1

    async with AsyncSessionLocal() as db:
        _, created = await manage.create_root(db, email, "recovered-root-pass-2026")
        await db.commit()
    assert not created
    assert (await rc.get(f"{API}/auth/me")).status_code == 401
    assert await _reset_tokens(str(root.id)) == 0
    await rc.aclose()


async def test_create_root_promotion_revokes_sessions(client, make_user, root_env):
    import manage

    u = await make_user("lead")
    async with AsyncSessionLocal() as db:
        await manage.create_root(db, u.email, "promoted-root-pass-2026")
        await db.commit()
    assert (await u.client.get(f"{API}/auth/me")).status_code == 401


# --- Atomic counters and single-use tokens -----------------------------------
async def test_token_version_bump_is_atomic(make_user):
    from services.sessions import revoke_sessions

    u = await make_user("consultant")
    start = await _version(u.id)
    async with AsyncSessionLocal() as stale, AsyncSessionLocal() as other:
        stale_user = await stale.get(User, uuid.UUID(u.id))  # holds version N
        await revoke_sessions(other, await other.get(User, uuid.UUID(u.id)))
        await other.commit()  # N + 1
        new = await revoke_sessions(stale, stale_user)
        await stale.commit()
    assert new == start + 2
    assert await _version(u.id) == start + 2


async def test_reset_link_is_redeemed_once_under_concurrency(client, make_user):
    u = await make_user("consultant")
    await client.post(f"{API}/auth/password-reset/request", json={"email": u.email})
    token = _token(mailer.dev_last_reset_link(u.email))

    async def confirm(pw):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
            return (await c.post(
                f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": pw}
            )).status_code

    codes = await asyncio.gather(*(confirm(f"concurrent-pass-{i}-2026") for i in range(4)))
    assert sorted(codes) == [200, 400, 400, 400], codes


# --- Hashing off the event loop, throttling -----------------------------------
async def test_password_hashing_runs_off_the_event_loop(client, make_user, monkeypatch):
    import security

    u = await make_user("consultant")
    loop_thread = threading.get_ident()
    seen: list[int] = []
    real_verify, real_dummy = security.verify_password, security.dummy_verify

    def spy_verify(*a, **kw):
        seen.append(threading.get_ident())
        return real_verify(*a, **kw)

    def spy_dummy(*a, **kw):
        seen.append(threading.get_ident())
        return real_dummy(*a, **kw)

    monkeypatch.setattr(security, "verify_password", spy_verify)
    monkeypatch.setattr(security, "dummy_verify", spy_dummy)
    await _login(client, u.email, u.password)
    await _login(client, _email(), PW)  # unknown account: the dummy verify
    await u.client.post(
        f"{API}/auth/change-password",
        json={"current_password": "wrong-wrong-wrong", "new_password": "brand-new-pass-2026"},
    )
    assert len(seen) == 3 and loop_thread not in seen


async def test_change_password_is_throttled(make_user, monkeypatch, reset_rate_limiter):
    u = await make_user("consultant")
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    codes = [
        (await u.client.post(
            f"{API}/auth/change-password",
            json={"current_password": "wrong-wrong-wrong", "new_password": "brand-new-pass-2026"},
        )).status_code
        for _ in range(settings.RATE_LIMIT_AUTH_MAX + 1)
    ]
    assert codes[-1] == 429, codes


async def test_failed_logins_are_limited_per_account_across_ips(
    make_user, monkeypatch, reset_rate_limiter
):
    u = await make_user("consultant")
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    for i in range(settings.RATE_LIMIT_LOGIN_FAILURES_MAX):
        async with AsyncClient(
            transport=ASGITransport(app=app, client=(f"203.0.113.{i + 1}", 1)),
            base_url="http://testserver",
        ) as c:
            assert (await _login(c, u.email, "wrong-wrong-wrong")).status_code == 401
    async with AsyncClient(
        transport=ASGITransport(app=app, client=("198.51.100.7", 1)), base_url="http://testserver"
    ) as c:
        r = await _login(c, u.email, u.password)
    assert r.status_code == 429, r.text


async def test_successful_logins_do_not_count_against_the_account(
    make_user, monkeypatch, reset_rate_limiter
):
    u = await make_user("consultant")
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_MAX", 1000)
    for _ in range(settings.RATE_LIMIT_LOGIN_FAILURES_MAX + 2):
        assert (await _login(u.client, u.email, u.password)).status_code == 200


def test_ipv6_clients_share_a_bucket_per_64():
    from ratelimit import ip_key

    assert ip_key("2001:db8:1:2::1") == ip_key("2001:db8:1:2:ffff:ffff:ffff:ffff")
    assert ip_key("2001:db8:1:2::1") != ip_key("2001:db8:1:3::1")
    assert ip_key("203.0.113.9") == "203.0.113.9"
    assert ip_key("::ffff:203.0.113.9") == "203.0.113.9"
    assert ip_key("not-an-ip") == "not-an-ip"


# --- Smaller correctness items ------------------------------------------------
def test_garbage_stored_hash_is_a_mismatch_not_an_error():
    from security import needs_rehash, verify_password

    assert verify_password("not-an-argon2-hash", "anything") is False
    assert needs_rehash("not-an-argon2-hash") is False


@pytest.mark.parametrize("weak", [" " * 12, "a" * 12, "\t" * 14])
async def test_whitespace_or_single_character_passwords_are_rejected(client, weak):
    r = await _register(client, _email(), weak)
    assert r.status_code == 422, r.text


async def test_reset_mail_goes_to_the_stored_address(client, make_user, monkeypatch):
    u = await make_user("consultant")
    sent: list[str] = []

    async def capture(to_email, raw_token):
        sent.append(to_email)
        return True

    monkeypatch.setattr(mailer, "send_password_reset_email", capture)
    await client.post(
        f"{API}/auth/password-reset/request", json={"email": f"  {u.email.upper()}  "}
    )
    assert sent == [u.email]


async def test_smtp_delivery_does_not_hold_up_the_response(client, make_user, monkeypatch):
    u = await make_user("consultant")
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.com")
    delivered = asyncio.Event()

    def slow_send(to_email, subject, body):
        time.sleep(1.0)

    async def watch():
        while not mailer.pending_sends_empty():
            await asyncio.sleep(0.05)
        delivered.set()

    monkeypatch.setattr(mailer, "_smtp_send", slow_send)
    started = time.monotonic()
    r = await client.post(f"{API}/auth/password-reset/request", json={"email": u.email})
    elapsed = time.monotonic() - started
    assert r.status_code == 200
    assert elapsed < 0.5, elapsed
    await asyncio.wait_for(watch(), 5)


# --- Logout and audit ordering -------------------------------------------------
async def test_logout_with_a_dead_session_still_clears_the_cookie(make_user):
    u = await make_user("consultant")
    other = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
    await _login(other, u.email, u.password)
    assert (await other.post(f"{API}/auth/logout")).status_code == 200  # revokes u's cookie

    r = await u.client.post(f"{API}/auth/logout")
    assert r.status_code == 200, r.text
    assert settings.COOKIE_NAME in r.headers.get("set-cookie", "")
    anon = await AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver").post(
        f"{API}/auth/logout"
    )
    assert anon.status_code == 200
    await other.aclose()


async def test_verify_email_audit_matches_db(client, caplog):
    from database import get_db
    from models.audit import AuditLogEntry

    email = _email()
    await _register(client, email, PW)
    token = _token(mailer.dev_last_link(email))

    async def _rolling_back_db():
        async with AsyncSessionLocal() as session:
            try:
                yield session
            finally:
                await session.rollback()
                await session.close()

    app.dependency_overrides[get_db] = _rolling_back_db
    try:
        r = await client.post(f"{API}/auth/verify-email", json={"token": token, "password": PW})
    finally:
        app.dependency_overrides.pop(get_db, None)
    from helpers import user_id_for

    uid = uuid.UUID(await user_id_for(email))
    async with AsyncSessionLocal() as s:
        verified = (await s.get(User, uid)).is_verified
        audited = await s.scalar(
            select(func.count()).select_from(AuditLogEntry).where(
                AuditLogEntry.event_type == "email_verified", AuditLogEntry.actor_user_id == uid
            )
        )
    assert bool(audited) == verified, r.status_code
