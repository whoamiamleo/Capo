"""WS coverage events are broadcast only *after* the change is committed.

Regression guard for the broadcast-before-commit race: an event emitted before
commit would let a client's event-driven refetch read pre-commit state (e.g.
re-add a row it just deleted). Each test patches the broadcaster to inspect, from
a *fresh* session, whether the DB already reflects the change at broadcast time.
"""

from __future__ import annotations

import uuid

from config import settings
from helpers import (
    bootstrap,
    create_engagement,
    create_methodology,
    create_test_case,
    list_coverage,
)

API = settings.API_PREFIX


async def _row_exists(item_id: str) -> bool:
    from database import AsyncSessionLocal
    from models.coverage_item import CoverageItem

    async with AsyncSessionLocal() as session:
        return await session.get(CoverageItem, uuid.UUID(item_id)) is not None


def _patch_broadcast(monkeypatch, event_name: str, observed: dict):
    from websockets.coverage import manager

    original = manager.broadcast

    async def spy(engagement_id, event, payload):
        if event == event_name:
            observed["row_exists"] = await _row_exists(payload["id"])
        await original(engagement_id, event, payload)

    monkeypatch.setattr(manager, "broadcast", spy)


async def test_deleted_event_is_post_commit(make_user, monkeypatch):
    a = await make_user()
    m = await create_methodology(a.client)
    await create_test_case(a.client, m["id"])
    eng = await create_engagement(a.client)
    await bootstrap(a.client, eng["id"], m["id"])
    item = (await list_coverage(a.client, eng["id"]))[0]

    observed: dict = {}
    _patch_broadcast(monkeypatch, "coverage_item.deleted", observed)

    r = await a.client.delete(f"{API}/coverage-items/{item['id']}")
    assert r.status_code == 204
    # At broadcast time the row was already gone — i.e. committed first.
    assert observed.get("row_exists") is False


async def test_created_event_is_post_commit(make_user, monkeypatch):
    a = await make_user()
    m = await create_methodology(a.client)
    tc = await create_test_case(a.client, m["id"])
    eng = await create_engagement(a.client)

    observed: dict = {}
    _patch_broadcast(monkeypatch, "coverage_item.created", observed)

    r = await a.client.post(
        f"{API}/coverage-items",
        json={"engagement_id": eng["id"], "test_case_id": tc["id"]},
    )
    assert r.status_code == 201
    # At broadcast time the row was already persisted (committed first).
    assert observed.get("row_exists") is True
