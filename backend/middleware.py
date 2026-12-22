"""Custom ASGI middleware.

``MaxBodySizeMiddleware`` bounds the size of request bodies. Starlette does not
limit body size out of the box, so without this a single large (or chunked,
Content-Length-less) request could exhaust server memory.

``OriginCheckMiddleware`` refuses state-changing requests that a browser marks
as coming from another site.
"""

from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from config import settings

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class OriginCheckMiddleware:
    """Refuse a state-changing request from a browser on another origin.

    The session cookie is SameSite=Lax, which stops other SITES but not a sibling
    subdomain (same site, different origin), and some writes (a body-less POST,
    a multipart import) need no CORS preflight. So every non-GET request is
    checked here:

    * an ``Origin`` header must be one of ``BACKEND_CORS_ORIGINS``;
    * with no ``Origin``, a ``Sec-Fetch-Site`` header (sent by every current
      browser) must say ``same-origin`` or ``none``.

    A request with neither header is not from a browser page (curl, scripts, the
    test client) and carries no ambient-credential risk, so it passes.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method", "GET") in _SAFE_METHODS:
            await self.app(scope, receive, send)
            return
        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        origin = headers.get(b"origin")
        fetch_site = headers.get(b"sec-fetch-site")
        if origin is not None:
            allowed = origin.decode("latin-1") in settings.BACKEND_CORS_ORIGINS
        elif fetch_site is not None:
            allowed = fetch_site in (b"same-origin", b"none")
        else:
            allowed = True
        if allowed:
            await self.app(scope, receive, send)
            return
        body = b'{"detail":"Cross-origin request refused"}'
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


class MaxBodySizeMiddleware:
    """Reject HTTP requests whose body exceeds ``max_body_bytes`` with a 413.

    Strategy:
      1. Fast path — reject immediately on a ``Content-Length`` header that is
         already over the limit (the common, non-streaming case).
      2. Streaming path — buffer incoming chunks only up to the limit. If the
         body crosses the threshold we stop reading and return a clean 413
         (never buffering the whole payload); otherwise the buffered chunks are
         replayed to the downstream app unchanged.

    Buffering-then-replaying (rather than raising mid-receive) keeps the 413
    deterministic for both Content-Length and chunked requests and avoids any
    interaction with the server's exception handling.
    """

    def __init__(self, app: ASGIApp, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Fast path: a declared Content-Length over the limit is rejected outright.
        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    await self._send_error(send, 400, "Invalid Content-Length")
                    return
                if declared > self.max_body_bytes:
                    await self._send_error(send, 413, "Request body too large")
                    return
                break

        # Streaming path: buffer up to the limit, then either reject or replay.
        buffered: list[Message] = []
        total = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                buffered.append(message)  # e.g. http.disconnect
                break
            total += len(message.get("body", b""))
            if total > self.max_body_bytes:
                await self._send_error(send, 413, "Request body too large")
                return
            buffered.append(message)
            if not message.get("more_body", False):
                break

        replay = iter(buffered)

        async def replay_receive() -> Message:
            try:
                return next(replay)
            except StopIteration:
                return await receive()

        await self.app(scope, replay_receive, send)

    async def _send_error(self, send: Send, status: int, detail: str) -> None:
        body = b'{"detail":"%s"}' % detail.encode()
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
