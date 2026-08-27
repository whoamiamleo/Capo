"""Authenticated change-password.

The property that matters: a session alone is not enough. Changing a password
requires proving you know the current one, which is what stops a stolen cookie
from becoming a permanent takeover.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select

from config import settings
from models.user import User

API = settings.API_PREFIX
NEW_PW = "an-entirely-different-passphrase"


async def _change(client, current: str, new: str):
    return await client.post(
        f"{API}/auth/change-password",
        json={"current_password": current, "new_password": new},
    )


async def test_requires_authentication(client):
    r = await _change(client, "whatever-123456", NEW_PW)
    assert r.status_code == 401


async def test_changes_the_password(client, make_user):
    user = await make_user()
    r = await _change(user.client, user.password, NEW_PW)
    assert r.status_code == 200, r.text

    assert (
        await client.post(f"{API}/auth/login", json={"email": user.email, "password": user.password})
    ).status_code == 401
    assert (
        await client.post(f"{API}/auth/login", json={"email": user.email, "password": NEW_PW})
    ).status_code == 200


async def test_wrong_current_password_is_rejected(client, make_user):
    """A hijacked session cannot lock the owner out."""
    user = await make_user()
    r = await _change(user.client, "not-the-right-password", NEW_PW)
    assert r.status_code == 400
    assert "current password" in r.json()["detail"].lower()

    # Nothing was written: the original password still works.
    assert (
        await client.post(
            f"{API}/auth/login", json={"email": user.email, "password": user.password}
        )
    ).status_code == 200


async def test_wrong_current_password_does_not_touch_sessions(client, db_session, make_user):
    """A failed attempt must not revoke anything — otherwise it is a denial-of-
    service against the owner from a session that cannot even change the password."""
    user = await make_user()
    before = (await db_session.get(User, uuid.UUID(user.id))).token_version

    await _change(user.client, "not-the-right-password", NEW_PW)

    db_session.expire_all()
    assert (await db_session.get(User, uuid.UUID(user.id))).token_version == before
    assert (await user.client.get(f"{API}/auth/me")).status_code == 200


async def test_bumps_token_version_and_evicts_other_sessions(client, make_user):
    user = await make_user()

    # A second session for the same account — the one being evicted.
    other = await client.post(
        f"{API}/auth/login", json={"email": user.email, "password": user.password}
    )
    assert other.status_code == 200
    assert (await client.get(f"{API}/auth/me")).status_code == 200

    r = await _change(user.client, user.password, NEW_PW)
    assert r.status_code == 200, r.text

    # The other session is dead…
    assert (await client.get(f"{API}/auth/me")).status_code == 401
    # …and the caller's own continues: it was re-issued at the new version, because
    # this is the session that proved it knew the password.
    assert (await user.client.get(f"{API}/auth/me")).status_code == 200


async def test_token_version_moves_exactly_once(db_session, make_user):
    user = await make_user()
    before = (await db_session.get(User, uuid.UUID(user.id))).token_version
    await _change(user.client, user.password, NEW_PW)
    db_session.expire_all()
    assert (await db_session.get(User, uuid.UUID(user.id))).token_version == before + 1


async def test_policy_is_enforced_on_change(client, make_user):
    user = await make_user()
    for bad, why in (("short", "under the 12-char floor"), ("password123456", "denylisted")):
        r = await _change(user.client, user.password, bad)
        assert r.status_code == 422, f"{why!r} was accepted: {r.text}"

    # Rejected attempts changed nothing.
    assert (
        await client.post(
            f"{API}/auth/login", json={"email": user.email, "password": user.password}
        )
    ).status_code == 200


async def test_cannot_smuggle_a_target_user(make_user):
    """There is no field to change someone else's password with."""
    user = await make_user()
    r = await user.client.post(
        f"{API}/auth/change-password",
        json={
            "current_password": user.password,
            "new_password": NEW_PW,
            "user_id": str(uuid.uuid4()),
        },
    )
    assert r.status_code == 422  # extra=forbid


async def test_change_is_audited(db_session, make_user):
    from models.audit import AuditEventType, AuditLogEntry, AuditOutcome

    user = await make_user()
    await _change(user.client, "wrong-password-entirely", NEW_PW)
    await _change(user.client, user.password, NEW_PW)

    events = (
        (
            await db_session.execute(
                select(AuditLogEntry).where(
                    AuditLogEntry.actor_email == user.email,
                    AuditLogEntry.event_type == AuditEventType.PASSWORD_CHANGED.value,
                )
            )
        )
        .scalars()
        .all()
    )
    outcomes = {e.outcome for e in events}
    # Both the failed attempt and the successful change are on the record.
    assert AuditOutcome.FAILURE.value in outcomes
    assert AuditOutcome.SUCCESS.value in outcomes
