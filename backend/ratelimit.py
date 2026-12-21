"""In-memory rate limiting.

A sliding-window log keyed by ``(client, bucket)``. State lives in this process
only; see SECURITY.md for the multi-replica scaling constraint. All operations
run without ``await`` so they are atomic under the single-threaded event loop.

Two enforcement points:
  * :class:`RateLimitMiddleware` — a general per-client limit on the whole API.
  * :func:`auth_rate_limit` — a stricter FastAPI dependency for auth endpoints.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status
from starlette.types import ASGIApp, Receive, Scope, Send

from config import settings
from security import TokenError, decode_access_token


class SlidingWindowRateLimiter:
    # How often idle keys are swept. Keys include attacker-chosen values (the
    # per-email buckets), so without a sweep memory would grow without bound.
    SWEEP_INTERVAL_SECONDS = 60.0

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._windows: dict[str, float] = {}
        self._last_sweep = time.monotonic()

    def _sweep(self, now: float) -> None:
        """Forget every key whose newest hit has left its own window. Such a key
        is indistinguishable from a key never seen, so dropping it is exact."""
        stale = [
            key
            for key, hits in self._hits.items()
            if not hits or hits[-1] <= now - self._windows.get(key, 0.0)
        ]
        for key in stale:
            self._hits.pop(key, None)
            self._windows.pop(key, None)
        self._last_sweep = now

    def check(self, key: str, max_hits: int, window_seconds: float) -> float | None:
        """Record a hit. Return None if allowed, else seconds until retry."""
        now = time.monotonic()
        if now - self._last_sweep >= self.SWEEP_INTERVAL_SECONDS:
            self._sweep(now)
        self._windows[key] = max(self._windows.get(key, 0.0), window_seconds)
        cutoff = now - window_seconds
        hits = self._hits[key]
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if len(hits) >= max_hits:
            retry_after = window_seconds - (now - hits[0])
            return max(retry_after, 0.0)
        hits.append(now)
        if not hits:  # pragma: no cover - defensive cleanup
            self._hits.pop(key, None)
        return None


limiter = SlidingWindowRateLimiter()


def _client_key(request_or_scope) -> str:
    client = getattr(request_or_scope, "client", None)
    if client:
        return client[0] if isinstance(client, tuple) else getattr(client, "host", "?")
    return "unknown"


async def _audit_rate_limit(request: Request, bucket: str, email: str | None = None) -> None:
    # Local import avoids an import cycle at module load (audit → models → …).
    from models.audit import AuditEventType, AuditOutcome
    from services import audit

    await audit.record(
        event_type=AuditEventType.RATE_LIMIT_TRIGGERED,
        actor_email=email,
        outcome=AuditOutcome.REJECTED,
        source_ip=audit.client_ip(request),
        detail={"bucket": bucket},
    )


async def auth_rate_limit(request: Request) -> None:
    """Stricter limit for brute-force-prone auth endpoints (per client IP)."""
    if not settings.RATE_LIMIT_ENABLED:
        return
    key = f"auth:{_client_key(request)}"
    retry = limiter.check(
        key, settings.RATE_LIMIT_AUTH_MAX, settings.RATE_LIMIT_AUTH_WINDOW_SECONDS
    )
    if retry is not None:
        await _audit_rate_limit(request, "auth")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many authentication attempts; slow down.",
            headers={"Retry-After": str(int(retry) + 1)},
        )


async def _enforce_email_flow_limits(
    request: Request, email: str, *, prefix: str, detail: str
) -> None:
    """Per-IP AND per-email limit for an endpoint that emails a secret.

    Both buckets matter and neither substitutes for the other: per-IP stops one
    host spraying many addresses, per-email stops a distributed flood pointed at
    one inbox. Raises 429 if either is exhausted.
    """
    if not settings.RATE_LIMIT_ENABLED:
        return
    normalized_email = email.strip().lower()
    buckets = (
        (f"{prefix}-ip", f"{prefix}-ip:{_client_key(request)}"),
        (f"{prefix}-email", f"{prefix}-email:{normalized_email}"),
    )
    for bucket, key in buckets:
        retry = limiter.check(
            key,
            settings.RATE_LIMIT_REGISTER_MAX,
            settings.RATE_LIMIT_REGISTER_WINDOW_SECONDS,
        )
        if retry is not None:
            await _audit_rate_limit(request, bucket, normalized_email)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=detail,
                headers={"Retry-After": str(int(retry) + 1)},
            )


async def enforce_registration_limits(request: Request, email: str) -> None:
    """Tight limit for the registration front door (register + resend), enforced
    per-IP AND per-email so neither mass-registration from one host nor targeting
    a single address can slip through."""
    await _enforce_email_flow_limits(
        request,
        email,
        prefix="register",
        detail="Too many registration attempts; slow down.",
    )


async def enforce_password_reset_limits(request: Request, email: str) -> None:
    """Tight limit for the password-reset front door, same shape as registration's.

    Its OWN buckets, not registration's: sharing them would let a burst of resets
    lock a legitimate user out of registering (and vice versa), and would let an
    attacker probe one flow's budget through the other.
    """
    await _enforce_email_flow_limits(
        request,
        email,
        prefix="password-reset",
        detail="Too many password-reset requests; slow down.",
    )


class RateLimitMiddleware:
    """General per-client API limit. Health/doc probes are exempt."""

    _EXEMPT_PREFIXES = ("/healthz", "/readyz", "/docs", "/redoc", "/openapi.json")

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    def _read_bucket_key(self, scope: Scope, host: str) -> str:
        """The read-limit bucket for this request.

        Authenticated reads are keyed PER-USER, so a team sharing one office / VPN /
        NAT egress IP no longer shares a single read budget — each user gets their
        own. Unauthenticated reads (no cookie, or a missing / invalid / expired /
        forged token) fall back to PER-IP, covering pre-auth endpoints and assets.

        SECURITY: this decode is for BUCKET SELECTION ONLY — it never authenticates
        or authorizes. Real auth still runs downstream in ``get_current_user``,
        unchanged; a lenient result here cannot create a bypass. ``decode_access_token``
        validates the signature, so a forged/tampered token fails to decode and
        falls back to per-IP: an attacker can neither impersonate another user nor
        key requests into another user's bucket to poison their budget. The decode
        only ever raises ``TokenError`` (malformed input included), which is caught
        here — the middleware never raises/500 on a bad token.
        """
        token = Request(scope).cookies.get(settings.COOKIE_NAME)
        if token:
            try:
                claims = decode_access_token(token)
                return f"read:user:{claims.sub}"
            except TokenError:
                # Invalid / expired / forged / malformed → clean per-IP fallback.
                pass
        return f"read:{host}"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not settings.RATE_LIMIT_ENABLED:
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if path.startswith(self._EXEMPT_PREFIXES):
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        host = client[0] if client else "unknown"
        # Reads and writes use separate buckets so a burst of safe GET refetches
        # (the live board reconciling after a Pwn) can't exhaust the write budget
        # and 429 the UI. Writes keep the strict general limit, keyed per-IP. Reads
        # are keyed per-USER when authenticated (per-IP fallback otherwise).
        if scope.get("method", "GET") in ("GET", "HEAD", "OPTIONS"):
            bucket = self._read_bucket_key(scope, host)
            max_hits = settings.RATE_LIMIT_READ_MAX
        else:
            bucket, max_hits = f"general:{host}", settings.RATE_LIMIT_GENERAL_MAX
        retry = limiter.check(
            bucket, max_hits, settings.RATE_LIMIT_GENERAL_WINDOW_SECONDS
        )
        if retry is not None:
            await self._send_429(send, int(retry) + 1)
            return
        await self.app(scope, receive, send)

    async def _send_429(self, send: Send, retry_after: int) -> None:
        body = b'{"detail":"Rate limit exceeded"}'
        await send(
            {
                "type": "http.response.start",
                "status": status.HTTP_429_TOO_MANY_REQUESTS,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"retry-after", str(retry_after).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
