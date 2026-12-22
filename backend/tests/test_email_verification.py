"""Email verification — account-disabled-until-verified, token lifecycle, the
non-enumerating login/resend surfaces, and the registration/resend rate limits.

Adversarial focus: token replay/reuse/expiry/guessing, enumeration via
login/resend, rate-limit per-IP and per-email, and that a verified account is
still only a consultant (privilege state unchanged)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from config import settings
from helpers import set_verified, user_id_for
from main import app
from models.email_verification import EmailVerificationToken
from services import mailer

API = settings.API_PREFIX
PW = "correct-horse-battery-staple"


def _email() -> str:
    return f"{uuid.uuid4().hex}@crew.internal"


def _client(ip: str = "10.0.0.1") -> AsyncClient:
    # Distinct source IPs let us prove per-IP vs per-email limiting independently.
    return AsyncClient(
        transport=ASGITransport(app=app, client=(ip, 40000)),
        base_url="http://testserver",
    )


async def _register(client, email: str):
    return await client.post(
        f"{API}/auth/register", json={"name": "x", "email": email, "password": PW}
    )


def _token_from_outbox(email: str) -> str:
    link = mailer.dev_last_link(email)
    assert link, f"no verification link recorded for {email}"
    return parse_qs(urlparse(link).query)["token"][0]


# --- Registration creates a disabled account + a hashed token --------------
async def test_registration_creates_unverified_account_and_hashed_token(
    client, db_session, reset_instance_config
):
    mailer.dev_clear()
    email = _email()
    r = await _register(client, email)
    assert r.status_code == 201
    uid = uuid.UUID(await user_id_for(email))
    # The response names no account (non-enumeration), so the unverified state is
    # asserted where it lives.
    from models.user import User

    assert (await db_session.get(User, uid)).is_verified is False

    # Exactly one token, stored ONLY as the sha256 of the raw token in the link.
    raw = _token_from_outbox(email)
    row = (
        await db_session.execute(
            select(EmailVerificationToken).where(EmailVerificationToken.user_id == uid)
        )
    ).scalar_one()
    assert row.token_hash == hashlib.sha256(raw.encode()).hexdigest()
    assert row.token_hash != raw  # never the raw value at rest


# --- Login is gated for unverified accounts, non-enumerating ---------------
async def test_unverified_login_refused_and_non_enumerating(client, reset_instance_config):
    email = _email()
    await _register(client, email)  # not verified

    # Correct password, but unverified → SAME generic failure as a wrong password.
    r = await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 401
    assert r.json()["detail"] == "Invalid email or password"

    wrong = await client.post(
        f"{API}/auth/login", json={"email": email, "password": "totally-wrong-000"}
    )
    unknown = await client.post(
        f"{API}/auth/login", json={"email": _email(), "password": PW}
    )
    # Unverified, wrong-password, and unknown-user are indistinguishable.
    assert r.json()["detail"] == wrong.json()["detail"] == unknown.json()["detail"]
    assert r.status_code == wrong.status_code == unknown.status_code == 401


async def test_verification_enables_login(client, reset_instance_config):
    mailer.dev_clear()
    email = _email()
    await _register(client, email)
    token = _token_from_outbox(email)

    v = await client.post(f"{API}/auth/verify-email", json={"token": token, "password": PW})
    assert v.status_code == 200

    login = await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    assert login.status_code == 200
    assert "capo_access=" in login.headers.get("set-cookie", "")


# --- Token: single-use, expiring, re-request invalidates prior -------------
async def test_token_is_single_use(client, reset_instance_config):
    mailer.dev_clear()
    email = _email()
    await _register(client, email)
    token = _token_from_outbox(email)

    assert (await client.post(f"{API}/auth/verify-email", json={"token": token, "password": PW})).status_code == 200
    # Replay of the consumed token → generic failure.
    replay = await client.post(f"{API}/auth/verify-email", json={"token": token, "password": PW})
    assert replay.status_code == 400
    assert replay.json()["detail"] == "Invalid or expired verification link, or the wrong password"


async def test_expired_token_rejected(client, db_session, reset_instance_config):
    mailer.dev_clear()
    email = _email()
    await _register(client, email)
    uid = uuid.UUID(await user_id_for(email))
    token = _token_from_outbox(email)

    # Force the token into the past.
    row = (
        await db_session.execute(
            select(EmailVerificationToken).where(EmailVerificationToken.user_id == uid)
        )
    ).scalar_one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
    await db_session.commit()

    v = await client.post(f"{API}/auth/verify-email", json={"token": token, "password": PW})
    assert v.status_code == 400
    # Account stays disabled; login still refused.
    assert (
        await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    ).status_code == 401

    # The expired row is REALLY gone, not just deleted-then-rolled-back. This used
    # to be flushed inside a request that answers 400, and an HTTPException unwinds
    # the transaction — so the reap the code claimed to do never survived. Asserting
    # the 400 alone could not see that; asserting the row can.
    db_session.expire_all()
    left = (
        await db_session.execute(
            select(EmailVerificationToken).where(EmailVerificationToken.user_id == uid)
        )
    ).scalars().all()
    assert left == []


async def test_resend_invalidates_prior_token_and_keeps_one_active(
    client, db_session, reset_instance_config
):
    mailer.dev_clear()
    email = _email()
    await _register(client, email)
    uid = uuid.UUID(await user_id_for(email))
    first_token = _token_from_outbox(email)

    mailer.dev_clear()
    resend = await client.post(f"{API}/auth/resend-verification", json={"email": email})
    assert resend.status_code == 200
    second_token = _token_from_outbox(email)
    assert second_token != first_token

    # Exactly one active token per user.
    count = await db_session.scalar(
        select(func.count()).select_from(EmailVerificationToken).where(
            EmailVerificationToken.user_id == uid
        )
    )
    assert count == 1

    # The old link is dead; the new one works.
    assert (
        await client.post(f"{API}/auth/verify-email", json={"token": first_token, "password": PW})
    ).status_code == 400
    assert (
        await client.post(f"{API}/auth/verify-email", json={"token": second_token, "password": PW})
    ).status_code == 200


async def test_random_token_generic_failure(client, reset_instance_config):
    r = await client.post(f"{API}/auth/verify-email", json={"token": "not-a-real-token", "password": PW})
    assert r.status_code == 400
    assert r.json()["detail"] == "Invalid or expired verification link, or the wrong password"


# --- Resend is non-enumerating --------------------------------------------
async def test_resend_is_non_enumerating(client, db_session, reset_instance_config):
    # (a) unverified account, (b) already-verified, (c) nonexistent — identical response.
    unverified = _email()
    await _register(client, unverified)

    verified = _email()
    await _register(client, verified)
    await set_verified(await user_id_for(verified))

    nonexistent = _email()

    responses = []
    for email in (unverified, verified, nonexistent):
        r = await client.post(f"{API}/auth/resend-verification", json={"email": email})
        responses.append(r)
    assert {r.status_code for r in responses} == {200}
    assert len({r.json()["detail"] for r in responses}) == 1  # one identical message

    # Only the unverified account actually triggers a send.
    mailer.dev_clear()
    await client.post(f"{API}/auth/resend-verification", json={"email": verified})
    assert mailer.dev_last_link(verified) is None
    await client.post(f"{API}/auth/resend-verification", json={"email": nonexistent})
    assert mailer.dev_last_link(nonexistent) is None
    await client.post(f"{API}/auth/resend-verification", json={"email": unverified})
    assert mailer.dev_last_link(unverified) is not None


# --- Privilege state: verified account is still only a consultant ----------
async def test_verified_account_is_still_a_consultant(client, reset_instance_config):
    mailer.dev_clear()
    email = _email()
    await _register(client, email)
    await client.post(f"{API}/auth/verify-email", json={"token": _token_from_outbox(email), "password": PW})
    await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    me = await client.get(f"{API}/auth/me")
    assert me.status_code == 200
    assert me.json()["role"] == "consultant"
    assert me.json()["is_verified"] is True


# --- Rate limiting: per-IP AND per-email (shared enforcement) --------------
async def test_register_rate_limited_per_ip(monkeypatch, reset_rate_limiter, reset_instance_config):
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_MAX", 10_000)  # isolate register limit
    monkeypatch.setattr(settings, "RATE_LIMIT_REGISTER_MAX", 3)

    async with _client(ip="203.0.113.7") as c:
        # Distinct emails → only the per-IP bucket accumulates.
        codes = [(await _register(c, _email())).status_code for _ in range(4)]
    assert codes[:3] == [201, 201, 201]
    assert codes[3] == 429


async def test_resend_rate_limited_per_email_across_ips(
    monkeypatch, reset_rate_limiter, reset_instance_config
):
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_MAX", 10_000)
    monkeypatch.setattr(settings, "RATE_LIMIT_REGISTER_MAX", 3)

    email = _email()
    async with _client(ip="198.51.100.1") as c1:
        await _register(c1, email)  # 1 register hit on the email bucket
        # Two more resends on the same email from IP1 → email bucket now at 3.
        for _ in range(2):
            assert (
                await c1.post(f"{API}/auth/resend-verification", json={"email": email})
            ).status_code == 200
    # A DIFFERENT IP hitting the SAME email is still blocked → the limit is per-email.
    async with _client(ip="198.51.100.99") as c2:
        r = await c2.post(f"{API}/auth/resend-verification", json={"email": email})
    assert r.status_code == 429


async def test_resend_rate_limited_per_ip(monkeypatch, reset_rate_limiter, reset_instance_config):
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_MAX", 10_000)
    monkeypatch.setattr(settings, "RATE_LIMIT_REGISTER_MAX", 3)

    async with _client(ip="192.0.2.55") as c:
        # Distinct emails → only the per-IP bucket accumulates.
        codes = [
            (await c.post(f"{API}/auth/resend-verification", json={"email": _email()})).status_code
            for _ in range(4)
        ]
    assert codes[:3] == [200, 200, 200]
    assert codes[3] == 429


# --- Registration is non-enumerating ---------------------------------------
async def test_register_duplicate_creates_nothing_and_issues_no_token(
    client, db_session, reset_instance_config
):
    """Registering a VERIFIED address again has no side effect but the notice: no
    second account, no second credential, no verification token. Registering an
    UNVERIFIED address again replaces its password and link instead; that path is
    covered in test_auth_hardening."""
    from helpers import set_verified
    from models.credential import Credential
    from models.user import User

    email = _email()
    await _register(client, email)
    uid = uuid.UUID(await user_id_for(email))
    await set_verified(str(uid))
    tokens_before = await db_session.scalar(
        select(func.count()).select_from(EmailVerificationToken).where(
            EmailVerificationToken.user_id == uid
        )
    )

    users_before = await db_session.scalar(select(func.count()).select_from(User))
    creds_before = await db_session.scalar(select(func.count()).select_from(Credential))

    # Someone else tries the same address.
    dup = await _register(client, email)
    assert dup.status_code == 201

    db_session.expire_all()
    assert await db_session.scalar(select(func.count()).select_from(User)) == users_before
    assert await db_session.scalar(select(func.count()).select_from(Credential)) == creds_before
    tokens_after = await db_session.scalar(
        select(func.count()).select_from(EmailVerificationToken).where(
            EmailVerificationToken.user_id == uid
        )
    )
    assert tokens_after == tokens_before


async def test_register_duplicate_does_not_reveal_the_password_is_wrong(
    client, reset_instance_config
):
    """Probing a taken address with a DIFFERENT password answers the same as
    probing it with the right one, and the same as a brand-new address."""
    email = _email()
    await _register(client, email)

    same_pw = await _register(client, email)
    other_pw = await client.post(
        f"{API}/auth/register",
        json={"name": "x", "email": email, "password": "a-completely-different-pw"},
    )
    fresh = await _register(client, _email())

    assert same_pw.status_code == other_pw.status_code == fresh.status_code == 201
    assert same_pw.json() == other_pw.json() == fresh.json()


async def test_register_matches_the_other_non_enumerating_surfaces(client, reset_instance_config):
    """Registration now behaves like login / resend / reset-request: one fixed
    body, regardless of what is true about the address."""
    email = _email()
    await _register(client, email)

    register_dup = await _register(client, email)
    register_new = await _register(client, _email())
    resend_known = await client.post(f"{API}/auth/resend-verification", json={"email": email})
    resend_unknown = await client.post(
        f"{API}/auth/resend-verification", json={"email": _email()}
    )
    reset_known = await client.post(f"{API}/auth/password-reset/request", json={"email": email})
    reset_unknown = await client.post(
        f"{API}/auth/password-reset/request", json={"email": _email()}
    )

    # Within each surface, known and unknown are identical.
    for known, unknown in (
        (register_dup, register_new),
        (resend_known, resend_unknown),
        (reset_known, reset_unknown),
    ):
        assert known.status_code == unknown.status_code
        assert known.json() == unknown.json()
    # And every one of them names no account.
    for r in (register_dup, resend_known, reset_known):
        assert set(r.json()) == {"detail"}


async def test_register_duplicate_is_audited_for_the_operator(
    client, db_session, reset_instance_config
):
    """The caller learns nothing; the root-only audit log learns everything."""
    from models.audit import AuditEventType, AuditLogEntry, AuditOutcome

    email = _email()
    await _register(client, email)
    await _register(client, email)

    entry = (
        (
            await db_session.execute(
                select(AuditLogEntry).where(
                    AuditLogEntry.actor_email == email,
                    AuditLogEntry.event_type == AuditEventType.REGISTRATION_DUPLICATE.value,
                )
            )
        )
        .scalars()
        .one()
    )
    assert entry.outcome == AuditOutcome.REJECTED.value
    assert entry.detail["notified_owner"] is True
