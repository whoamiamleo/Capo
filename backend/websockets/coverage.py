"""Real-time coverage updates over WebSockets.

Clients connect per-engagement and receive broadcast events whenever coverage
state changes, enabling the crew to divide-and-conquer without stepping on each
other. The :class:`ConnectionManager` is transport-only; routers call
``manager.broadcast`` after mutating state.

Authorization is enforced both at the handshake AND for the life of the socket:
the handshake checks origin + JWT + engagement membership, and an open socket is
then re-validated so a mid-session revocation takes effect on it too — matching
the HTTP model where access changes apply immediately everywhere. Two layers:

* **Per broadcast (immediate):** every recipient's current ``token_version`` is
  checked against the value captured at connect. A logout / password reset /
  password change bumps ``token_version``, so a revoked session receives nothing
  further and its socket is closed. This is ONE batched query per broadcast — not
  a per-subscriber query, and not a membership join.
* **On a bounded interval (``WS_REVALIDATE_INTERVAL_SECONDS``):** a per-connection
  task re-runs the full ``authenticate_token`` + ``can_access`` check, so a
  membership or role change (which the token_version check does not see), an
  out-of-process token bump (CLI ``set-password``), and an idle revoked socket are
  all caught within the interval and the socket closed.
"""

from __future__ import annotations

import asyncio
import uuid
from collections import defaultdict
from dataclasses import dataclass

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from starlette.websockets import WebSocketState

from config import settings
from database import AsyncSessionLocal
from dependencies import authenticate_token
from models.user import User
from ratelimit import ip_key, limiter
from services import authz

router = APIRouter()

# WebSocket close codes used here.
_WS_POLICY_VIOLATION = 1008  # unauthenticated / not authorized / revoked
_WS_TRY_AGAIN_LATER = 1013  # room full, or too slow to keep up


def _origin_allowed(origin: str | None) -> bool:
    """Allow origin-less clients (native tooling) and configured origins only."""
    if not settings.WS_ENFORCE_ORIGIN or origin is None:
        return True
    return origin in settings.BACKEND_CORS_ORIGINS


@dataclass
class _ConnInfo:
    """Per-connection identity captured at handshake. ``token_ver`` is the user's
    ``token_version`` at connect; a later mismatch against the DB means the session
    was revoked (logout / password reset / change)."""

    user_id: uuid.UUID
    token_ver: int


class ConnectionManager:
    """Tracks active WebSocket connections grouped by engagement id."""

    def __init__(self) -> None:
        self._rooms: dict[uuid.UUID, dict[WebSocket, _ConnInfo]] = defaultdict(dict)
        # Slots claimed by handshakes that have passed every check but are still
        # awaiting accept(). Counted with the room, so concurrent handshakes cannot
        # all see a free slot and overshoot the caps.
        self._reserved: dict[uuid.UUID, dict[uuid.UUID, int]] = defaultdict(
            lambda: defaultdict(int)
        )

    def reserve(self, engagement_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        """Claim a slot for ``user_id``, or return False if the room or the user's
        own allowance is full. Synchronous, so check and claim are one step."""
        room = self._rooms.get(engagement_id, {})
        reserved = self._reserved[engagement_id]
        total = len(room) + sum(reserved.values())
        mine = sum(1 for info in room.values() if info.user_id == user_id) + reserved[user_id]
        if (
            total >= settings.WS_MAX_CONNECTIONS_PER_ENGAGEMENT
            or mine >= settings.WS_MAX_CONNECTIONS_PER_USER
        ):
            return False
        reserved[user_id] += 1
        return True

    def release(self, engagement_id: uuid.UUID, user_id: uuid.UUID) -> None:
        reserved = self._reserved.get(engagement_id)
        if not reserved or not reserved.get(user_id):
            return
        reserved[user_id] -= 1
        if not reserved[user_id]:
            del reserved[user_id]
        if not reserved:
            self._reserved.pop(engagement_id, None)

    async def connect(
        self,
        engagement_id: uuid.UUID,
        websocket: WebSocket,
        *,
        user_id: uuid.UUID,
        token_ver: int,
    ) -> None:
        """Accept a handshake that already holds a slot from ``reserve``."""
        try:
            await websocket.accept()
            self._rooms[engagement_id][websocket] = _ConnInfo(user_id, token_ver)
        finally:
            self.release(engagement_id, user_id)

    def disconnect(self, engagement_id: uuid.UUID, websocket: WebSocket) -> None:
        room = self._rooms.get(engagement_id)
        if not room:
            return
        room.pop(websocket, None)
        if not room:
            self._rooms.pop(engagement_id, None)

    def connection_count(self, engagement_id: uuid.UUID) -> int:
        return len(self._rooms.get(engagement_id, {}))

    def is_full(self, engagement_id: uuid.UUID) -> bool:
        return (
            self.connection_count(engagement_id)
            >= settings.WS_MAX_CONNECTIONS_PER_ENGAGEMENT
        )

    async def _current_token_versions(
        self, user_ids: set[uuid.UUID]
    ) -> dict[uuid.UUID, int]:
        """The current ``token_version`` for each id, in ONE indexed query. A missing
        id (deleted account) is simply absent from the returned map."""
        async with AsyncSessionLocal() as db:
            rows = await db.execute(
                select(User.id, User.token_version).where(User.id.in_(user_ids))
            )
            return {user_id: ver for user_id, ver in rows.all()}

    async def broadcast(
        self,
        engagement_id: uuid.UUID,
        event: str,
        payload: dict,
        *,
        exclude: WebSocket | None = None,
    ) -> None:
        """Send an event to every client watching an engagement whose session is
        still valid.

        Iterates a snapshot of the room so concurrent (dis)connections during an
        ``await`` cannot mutate the mapping mid-iteration. Before delivering, ONE
        batched query resolves every recipient's current ``token_version``: a
        recipient whose session was revoked (bumped ``token_version``) or whose
        account was deleted receives nothing and is closed. Dead connections are
        pruned silently so one broken socket never blocks the rest of the room.
        """
        room = self._rooms.get(engagement_id)
        if not room:
            return
        entries = [(ws, info) for ws, info in list(room.items()) if ws is not exclude]
        if not entries:
            return

        current = await self._current_token_versions(
            {info.user_id for _, info in entries}
        )

        dead: list[WebSocket] = []
        revoked: list[WebSocket] = []
        deliver: list[WebSocket] = []
        for connection, info in entries:
            live_version = current.get(info.user_id)
            if live_version is None or live_version != info.token_ver:
                # Session revoked or account gone: do NOT deliver, and evict.
                revoked.append(connection)
            elif connection.application_state != WebSocketState.CONNECTED:
                dead.append(connection)
            else:
                deliver.append(connection)

        message = {"event": event, "engagement_id": str(engagement_id), "data": payload}
        timeout = settings.WS_SEND_TIMEOUT_SECONDS

        async def _send(connection: WebSocket) -> bool:
            try:
                await asyncio.wait_for(connection.send_json(message), timeout)
                return True
            except Exception:  # timed out, or the socket is gone
                return False

        # Concurrent, each bounded: one stalled client costs at most `timeout`
        # and never delays delivery to the others.
        results = await asyncio.gather(*(_send(c) for c in deliver))
        stalled = [c for c, ok in zip(deliver, results, strict=True) if not ok]

        # Out of the room first, then closed, concurrently and each bounded. A
        # client that stopped reading leaves the server unable to write even the
        # close frame, so an unbounded close would hang this broadcast, and the
        # request that triggered it, for as long as the client stays silent.
        for connection in (*revoked, *stalled, *dead):
            self.disconnect(engagement_id, connection)
        await asyncio.gather(
            *(_safe_close(c, _WS_POLICY_VIOLATION) for c in revoked),
            *(_safe_close(c, _WS_TRY_AGAIN_LATER) for c in stalled),
        )


# Application-wide singleton used by routers to push updates.
manager = ConnectionManager()


async def _safe_close(websocket: WebSocket, code: int) -> None:
    """Close a socket within the send timeout, swallowing errors if it is already
    closing or closed, or if the close frame cannot be written in time."""
    try:
        await asyncio.wait_for(websocket.close(code=code), settings.WS_SEND_TIMEOUT_SECONDS)
    except Exception:
        pass


async def _revalidate_periodically(
    websocket: WebSocket, engagement_id: uuid.UUID, token: str | None
) -> None:
    """Re-check an open socket's authorization on a bounded cadence and close it if
    access is no longer valid.

    This catches what the per-broadcast ``token_version`` check does not: a
    membership or role change (``can_access`` is a join the broadcast path avoids),
    an out-of-process ``token_version`` bump (CLI), and an idle revoked socket that
    no broadcast would reach. The residual window is at most
    ``WS_REVALIDATE_INTERVAL_SECONDS``. Cost is O(open connections / interval) —
    independent of broadcast volume.
    """
    interval = settings.WS_REVALIDATE_INTERVAL_SECONDS
    if interval <= 0:  # re-validation disabled (not recommended)
        return
    try:
        while True:
            await asyncio.sleep(interval)
            async with AsyncSessionLocal() as db:
                user = await authenticate_token(db, token)
                if user is None or not await authz.can_access(
                    db, user, engagement_id
                ):
                    await _safe_close(websocket, _WS_POLICY_VIOLATION)
                    return
    except asyncio.CancelledError:
        raise
    except Exception:
        # The socket is being torn down elsewhere; nothing to do.
        return


@router.websocket("/ws/engagements/{engagement_id}/coverage")
async def coverage_ws(websocket: WebSocket, engagement_id: uuid.UUID) -> None:
    """Subscribe to live coverage events for a single engagement.

    Enforces, before accepting the handshake: a permitted Origin, a valid JWT
    from the session cookie (authentication), and membership of this specific
    engagement (authorization). For the life of the socket, authorization is then
    re-validated (see the module docstring) so a mid-session revocation applies.
    """
    # Handshakes bypass the HTTP rate limiter, so they get their own bucket.
    if settings.RATE_LIMIT_ENABLED:
        host = websocket.client.host if websocket.client else "unknown"
        if limiter.check(f"ws:{ip_key(host)}", settings.RATE_LIMIT_WS_HANDSHAKE_MAX, 60) is not None:
            await websocket.close(code=_WS_TRY_AGAIN_LATER)
            return

    # Reject cross-site hijacking attempts before accepting the handshake.
    if not _origin_allowed(websocket.headers.get("origin")):
        await websocket.close(code=_WS_POLICY_VIOLATION)
        return

    # Authenticate + authorize using the same primitives as the HTTP layer.
    token = websocket.cookies.get(settings.COOKIE_NAME)
    async with AsyncSessionLocal() as db:
        user = await authenticate_token(db, token)
        if user is None:
            await websocket.close(code=_WS_POLICY_VIOLATION)  # unauthenticated
            return
        if not await authz.can_access(db, user, engagement_id):
            await websocket.close(code=_WS_POLICY_VIOLATION)  # no access
            return
        # Capture identity for the life of the socket (used to detect revocation).
        conn_user_id = user.id
        conn_token_ver = user.token_version

    if not manager.reserve(engagement_id, conn_user_id):
        await websocket.close(code=_WS_TRY_AGAIN_LATER)  # room or user cap reached
        return

    await manager.connect(
        engagement_id, websocket, user_id=conn_user_id, token_ver=conn_token_ver
    )
    # Background task: re-validate access on a bounded cadence and close on loss.
    revalidator = asyncio.create_task(
        _revalidate_periodically(websocket, engagement_id, token)
    )
    try:
        await websocket.send_json(
            {
                "event": "connected",
                "engagement_id": str(engagement_id),
                "data": {"subscribers": manager.connection_count(engagement_id)},
            }
        )
        while True:
            # We don't require inbound messages, but reading keeps the socket
            # alive and lets clients send lightweight pings. If the revalidator (or
            # a broadcast) closes the socket, this raises and we clean up.
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        revalidator.cancel()
        manager.disconnect(engagement_id, websocket)
