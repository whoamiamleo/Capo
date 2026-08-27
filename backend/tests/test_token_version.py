"""Token-version revocation: logout invalidates outstanding tokens server-side.

The mechanism's ONLY job is closing the logout residual. These tests prove the
core fix (a pre-logout token is rejected after logout) and guard the invariants:
no role/identity data in the token, and delete/demote still enforced by the
per-request DB re-check (unchanged by this feature).
"""

from __future__ import annotations

import datetime as dt
import uuid

import jwt

from config import settings
from database import AsyncSessionLocal
from helpers import set_role
from models.enums import UserRole
from models.user import User
from security import create_access_token

API = settings.API_PREFIX
COOKIE = settings.COOKIE_NAME


def _decode(token: str) -> dict:
    return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])


def _captured_token(u) -> str:
    """The raw JWT sitting in the authenticated client's cookie jar."""
    tok = u.client.cookies.get(COOKIE)
    assert tok, "expected a session cookie after login"
    return tok


async def _me_with_token(client, token: str):
    return await client.get(f"{API}/auth/me", headers={"Cookie": f"{COOKIE}={token}"})


# --- Minting ---------------------------------------------------------------
async def test_login_mints_ver_claim(make_user):
    u = await make_user()
    claims = _decode(_captured_token(u))
    assert claims["ver"] == 0  # fresh user starts at token_version 0


async def test_token_carries_no_role_or_identity(make_user):
    """The ver claim is the ONLY addition — no role/email/name leaks into the token."""
    u = await make_user(role="admin")
    claims = _decode(_captured_token(u))
    assert set(claims) == {"sub", "iat", "exp", "type", "ver"}
    assert "role" not in claims
    # sub is the id; nothing else identifying.
    assert claims["sub"] == u.id


async def test_valid_token_authenticates(make_user):
    u = await make_user()
    assert (await u.client.get(f"{API}/auth/me")).status_code == 200


# --- The core fix ----------------------------------------------------------
async def test_pre_logout_token_rejected_after_logout(make_user, client):
    u = await make_user()
    pre = _captured_token(u)

    # The captured token is valid right now.
    assert (await _me_with_token(client, pre)).status_code == 200

    # Log out — increments token_version server-side.
    assert (await u.client.post(f"{API}/auth/logout")).status_code == 200

    # The SAME pre-logout token, replayed on a clean client, is now rejected.
    assert (await _me_with_token(client, pre)).status_code == 401


async def test_relogin_after_logout_issues_working_token(make_user, client):
    """Logout is not a permanent lockout: a fresh login mints a token at the new
    version that works, while the old one stays dead."""
    u = await make_user()
    old = _captured_token(u)
    await u.client.post(f"{API}/auth/logout")

    r = await client.post(
        f"{API}/auth/login", json={"email": u.email, "password": u.password}
    )
    assert r.status_code == 200
    new = client.cookies.get(COOKIE)
    assert _decode(new)["ver"] == 1  # bumped once by the logout
    assert (await _me_with_token(client, new)).status_code == 200
    assert (await _me_with_token(client, old)).status_code == 401


# --- Version-claim validation ---------------------------------------------
async def test_mismatched_ver_rejected(make_user, client):
    u = await make_user()
    forged = create_access_token(u.id, 999)  # correctly signed, wrong version
    assert (await _me_with_token(client, forged)).status_code == 401


async def test_bool_ver_rejected(make_user, client):
    """A JSON bool must not masquerade as an integer version (1/0)."""
    u = await make_user()
    now = dt.datetime.now(dt.timezone.utc)
    payload = {
        "sub": u.id,
        "type": "access",
        "iat": now,
        "exp": now + dt.timedelta(minutes=30),
        "ver": True,
    }
    token = jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    assert (await _me_with_token(client, token)).status_code == 401


# --- Regression guards: unchanged behaviours -------------------------------
async def test_deleted_user_still_401(make_user, client):
    """Deletion is still enforced by the per-request DB load, independent of ver."""
    u = await make_user()
    tok = _captured_token(u)
    async with AsyncSessionLocal() as s:
        target = await s.get(User, uuid.UUID(u.id))
        await s.delete(target)
        await s.commit()
    assert (await _me_with_token(client, tok)).status_code == 401


async def test_demoted_user_still_403(make_user):
    """Demotion takes effect on the next request (DB-sourced role), no logout needed."""
    u = await make_user(role="admin")
    assert (await u.client.get(f"{API}/users")).status_code == 200  # admin-gated
    await set_role(u.id, UserRole.CONSULTANT.value)
    assert (await u.client.get(f"{API}/users")).status_code == 403  # new role enforced


async def test_role_is_db_sourced_not_from_token(make_user):
    """Promotion is visible on the next request WITHOUT re-login — proof the role
    comes from the DB per request, not from the (unchanged) token."""
    u = await make_user(role="consultant")
    assert (await u.client.get(f"{API}/users")).status_code == 403
    await set_role(u.id, UserRole.ADMIN.value)
    me = await u.client.get(f"{API}/auth/me")
    assert me.status_code == 200 and me.json()["role"] == "admin"
    assert (await u.client.get(f"{API}/users")).status_code == 200