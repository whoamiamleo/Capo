"""WebSocket coverage channel: authentication, authorization, live broadcast.

Uses Starlette's TestClient (sync) because httpx has no WebSocket client. Each
test sets up its own users/engagement over HTTP through the same client.
"""

from __future__ import annotations

import asyncio
import time
import uuid

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from config import settings
from helpers import set_role
from main import app

API = settings.API_PREFIX
PW = "correct-horse-battery-staple"
GOOD_ORIGIN = settings.BACKEND_CORS_ORIGINS[0]


def _register_login_id(tc: TestClient, role: str = "lead") -> tuple[str, str]:
    """Register + verify + (optionally) promote + log in; return (cookie, user_id).

    Role is never client-settable, so register (consultant) then promote in the DB
    — standing in for an admin's deliberate assignment. The id is read from the DB
    because registration names no account in its body (non-enumeration)."""
    from helpers import set_verified, user_id_for

    email = f"{uuid.uuid4().hex}@crew.internal"
    reg = tc.post(
        f"{API}/auth/register", json={"name": "W", "email": email, "password": PW}
    )
    assert reg.status_code == 201, reg.text
    user_id = asyncio.run(user_id_for(email))
    asyncio.run(set_verified(user_id))
    if role != "consultant":
        asyncio.run(set_role(user_id, role))
    r = tc.post(f"{API}/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200
    return r.cookies["capo_access"], user_id


def _register_login(tc: TestClient, role: str = "lead") -> str:
    # Default to lead: these flows create engagements, which consultants cannot.
    return _register_login_id(tc, role)[0]


def _headers(token: str | None, origin: str | None = GOOD_ORIGIN) -> dict:
    h = {}
    if origin:
        h["Origin"] = origin
    if token:
        h["Cookie"] = f"capo_access={token}"
    return h


def _catalogue_headers(tc: TestClient) -> dict:
    """Headers for root — the shared catalogue (methodologies / test cases) is
    root-gated, so catalogue setup must be done by root."""
    return _headers(_register_login(tc, role="root"), origin=None)


def _engagement_with_item(tc: TestClient, token: str) -> tuple[str, str]:
    h = _headers(token, origin=None)
    ah = _catalogue_headers(tc)  # catalogue writes are root-only
    mid = tc.post(f"{API}/methodologies", json={"name": f"M{uuid.uuid4().hex[:6]}", "version": "1"}, headers=ah).json()["id"]
    tc.post(f"{API}/test-cases", json={"methodology_id": mid, "category": "c", "name": "t"}, headers=ah)
    eid = tc.post(f"{API}/engagements", json={"client_name": "WS", "engagement_type": "api"}, headers=h).json()["id"]
    tc.post(f"{API}/engagements/{eid}/coverage/bootstrap", params={"methodology_id": mid}, headers=h)
    cid = tc.get(f"{API}/coverage-items", params={"engagement_id": eid}, headers=h).json()[0]["id"]
    return eid, cid


def test_ws_rejected_without_cookie():
    with TestClient(app) as tc:
        url = f"/ws/engagements/{uuid.uuid4()}/coverage"
        with pytest.raises(WebSocketDisconnect):
            with tc.websocket_connect(url, headers=_headers(None)):
                pass


def test_ws_rejected_for_non_member():
    with TestClient(app) as tc:
        owner = _register_login(tc)
        outsider = _register_login(tc)
        eid, _ = _engagement_with_item(tc, owner)
        with pytest.raises(WebSocketDisconnect):
            with tc.websocket_connect(
                f"/ws/engagements/{eid}/coverage", headers=_headers(outsider)
            ):
                pass


def test_ws_rejected_for_bad_origin():
    with TestClient(app) as tc:
        token = _register_login(tc)
        eid, _ = _engagement_with_item(tc, token)
        with pytest.raises(WebSocketDisconnect):
            with tc.websocket_connect(
                f"/ws/engagements/{eid}/coverage",
                headers=_headers(token, origin="http://evil.example"),
            ):
                pass


def test_ws_chain_unlocked_event():
    with TestClient(app) as tc:
        token = _register_login(tc)
        h = _headers(token, origin=None)
        ah = _catalogue_headers(tc)  # catalogue writes are root-only
        mid = tc.post(
            f"{API}/methodologies",
            json={"name": f"M{uuid.uuid4().hex[:6]}", "version": "1"},
            headers=ah,
        ).json()["id"]
        # target test case, then a source that chains into it
        target = tc.post(
            f"{API}/test-cases",
            json={"methodology_id": mid, "category": "c", "name": "target"},
            headers=ah,
        ).json()
        source = tc.post(
            f"{API}/test-cases",
            json={
                "methodology_id": mid,
                "category": "c",
                "name": "source",
                "chained_test_case_ids": [target["id"]],
            },
            headers=ah,
        ).json()
        eid = tc.post(
            f"{API}/engagements",
            json={"client_name": "WSchain", "engagement_type": "api"},
            headers=h,
        ).json()["id"]
        tc.post(
            f"{API}/engagements/{eid}/coverage/bootstrap",
            params={"methodology_id": mid},
            headers=h,
        )
        cov = {
            c["test_case_id"]: c["id"]
            for c in tc.get(
                f"{API}/coverage-items", params={"engagement_id": eid}, headers=h
            ).json()
        }
        source_item = cov[source["id"]]

        with tc.websocket_connect(
            f"/ws/engagements/{eid}/coverage", headers=_headers(token)
        ) as ws:
            assert ws.receive_json()["event"] == "connected"
            tc.patch(
                f"{API}/coverage-items/{source_item}",
                json={"status": "completed", "chaining_flag": True},
                headers=h,
            )
            # Pwning the source broadcasts its own update and the chain.unlocked
            # toast — and nothing else: no row is created, so there is no
            # coverage_item.created to announce.
            events = {}
            for _ in range(2):
                msg = ws.receive_json()
                events[msg["event"]] = msg
            assert set(events) == {"coverage_item.updated", "chain.unlocked"}

            unlocked = events["chain.unlocked"]["data"]
            assert unlocked["source"]["test_case_id"] == source["id"]
            assert [s["test_case_id"] for s in unlocked["suggestions"]] == [target["id"]]
            # The suggestion points at the target's EXISTING single card.
            assert unlocked["suggestions"][0]["coverage_item_id"] == cov[target["id"]]

        # The board still holds one card per test case.
        after = tc.get(
            f"{API}/coverage-items", params={"engagement_id": eid}, headers=h
        ).json()
        assert len(after) == 2
        assert len({c["test_case_id"] for c in after}) == 2


def test_ws_revoked_session_stops_receiving_broadcasts():
    """A logout (token_version bump) must stop an already-open socket from receiving
    further broadcasts — immediately, on the broadcast path, not just at the next
    handshake. Mirrors the HTTP model where a revoked session is rejected at once."""
    with TestClient(app) as tc:
        owner_token, _ = _register_login_id(tc, role="lead")
        mate_token, mate_id = _register_login_id(tc, role="consultant")
        eid, cid = _engagement_with_item(tc, owner_token)
        # mate joins so it can drive a broadcast after the owner is revoked.
        add = tc.post(
            f"{API}/engagements/{eid}/members",
            json={"user_id": mate_id, "role": "member"},
            headers=_headers(owner_token, origin=None),
        )
        assert add.status_code in (200, 201), add.text

        with tc.websocket_connect(
            f"/ws/engagements/{eid}/coverage", headers=_headers(owner_token)
        ) as ws:
            assert ws.receive_json()["event"] == "connected"

            # While the session is valid, a broadcast reaches the owner's socket.
            r = tc.patch(
                f"{API}/coverage-items/{cid}",
                json={"status": "in_progress"},
                headers=_headers(mate_token, origin=None),
            )
            assert r.status_code == 200
            assert ws.receive_json()["event"] == "coverage_item.updated"

            # Revoke the owner's session everywhere (logout bumps token_version).
            assert (
                tc.post(
                    f"{API}/auth/logout", headers=_headers(owner_token, origin=None)
                ).status_code
                == 200
            )

            # A further broadcast must NOT reach the revoked socket; it is closed.
            r = tc.patch(
                f"{API}/coverage-items/{cid}",
                json={"status": "completed"},
                headers=_headers(mate_token, origin=None),
            )
            assert r.status_code == 200
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()


def test_ws_removed_member_stops_within_revalidation_interval(monkeypatch):
    """Removing a member mid-session must stop their already-open socket within the
    bounded re-validation window (token_version does not change on membership edits,
    so this is caught by the periodic re-check, not the broadcast path)."""
    monkeypatch.setattr(settings, "WS_REVALIDATE_INTERVAL_SECONDS", 1)
    with TestClient(app) as tc:
        owner_token, _ = _register_login_id(tc, role="lead")
        mate_token, mate_id = _register_login_id(tc, role="consultant")
        eid, _ = _engagement_with_item(tc, owner_token)
        assert (
            tc.post(
                f"{API}/engagements/{eid}/members",
                json={"user_id": mate_id, "role": "member"},
                headers=_headers(owner_token, origin=None),
            ).status_code
            in (200, 201)
        )

        with tc.websocket_connect(
            f"/ws/engagements/{eid}/coverage", headers=_headers(mate_token)
        ) as ws:
            assert ws.receive_json()["event"] == "connected"

            # Owner removes mate from the engagement.
            rm = tc.delete(
                f"{API}/engagements/{eid}/members/{mate_id}",
                headers=_headers(owner_token, origin=None),
            )
            assert rm.status_code in (200, 204), rm.text

            # Within the (test-shortened) interval, the re-validation loop closes it.
            time.sleep(2.5)
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()


def test_ws_member_receives_live_broadcast():
    with TestClient(app) as tc:
        token = _register_login(tc)
        eid, cid = _engagement_with_item(tc, token)
        with tc.websocket_connect(
            f"/ws/engagements/{eid}/coverage", headers=_headers(token)
        ) as ws:
            hello = ws.receive_json()
            assert hello["event"] == "connected"

            # A mutation by a member must be broadcast to subscribers.
            r = tc.patch(
                f"{API}/coverage-items/{cid}",
                json={"status": "in_progress"},
                headers=_headers(token, origin=None),
            )
            assert r.status_code == 200

            msg = ws.receive_json()
            assert msg["event"] == "coverage_item.updated"
            assert msg["data"]["id"] == cid
            assert msg["data"]["status"] == "in_progress"
