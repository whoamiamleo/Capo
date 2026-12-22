"""Live-update socket limits.

- One user holds at most WS_MAX_CONNECTIONS_PER_USER sockets per engagement, so a
  single member cannot fill the room and lock teammates out.
- Handshakes are rate limited per IP.
- A client that stops reading is dropped within the send timeout, even when
  closing it would block, so it never hangs the request that triggered the
  broadcast.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
import uuid

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect, WebSocketState

from config import settings
from main import app
from test_websocket import _engagement_with_item, _headers, _register_login_id
from websockets.coverage import ConnectionManager, _ConnInfo


def _url(eid):
    return f"/ws/engagements/{eid}/coverage"


def test_one_user_cannot_fill_the_room(monkeypatch):
    monkeypatch.setattr(settings, "WS_MAX_CONNECTIONS_PER_USER", 3)
    with TestClient(app) as tc:
        owner, owner_id = _register_login_id(tc)
        eid, _ = _engagement_with_item(tc, owner)
        cons, cons_id = _register_login_id(tc, role="consultant")
        r = tc.post(
            f"/api/v1/engagements/{eid}/members",
            json={"user_id": cons_id},
            headers=_headers(owner, origin=None),
        )
        assert r.status_code == 201, r.text

        with contextlib.ExitStack() as stack:
            for _ in range(3):
                ws = stack.enter_context(tc.websocket_connect(_url(eid), headers=_headers(cons)))
                assert ws.receive_json()["event"] == "connected"
            with pytest.raises(WebSocketDisconnect):
                with tc.websocket_connect(_url(eid), headers=_headers(cons)) as extra:
                    extra.receive_json()
            # A teammate still gets in.
            with tc.websocket_connect(_url(eid), headers=_headers(owner)) as ws:
                assert ws.receive_json()["event"] == "connected"


def test_websocket_handshakes_are_rate_limited(monkeypatch, reset_rate_limiter):
    with TestClient(app) as tc:
        owner, _ = _register_login_id(tc)
        eid, _ = _engagement_with_item(tc, owner)
        monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
        monkeypatch.setattr(settings, "RATE_LIMIT_WS_HANDSHAKE_MAX", 2)
        for _ in range(2):
            with tc.websocket_connect(_url(eid), headers=_headers(owner)) as ws:
                assert ws.receive_json()["event"] == "connected"
        with pytest.raises(WebSocketDisconnect):
            with tc.websocket_connect(_url(eid), headers=_headers(owner)) as ws:
                ws.receive_json()


class _StuckSocket:
    """A client that stopped reading: sends never finish, and neither does close
    (the server's transport is paused, so the close frame cannot be written)."""

    application_state = WebSocketState.CONNECTED

    async def send_json(self, data):
        await asyncio.Event().wait()

    async def close(self, code: int = 1000):
        await asyncio.Event().wait()


async def test_a_stuck_client_cannot_hang_the_broadcast(monkeypatch):
    monkeypatch.setattr(settings, "WS_SEND_TIMEOUT_SECONDS", 0.2)
    mgr = ConnectionManager()
    eid, uid = uuid.uuid4(), uuid.uuid4()
    stuck = _StuckSocket()
    mgr._rooms[eid] = {stuck: _ConnInfo(user_id=uid, token_ver=0)}

    async def versions(_ids):
        return {uid: 0}

    monkeypatch.setattr(mgr, "_current_token_versions", versions)
    started = time.monotonic()
    await asyncio.wait_for(mgr.broadcast(eid, "e", {}), 5)
    assert time.monotonic() - started < 1.5
    assert stuck not in mgr._rooms.get(eid, {})


async def test_a_revoked_client_with_a_stuck_close_is_still_evicted(monkeypatch):
    monkeypatch.setattr(settings, "WS_SEND_TIMEOUT_SECONDS", 0.2)
    mgr = ConnectionManager()
    eid, uid = uuid.uuid4(), uuid.uuid4()
    stuck = _StuckSocket()
    mgr._rooms[eid] = {stuck: _ConnInfo(user_id=uid, token_ver=0)}

    async def versions(_ids):
        return {uid: 1}  # session revoked

    monkeypatch.setattr(mgr, "_current_token_versions", versions)
    await asyncio.wait_for(mgr.broadcast(eid, "e", {}), 5)
    assert stuck not in mgr._rooms.get(eid, {})
