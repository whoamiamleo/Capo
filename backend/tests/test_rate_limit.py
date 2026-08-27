"""Rate limiting: stricter auth limit and general per-client limit.

Rate limiting is disabled by default in the test environment; these tests enable
it explicitly and reset the in-memory state via the ``reset_rate_limiter``
fixture so they are deterministic.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import jwt
from httpx import ASGITransport, AsyncClient

from config import settings
from main import app

API = settings.API_PREFIX
PW = "correct-horse-battery-staple"


def _client_at(ip: str, token: str | None = None) -> AsyncClient:
    """An AsyncClient whose ASGI scope reports source IP ``ip`` (so per-IP vs
    per-user bucketing can be exercised), optionally carrying a session cookie."""
    return AsyncClient(
        transport=ASGITransport(app=app, client=(ip, 12345)),
        base_url="http://testserver",
        cookies={settings.COOKIE_NAME: token} if token else None,
    )


def _forge_token(subject, *, secret: str = "an-entirely-wrong-signing-key-of-sufficient-length") -> str:
    """A structurally-valid access token for ``subject`` signed with the WRONG key
    — decode_access_token must reject it (signature check), forcing per-IP fallback."""
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(subject),
            "iat": now,
            "exp": now + timedelta(hours=1),
            "type": "access",
            "ver": 0,
        },
        secret,
        algorithm="HS256",
    )


def _read_limit_env(monkeypatch, read_max: int = 3) -> None:
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_READ_MAX", read_max)
    monkeypatch.setattr(settings, "RATE_LIMIT_GENERAL_MAX", 10_000)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_MAX", 10_000)


async def test_auth_endpoint_brute_force_limited(client, monkeypatch, reset_rate_limiter):
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_MAX", 3)
    monkeypatch.setattr(settings, "RATE_LIMIT_GENERAL_MAX", 10_000)

    codes = []
    for _ in range(5):
        r = await client.post(
            f"{API}/auth/login",
            json={"email": f"{uuid.uuid4().hex}@example.com", "password": "x" * 12},
        )
        codes.append(r.status_code)

    assert codes[:3] == [401, 401, 401]
    assert codes[3] == 429
    assert codes[4] == 429


def test_read_limit_default_is_raised_to_2000():
    # Reads are cheap authenticated GETs; the ceiling was raised to cover NAT'd
    # teams. Writes/auth stay strict.
    assert settings.RATE_LIMIT_READ_MAX == 2000
    assert settings.RATE_LIMIT_GENERAL_MAX == 120
    assert settings.RATE_LIMIT_AUTH_MAX == 10


async def test_read_api_limit(client, monkeypatch, reset_rate_limiter):
    """Safe reads (GET) are limited by the generous read bucket."""
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_READ_MAX", 3)
    monkeypatch.setattr(settings, "RATE_LIMIT_GENERAL_MAX", 10_000)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_MAX", 10_000)

    codes = []
    for _ in range(5):
        r = await client.get(f"{API}/auth/me")  # 401 (no cookie), but still counted
        codes.append(r.status_code)

    assert codes[:3] == [401, 401, 401]
    assert codes[3] == 429
    last = await client.get(f"{API}/auth/me")
    assert last.status_code == 429
    assert "retry-after" in {k.lower() for k in last.headers}


async def test_write_api_limit(client, monkeypatch, reset_rate_limiter):
    """State-changing requests (non-GET) are limited by the strict general bucket."""
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_GENERAL_MAX", 3)
    monkeypatch.setattr(settings, "RATE_LIMIT_READ_MAX", 10_000)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_MAX", 10_000)

    codes = []
    for _ in range(5):
        # Unauthenticated write (401) but still counted against the write bucket.
        r = await client.post(f"{API}/coverage-items", json={})
        codes.append(r.status_code)

    assert codes[3] == 429 and codes[4] == 429
    assert 429 not in codes[:3]


async def test_reads_do_not_consume_the_write_budget(client, monkeypatch, reset_rate_limiter):
    """A burst of reads must not exhaust the strict write budget (the board-freeze bug)."""
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_GENERAL_MAX", 1)  # writes: tiny
    monkeypatch.setattr(settings, "RATE_LIMIT_READ_MAX", 100)  # reads: generous
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_MAX", 10_000)

    # Many reads sail through despite the tiny write budget.
    for _ in range(20):
        assert (await client.get(f"{API}/auth/me")).status_code == 401
    # The write budget is still independently enforced (first write allowed, second 429).
    assert (await client.post(f"{API}/coverage-items", json={})).status_code != 429
    assert (await client.post(f"{API}/coverage-items", json={})).status_code == 429


async def test_health_probe_exempt_from_general_limit(client, monkeypatch, reset_rate_limiter):
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_GENERAL_MAX", 1)
    for _ in range(5):
        assert (await client.get("/healthz")).status_code == 200


# --- Per-user read keying (authenticated) with per-IP fallback -------------
async def test_two_users_same_ip_get_separate_read_budgets(
    make_user, monkeypatch, reset_rate_limiter
):
    """THE CORE FIX: a team behind ONE office/VPN/NAT egress IP no longer shares a
    read budget — each authenticated user gets their own per-user bucket."""
    u1 = await make_user()
    u2 = await make_user()
    t1 = u1.client.cookies.get(settings.COOKIE_NAME)
    t2 = u2.client.cookies.get(settings.COOKIE_NAME)
    _read_limit_env(monkeypatch, read_max=3)
    reset_rate_limiter._hits.clear()  # discard make_user's (limiting-disabled) traffic

    same_ip = "203.0.113.9"
    async with _client_at(same_ip, t1) as c1, _client_at(same_ip, t2) as c2:
        # User 1 exhausts THEIR bucket (3 allowed, 4th limited).
        codes1 = [(await c1.get(f"{API}/auth/me")).status_code for _ in range(4)]
        assert codes1 == [200, 200, 200, 429]
        # User 2 — SAME IP — still has a full budget (separate per-user bucket).
        assert (await c2.get(f"{API}/auth/me")).status_code == 200


async def test_same_user_shares_read_bucket_across_ips(
    make_user, monkeypatch, reset_rate_limiter
):
    """An authenticated user's reads share ONE bucket regardless of source IP —
    the bucket is keyed on the user, not the address."""
    u = await make_user()
    t = u.client.cookies.get(settings.COOKIE_NAME)
    _read_limit_env(monkeypatch, read_max=3)
    reset_rate_limiter._hits.clear()

    async with _client_at("198.51.100.1", t) as ip1, _client_at("198.51.100.2", t) as ip2:
        # Three reads from IP #1 fill the user's bucket...
        assert [(await ip1.get(f"{API}/auth/me")).status_code for _ in range(3)] == [200, 200, 200]
        # ...so the SAME user from a DIFFERENT IP is already limited (shared bucket).
        assert (await ip2.get(f"{API}/auth/me")).status_code == 429


async def test_unauthenticated_reads_fall_back_to_per_ip(monkeypatch, reset_rate_limiter):
    """No cookie → per-IP keying: different IPs get independent read budgets."""
    _read_limit_env(monkeypatch, read_max=3)
    reset_rate_limiter._hits.clear()

    async with _client_at("192.0.2.1") as a, _client_at("192.0.2.2") as b:
        codes = [(await a.get(f"{API}/auth/me")).status_code for _ in range(4)]
        assert codes == [401, 401, 401, 429]  # IP a exhausted
        assert (await b.get(f"{API}/auth/me")).status_code == 401  # IP b unaffected


async def test_forged_token_falls_back_to_per_ip_no_bypass_no_poison(
    make_user, monkeypatch, reset_rate_limiter
):
    """A forged token (victim's sub, WRONG signature) must NOT (a) authenticate or
    (b) key into the victim's read bucket. It fails signature validation → per-IP
    fallback on the attacker's own IP; the victim keeps a full, un-poisoned budget."""
    victim = await make_user()
    vt = victim.client.cookies.get(settings.COOKIE_NAME)
    forged = _forge_token(victim.id)
    _read_limit_env(monkeypatch, read_max=3)
    reset_rate_limiter._hits.clear()

    async with _client_at("9.9.9.9", forged) as attacker, _client_at("9.9.9.10", vt) as victim_c:
        # (a) No auth bypass: the forged token never authenticates (401, never 200),
        #     and is counted on the ATTACKER's per-IP bucket (4th → 429).
        atk = [(await attacker.get(f"{API}/auth/me")).status_code for _ in range(4)]
        assert atk == [401, 401, 401, 429]
        # (b) No poisoning: the victim's per-user bucket is untouched — they still
        #     get a full READ_MAX budget (3 allowed, then their own 4th is limited).
        vcodes = [(await victim_c.get(f"{API}/auth/me")).status_code for _ in range(4)]
        assert vcodes == [200, 200, 200, 429]


async def test_malformed_token_does_not_500_and_falls_back(monkeypatch, reset_rate_limiter):
    """Garbage in the cookie must not raise/500 in the middleware — clean per-IP
    fallback (a plain 401 from the real auth dependency, counted per-IP)."""
    _read_limit_env(monkeypatch, read_max=3)
    reset_rate_limiter._hits.clear()

    async with _client_at("172.16.0.1", "this.is.not-a-jwt") as c:
        codes = [(await c.get(f"{API}/auth/me")).status_code for _ in range(4)]
        assert 500 not in codes
        assert codes == [401, 401, 401, 429]


async def test_write_bucket_stays_per_ip_unchanged(
    make_user, monkeypatch, reset_rate_limiter
):
    """Regression: only READ keying changed. Writes remain keyed per-IP, so two
    different users behind one IP still SHARE the write budget."""
    u1 = await make_user()
    u2 = await make_user()
    t1 = u1.client.cookies.get(settings.COOKIE_NAME)
    t2 = u2.client.cookies.get(settings.COOKIE_NAME)
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_GENERAL_MAX", 3)
    monkeypatch.setattr(settings, "RATE_LIMIT_READ_MAX", 10_000)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_MAX", 10_000)
    reset_rate_limiter._hits.clear()

    same_ip = "203.0.113.50"
    async with _client_at(same_ip, t1) as c1, _client_at(same_ip, t2) as c2:
        # Writes count against the shared per-IP general bucket regardless of user.
        r1 = await c1.post(f"{API}/coverage-items", json={})
        r2 = await c1.post(f"{API}/coverage-items", json={})
        r3 = await c2.post(f"{API}/coverage-items", json={})  # 3rd on shared bucket
        r4 = await c2.post(f"{API}/coverage-items", json={})  # 4th → limited
        assert 429 not in (r1.status_code, r2.status_code, r3.status_code)
        assert r4.status_code == 429
