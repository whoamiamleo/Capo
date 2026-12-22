"""Resource and input hardening: bounded rate-limiter memory, a live broadcast
that one slow client cannot stall, and member search that treats its query as
literal text."""

from __future__ import annotations

import asyncio
import time
import uuid

from starlette.websockets import WebSocketState

import ratelimit
from config import settings
from helpers import create_engagement, set_display_name
from websockets.coverage import ConnectionManager, _ConnInfo

API = settings.API_PREFIX


# --- Rate limiter memory is bounded ------------------------------------------
def test_rate_limiter_forgets_idle_keys(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: clock[0])
    limiter = ratelimit.SlidingWindowRateLimiter()
    for i in range(5000):  # e.g. a flood of distinct attacker-chosen emails
        assert limiter.check(f"register-email:{i}@example.com", 5, 60) is None
    assert len(limiter._hits) == 5000

    clock[0] += 61 + limiter.SWEEP_INTERVAL_SECONDS
    limiter.check("someone-new", 5, 60)
    assert len(limiter._hits) == 1


def test_rate_limiter_keeps_keys_still_inside_their_window(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: clock[0])
    limiter = ratelimit.SlidingWindowRateLimiter()
    for _ in range(3):
        limiter.check("long-window", 3, 3600)
    clock[0] += 61 + limiter.SWEEP_INTERVAL_SECONDS
    limiter.check("other", 5, 60)
    # Still blocked: its hits are inside the hour-long window.
    assert limiter.check("long-window", 3, 3600) is not None


# --- One slow client cannot stall a broadcast --------------------------------
class _FakeSocket:
    def __init__(self, delay: float | None = None) -> None:
        self.delay = delay
        self.sent: list[dict] = []
        self.closed = False
        self.application_state = WebSocketState.CONNECTED

    async def send_json(self, data: dict) -> None:
        if self.delay is not None:
            await asyncio.sleep(self.delay)
        self.sent.append(data)

    async def close(self, code: int = 1000) -> None:
        self.closed = True


async def test_slow_client_does_not_stall_broadcast(monkeypatch):
    monkeypatch.setattr(settings, "WS_SEND_TIMEOUT_SECONDS", 0.2)
    mgr = ConnectionManager()
    eid, uid = uuid.uuid4(), uuid.uuid4()
    slow, fast = _FakeSocket(delay=30), _FakeSocket()
    mgr._rooms[eid] = {slow: _ConnInfo(user_id=uid, token_ver=0), fast: _ConnInfo(user_id=uid, token_ver=0)}

    async def versions(_ids):
        return {uid: 0}

    monkeypatch.setattr(mgr, "_current_token_versions", versions)
    started = time.monotonic()
    await mgr.broadcast(eid, "coverage_item.updated", {"id": "x"})
    assert time.monotonic() - started < 2
    assert len(fast.sent) == 1
    # The stalled client is dropped, so it cannot slow the next broadcast either.
    assert slow not in mgr._rooms.get(eid, {})
    assert slow.closed


async def test_broadcast_sends_to_clients_concurrently(monkeypatch):
    monkeypatch.setattr(settings, "WS_SEND_TIMEOUT_SECONDS", 5)
    mgr = ConnectionManager()
    eid, uid = uuid.uuid4(), uuid.uuid4()
    sockets = [_FakeSocket(delay=0.3) for _ in range(5)]
    mgr._rooms[eid] = {s: _ConnInfo(user_id=uid, token_ver=0) for s in sockets}

    async def versions(_ids):
        return {uid: 0}

    monkeypatch.setattr(mgr, "_current_token_versions", versions)
    started = time.monotonic()
    await mgr.broadcast(eid, "e", {})
    assert time.monotonic() - started < 1.0  # serial would take 1.5s
    assert all(len(s.sent) == 1 for s in sockets)


# --- Member search treats the query as literal text --------------------------
async def test_member_search_wildcards_are_literal(make_user):
    owner = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    tag = uuid.uuid4().hex[:6]
    plain = await make_user(role="consultant")
    pct = await make_user(role="consultant")
    await set_display_name(plain.id, f"Plain {tag}")
    await set_display_name(pct.id, f"Odd 100% {tag}")

    async def search(q):
        r = await owner.client.get(f"{API}/engagements/{eng['id']}/member-search", params={"q": q})
        assert r.status_code == 200, r.text
        return {u["id"] for u in r.json()}

    assert await search(tag) >= {plain.id, pct.id}
    assert await search(f"100% {tag}") == {pct.id}
    assert plain.id not in await search("%%%")
    assert plain.id not in await search("___")
