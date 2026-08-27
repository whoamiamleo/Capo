"""JWT handling: tampering, wrong key, expiry, claim checks."""

from __future__ import annotations

import datetime as dt

import jwt
import pytest

from config import settings

API = settings.API_PREFIX
_UNSET = object()


def _token(sub: str, *, secret=_UNSET, alg="HS256", typ="access", exp_delta_min=60, ver=0):
    now = dt.datetime.now(dt.timezone.utc)
    payload = {
        "sub": sub,
        "type": typ,
        "iat": now,
        "exp": now + dt.timedelta(minutes=exp_delta_min),
        "ver": ver,
    }
    # `secret=""` is meaningful for alg="none"; only fall back when truly unset.
    key = settings.SECRET_KEY if secret is _UNSET else secret
    return jwt.encode(payload, key, algorithm=alg)


async def _me_with(client, token):
    return await client.get(
        f"{API}/auth/me", headers={"Cookie": f"{settings.COOKIE_NAME}={token}"}
    )


SUB = "00000000-0000-0000-0000-000000000000"


async def test_missing_cookie_rejected(client):
    assert (await client.get(f"{API}/auth/me")).status_code == 401


async def test_tampered_token_rejected(client, make_user):
    u = await make_user()
    good = _token(u.id)
    tampered = good[:-2] + ("aa" if not good.endswith("aa") else "bb")
    assert (await _me_with(client, tampered)).status_code == 401


async def test_wrong_secret_rejected(client, make_user):
    u = await make_user()
    forged = _token(u.id, secret="the-wrong-secret-entirely-but-long-enough-32+")
    assert (await _me_with(client, forged)).status_code == 401


async def test_expired_token_rejected(client, make_user):
    u = await make_user()
    expired = _token(u.id, exp_delta_min=-5)
    assert (await _me_with(client, expired)).status_code == 401


async def test_wrong_type_claim_rejected(client, make_user):
    u = await make_user()
    refresh = _token(u.id, typ="refresh")
    assert (await _me_with(client, refresh)).status_code == 401


async def test_alg_none_rejected(client):
    unsigned = _token(SUB, secret="", alg="none")
    assert (await _me_with(client, unsigned)).status_code == 401


async def test_valid_token_for_unknown_user_rejected(client):
    # Correctly signed, but the subject does not exist.
    assert (await _me_with(client, _token(SUB))).status_code == 401


async def test_garbage_token_rejected(client):
    assert (await _me_with(client, "not.a.jwt")).status_code == 401


@pytest.mark.parametrize("missing", ["exp", "iat", "sub", "ver"])
async def test_missing_required_claim_rejected(client, missing):
    now = dt.datetime.now(dt.timezone.utc)
    payload = {
        "sub": SUB,
        "type": "access",
        "iat": now,
        "exp": now + dt.timedelta(minutes=30),
        "ver": 0,
    }
    del payload[missing]
    token = jwt.encode(payload, settings.SECRET_KEY, algorithm="HS256")
    assert (await _me_with(client, token)).status_code == 401
