"""A write is durable before its response is sent.

FastAPI ends a yield dependency after the response by default, so a session that
commits in its teardown lets the client see 200, send its next request on
another connection, and read the state from before its own write. Every session
must finish committing before the final response body goes out.
"""

from __future__ import annotations

import json

import database
from config import settings
from helpers import create_engagement
from main import app

API = settings.API_PREFIX


async def _call(path: str, method: str, body: dict | None, cookie: str, monkeypatch) -> tuple[int, list[str]]:
    """Run one request straight through the ASGI app, recording the order of
    commits and the final response body."""
    events: list[str] = []
    original = database.AsyncSession.commit

    async def recording_commit(self):
        await original(self)
        events.append("commit")

    monkeypatch.setattr(database.AsyncSession, "commit", recording_commit)
    payload = json.dumps(body).encode() if body is not None else b""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"testserver"),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(payload)).encode()),
            (b"cookie", f"{settings.COOKIE_NAME}={cookie}".encode()),
        ],
        "client": ("127.0.0.1", 1234),
        "server": ("testserver", 80),
    }
    sent = False
    status = 0

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": payload, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
        elif message["type"] == "http.response.body" and not message.get("more_body"):
            events.append("response")

    await app(scope, receive, send)
    monkeypatch.setattr(database.AsyncSession, "commit", original)
    return status, events


async def test_no_commit_happens_after_the_response(make_user, monkeypatch):
    owner = await make_user("lead")
    eng = await create_engagement(owner.client)
    cookie = owner.client.cookies[settings.COOKIE_NAME]

    for method, path, body in (
        ("PATCH", f"{API}/engagements/{eng['id']}", {"client_name": "Renamed"}),
        ("PATCH", f"{API}/users/me", {"name": "New Name"}),
        ("POST", f"{API}/engagements", {"client_name": "Second", "engagement_type": "api"}),
    ):
        status, events = await _call(path, method, body, cookie, monkeypatch)
        assert status < 300, (path, status)
        assert "response" in events
        late = events[events.index("response") + 1 :]
        assert "commit" not in late, (path, events)


def test_every_session_dependency_is_function_scoped():
    """Source guard: every route takes its session through the function-scoped
    dependency, so no new route can regress to committing after the response."""
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parent.parent
    offenders = []
    for path in [root / "dependencies.py", *(root / "routers").glob("*.py")]:
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if re.search(r"Depends\(get_db\s*\)", line):
                offenders.append(f"{path.name}:{n}")
    assert offenders == []
