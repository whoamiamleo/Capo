"""Password reset (logged-out recovery).

The security properties, not just the happy path: the request endpoint must not
enumerate accounts, the token must be hashed at rest / single-use / expiring, the
token must be the ONLY authority for whose password changes, and consuming it must
evict every existing session.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from config import settings
from helpers import set_verified, user_id_for
from models.password_reset import PasswordResetToken
from models.user import User
from security import hash_token
from services import mailer

API = settings.API_PREFIX
PW = "correct-horse-battery-staple"
NEW_PW = "an-entirely-different-passphrase"


def _email() -> str:
    return f"{uuid.uuid4().hex}@crew.internal"


async def _register_verified(client, email: str, password: str = PW) -> str:
    r = await client.post(
        f"{API}/auth/register", json={"name": "x", "email": email, "password": password}
    )
    assert r.status_code == 201, r.text
    user_id = await user_id_for(email)
    await set_verified(user_id)
    return user_id


async def _request_reset(client, email: str):
    return await client.post(f"{API}/auth/password-reset/request", json={"email": email})


async def _token_for(client, email: str) -> str:
    """Drive the real request endpoint and read the token out of the dev outbox —
    exactly what a user does with the emailed link."""
    mailer.dev_clear()
    r = await _request_reset(client, email)
    assert r.status_code == 200, r.text
    link = mailer.dev_last_reset_link(email)
    assert link, "no reset link was emailed"
    return link.split("token=", 1)[1]


# --- Non-enumeration --------------------------------------------------------
async def test_request_is_non_enumerating(client):
    """A real address and a nonexistent one are indistinguishable to the caller."""
    email = _email()
    await _register_verified(client, email)

    real = await _request_reset(client, email)
    fake = await _request_reset(client, _email())

    assert real.status_code == fake.status_code == 200
    assert real.json() == fake.json()  # byte-identical body


async def test_request_for_unverified_account_is_indistinguishable(client):
    """An unverified account cannot log in, so a reset would hand it a password it
    still could not use — and would let the link double as a verification bypass.
    It is refused, but the caller cannot tell."""
    email = _email()
    await client.post(
        f"{API}/auth/register", json={"name": "x", "email": email, "password": PW}
    )  # deliberately NOT verified

    mailer.dev_clear()
    r = await _request_reset(client, email)
    assert r.status_code == 200
    assert r.json() == (await _request_reset(client, _email())).json()
    assert mailer.dev_last_reset_link(email) is None  # nothing was actually sent


async def test_request_sends_only_for_a_real_verified_account(client):
    email = _email()
    await _register_verified(client, email)

    mailer.dev_clear()
    await _request_reset(client, email)
    assert mailer.dev_last_reset_link(email) is not None

    mailer.dev_clear()
    await _request_reset(client, _email())
    assert not mailer._dev_reset_outbox  # nothing emailed for a nonexistent address


# --- Token handling ---------------------------------------------------------
async def test_token_is_hashed_at_rest(db_session, client):
    """A database read must not yield a usable token."""
    email = _email()
    user_id = await _register_verified(client, email)
    raw = await _token_for(client, email)

    row = (
        await db_session.execute(
            select(PasswordResetToken).where(
                PasswordResetToken.user_id == uuid.UUID(user_id)
            )
        )
    ).scalar_one()
    assert row.token_hash != raw  # the raw token is never persisted
    assert row.token_hash == hash_token(raw)
    assert len(row.token_hash) == 64  # sha-256 hex


async def test_token_is_high_entropy_and_unique_per_request(client):
    email = _email()
    await _register_verified(client, email)
    first = await _token_for(client, email)
    second = await _token_for(client, email)
    assert first != second
    assert len(first) >= 32


async def test_reissue_invalidates_the_previous_link(client, db_session):
    """One active token per user: asking again kills the link already in the inbox."""
    email = _email()
    user_id = await _register_verified(client, email)
    old = await _token_for(client, email)
    await _token_for(client, email)  # replaces it

    r = await client.post(
        f"{API}/auth/password-reset/confirm", json={"token": old, "new_password": NEW_PW}
    )
    assert r.status_code == 400
    mine = (
        await db_session.execute(
            select(PasswordResetToken).where(
                PasswordResetToken.user_id == uuid.UUID(user_id)
            )
        )
    ).scalars().all()
    assert len(mine) == 1  # never two live links for one account


async def test_confirm_is_single_use(client):
    email = _email()
    await _register_verified(client, email)
    token = await _token_for(client, email)

    first = await client.post(
        f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PW}
    )
    assert first.status_code == 200, first.text

    second = await client.post(
        f"{API}/auth/password-reset/confirm",
        json={"token": token, "new_password": "yet-another-good-passphrase"},
    )
    assert second.status_code == 400


async def test_expired_token_rejected_and_reaped(client, db_session):
    email = _email()
    user_id = await _register_verified(client, email)
    token = await _token_for(client, email)

    row = (
        await db_session.execute(
            select(PasswordResetToken).where(
                PasswordResetToken.token_hash == hash_token(token)
            )
        )
    ).scalar_one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    await db_session.commit()

    r = await client.post(
        f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PW}
    )
    assert r.status_code == 400
    # Expired rows are cleaned up so they cannot be probed further.
    db_session.expire_all()
    left = (
        await db_session.execute(
            select(PasswordResetToken).where(
                PasswordResetToken.user_id == uuid.UUID(user_id)
            )
        )
    ).scalars().all()
    assert left == []


async def test_unknown_token_rejected_with_the_same_generic_error(client):
    email = _email()
    await _register_verified(client, email)
    token = await _token_for(client, email)

    unknown = await client.post(
        f"{API}/auth/password-reset/confirm",
        json={"token": "not-a-real-token", "new_password": NEW_PW},
    )
    assert unknown.status_code == 400

    await client.post(
        f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PW}
    )
    used = await client.post(
        f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PW}
    )
    # Unknown / used / expired are one message: the endpoint is not a token oracle.
    assert used.json()["detail"] == unknown.json()["detail"]


async def test_default_expiry_is_one_hour(client, db_session):
    """Stated and enforced: a reset link is worth an hour, not verification's day."""
    assert settings.PASSWORD_RESET_EXPIRE_HOURS == 1
    email = _email()
    user_id = await _register_verified(client, email)
    await _token_for(client, email)
    row = (
        await db_session.execute(
            select(PasswordResetToken).where(
                PasswordResetToken.user_id == uuid.UUID(user_id)
            )
        )
    ).scalar_one()
    window = row.expires_at - datetime.now(timezone.utc)
    assert timedelta(minutes=55) < window <= timedelta(hours=1)


# --- What confirming actually does ------------------------------------------
async def test_confirm_sets_the_new_password_and_retires_the_old(client):
    email = _email()
    await _register_verified(client, email)
    token = await _token_for(client, email)

    r = await client.post(
        f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PW}
    )
    assert r.status_code == 200, r.text

    old = await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    assert old.status_code == 401
    new = await client.post(f"{API}/auth/login", json={"email": email, "password": NEW_PW})
    assert new.status_code == 200, new.text


async def test_confirm_revokes_every_existing_session(client, make_user):
    """The point of a reset: whoever prompted it is evicted."""
    user = await make_user()
    assert (await user.client.get(f"{API}/auth/me")).status_code == 200

    token = await _token_for(client, user.email)
    r = await client.post(
        f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PW}
    )
    assert r.status_code == 200, r.text

    # The session that existed before the reset is dead.
    assert (await user.client.get(f"{API}/auth/me")).status_code == 401


async def test_confirm_bumps_token_version(client, db_session, make_user):
    user = await make_user()
    before = (await db_session.get(User, uuid.UUID(user.id))).token_version

    token = await _token_for(client, user.email)
    await client.post(
        f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PW}
    )

    db_session.expire_all()
    after = (await db_session.get(User, uuid.UUID(user.id))).token_version
    assert after == before + 1


async def test_confirm_cannot_target_another_account(client):
    """The token is the only authority — the body carries no user id or email, so
    there is nothing to point at a victim."""
    victim_email, attacker_email = _email(), _email()
    await _register_verified(client, victim_email)
    await _register_verified(client, attacker_email, password=PW)

    attacker_token = await _token_for(client, attacker_email)
    r = await client.post(
        f"{API}/auth/password-reset/confirm",
        json={"token": attacker_token, "new_password": NEW_PW},
    )
    assert r.status_code == 200

    # The victim's password is untouched by the attacker's own reset.
    assert (
        await client.post(f"{API}/auth/login", json={"email": victim_email, "password": PW})
    ).status_code == 200
    # …and there is no field to smuggle a target through.
    smuggled = await client.post(
        f"{API}/auth/password-reset/confirm",
        json={"token": "x", "new_password": NEW_PW, "email": victim_email},
    )
    assert smuggled.status_code == 422  # extra=forbid


# --- Password policy --------------------------------------------------------
async def test_policy_is_enforced_on_reset(client):
    email = _email()
    await _register_verified(client, email)

    for bad, why in (("short", "under the 12-char floor"), ("password123456", "denylisted")):
        token = await _token_for(client, email)
        r = await client.post(
            f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": bad}
        )
        assert r.status_code == 422, f"{why!r} was accepted: {r.text}"

    # …and the original password still works: a rejected reset changed nothing.
    assert (
        await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    ).status_code == 200


# --- Audit ------------------------------------------------------------------
async def test_request_and_reset_are_audited(client, db_session):
    from models.audit import AuditEventType, AuditLogEntry

    email = _email()
    await _register_verified(client, email)
    token = await _token_for(client, email)
    await client.post(
        f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PW}
    )

    events = (
        (
            await db_session.execute(
                select(AuditLogEntry).where(AuditLogEntry.actor_email == email)
            )
        )
        .scalars()
        .all()
    )
    kinds = {e.event_type for e in events}
    assert AuditEventType.PASSWORD_RESET_REQUESTED.value in kinds
    assert AuditEventType.PASSWORD_RESET.value in kinds


async def test_request_for_unknown_address_is_audited_as_rejected(client, db_session):
    """The operator can see reality in the audit log even though the caller cannot."""
    from models.audit import AuditEventType, AuditLogEntry, AuditOutcome

    ghost = _email()
    await _request_reset(client, ghost)

    entry = (
        (
            await db_session.execute(
                select(AuditLogEntry).where(
                    AuditLogEntry.actor_email == ghost,
                    AuditLogEntry.event_type
                    == AuditEventType.PASSWORD_RESET_REQUESTED.value,
                )
            )
        )
        .scalars()
        .one()
    )
    assert entry.outcome == AuditOutcome.REJECTED.value
    assert entry.detail == {"sent": False}


# --- Rate limiting ----------------------------------------------------------
async def test_request_is_rate_limited_per_ip(client, monkeypatch, reset_rate_limiter):
    """The reset front door is a mail cannon and an enumeration oracle if unbounded."""
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_REGISTER_MAX", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_MAX", 100)  # isolate the reset bucket

    # Different addresses each time: only the per-IP bucket can stop this.
    codes = [(await _request_reset(client, _email())).status_code for _ in range(4)]
    assert codes[:2] == [200, 200]
    assert 429 in codes[2:], f"per-IP reset limit never engaged: {codes}"


async def test_request_is_rate_limited_per_email(client, monkeypatch, reset_rate_limiter):
    """Per-IP alone would let a distributed flood pound one inbox."""
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_REGISTER_MAX", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_MAX", 100)

    target = _email()
    codes = [(await _request_reset(client, target)).status_code for _ in range(4)]
    assert 429 in codes, f"per-email reset limit never engaged: {codes}"


async def test_reset_budget_is_separate_from_registration(client, monkeypatch, reset_rate_limiter):
    """Its own buckets: a burst of resets must not lock a legitimate user out of
    registering, and neither flow can be probed through the other's budget."""
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_REGISTER_MAX", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_MAX", 100)

    # Exhaust the reset bucket from this IP.
    for _ in range(4):
        await _request_reset(client, _email())
    assert (await _request_reset(client, _email())).status_code == 429

    # Registration from the same IP still has its own budget.
    r = await client.post(
        f"{API}/auth/register",
        json={"name": "x", "email": _email(), "password": PW},
    )
    assert r.status_code == 201, r.text


async def test_confirm_is_rate_limited(client, monkeypatch, reset_rate_limiter):
    """Otherwise the confirm endpoint is an offline-speed token guessing oracle."""
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_MAX", 2)

    codes = [
        (
            await client.post(
                f"{API}/auth/password-reset/confirm",
                json={"token": f"guess-{i}", "new_password": NEW_PW},
            )
        ).status_code
        for i in range(4)
    ]
    assert 429 in codes, f"confirm was never rate limited: {codes}"
