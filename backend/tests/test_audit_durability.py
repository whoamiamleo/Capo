"""A success audit record must only ever describe a change that is durable.

Every governed mutation is recorded in its own committed transaction. If that
record were written before the request's own transaction committed, a failure
at commit time would leave a "success" line for a change that never happened.
These tests make the request transaction fail to commit (it rolls back instead)
and assert that the audit log and the database still agree: if a success
record exists, the change it describes was saved.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from config import settings
from database import AsyncSessionLocal, get_db
from helpers import create_engagement, create_methodology, create_test_case
from main import app
from models.audit import AuditLogEntry
from models.methodology import Methodology
from models.test_case import TestCase as CatalogueCase
from models.user import User

API = settings.API_PREFIX


@pytest.fixture
def commit_fails():
    """Make request transactions roll back instead of committing, standing in for
    a failure at commit time. Explicit commits inside a route still go through,
    which is exactly the behaviour under test."""

    async def _rolling_back_db():
        async with AsyncSessionLocal() as session:
            try:
                yield session
            finally:
                await session.rollback()
                await session.close()

    app.dependency_overrides[get_db] = _rolling_back_db
    yield
    app.dependency_overrides.pop(get_db, None)


async def _records(event_type: str, **detail_match) -> list[AuditLogEntry]:
    async with AsyncSessionLocal() as s:
        rows = (
            await s.scalars(select(AuditLogEntry).where(AuditLogEntry.event_type == event_type))
        ).all()
    return [
        r for r in rows
        if all((r.detail or {}).get(k) == v for k, v in detail_match.items())
    ]


async def _get(model, pk):
    async with AsyncSessionLocal() as s:
        return await s.get(model, pk)


async def test_methodology_create_audit_matches_db(make_user, commit_fails):
    root = await make_user(role="root")
    name = f"Durable-{uuid.uuid4().hex[:8]}"
    r = await root.client.post(f"{API}/methodologies", json={"name": name, "version": "1"})
    audited = await _records("catalogue_changed", name=name)
    async with AsyncSessionLocal() as s:
        saved = await s.scalar(select(Methodology).where(Methodology.name == name))
    # The request must have reached the handler, or the check proves nothing.
    assert r.status_code < 300, (r.status_code, r.text)
    assert bool(audited) == (saved is not None), (r.status_code, len(audited), saved)


async def test_methodology_update_audit_matches_db(make_user, commit_fails):
    root = await make_user(role="root")
    m = await create_methodology()
    r = await root.client.patch(f"{API}/methodologies/{m['id']}", json={"description": "new"})
    audited = [
        x for x in await _records("catalogue_changed", id=m["id"])
        if x.detail.get("action") == "update"
    ]
    saved = await _get(Methodology, uuid.UUID(m["id"]))
    # The request must have reached the handler, or the check proves nothing.
    assert r.status_code < 300, (r.status_code, r.text)
    assert bool(audited) == (saved.description == "new"), r.status_code


async def test_test_case_delete_audit_matches_db(make_user, commit_fails):
    root = await make_user(role="root")
    m = await create_methodology()
    tc = await create_test_case(methodology_id=m["id"], name="gone")
    r = await root.client.delete(f"{API}/test-cases/{tc['id']}")
    audited = [
        x for x in await _records("catalogue_changed", id=tc["id"])
        if x.detail.get("action") == "delete"
    ]
    still_there = await _get(CatalogueCase, uuid.UUID(tc["id"]))
    # The request must have reached the handler, or the check proves nothing.
    assert r.status_code < 300, (r.status_code, r.text)
    assert bool(audited) == (still_there is None), r.status_code


async def test_settings_change_audit_matches_db(make_user, commit_fails, reset_instance_config):
    root = await make_user(role="root")
    company = f"Durable Co {uuid.uuid4().hex[:6]}"
    r = await root.client.put(f"{API}/settings/company", json={"company": company})
    audited = [
        x for x in await _records("settings_changed")
        if (x.detail or {}).get("changed", {}).get("company", {}).get("new") == company
    ]
    app.dependency_overrides.pop(get_db, None)
    current = (await root.client.get(f"{API}/instance")).json().get("company")
    # The request must have reached the handler, or the check proves nothing.
    assert r.status_code < 300, (r.status_code, r.text)
    assert bool(audited) == (current == company), r.status_code


async def test_role_change_audit_matches_db(make_user, commit_fails):
    admin = await make_user(role="admin")
    target = await make_user(role="consultant")
    r = await admin.client.patch(f"{API}/users/{target.id}/role", json={"role": "lead"})
    audited = [
        x for x in await _records("role_change")
        if str(x.target_user_id) == target.id and x.detail.get("new_role") == "lead"
    ]
    saved = await _get(User, uuid.UUID(target.id))
    # The request must have reached the handler, or the check proves nothing.
    assert r.status_code < 300, (r.status_code, r.text)
    assert bool(audited) == (saved.role.value == "lead"), r.status_code


async def test_user_delete_audit_matches_db(make_user, commit_fails):
    admin = await make_user(role="admin")
    target = await make_user(role="consultant")
    r = await admin.client.delete(f"{API}/users/{target.id}")
    audited = [x for x in await _records("user_deleted") if str(x.target_user_id) == target.id]
    saved = await _get(User, uuid.UUID(target.id))
    # The request must have reached the handler, or the check proves nothing.
    assert r.status_code < 300, (r.status_code, r.text)
    assert bool(audited) == (saved is None), r.status_code


async def test_logout_audit_matches_db(make_user, commit_fails):
    u = await make_user(role="lead")
    before = (await _get(User, uuid.UUID(u.id))).token_version
    r = await u.client.post(f"{API}/auth/logout")
    audited = [x for x in await _records("logout") if str(x.actor_user_id) == u.id]
    after = (await _get(User, uuid.UUID(u.id))).token_version
    # The request must have reached the handler, or the check proves nothing.
    assert r.status_code < 300, (r.status_code, r.text)
    assert bool(audited) == (after == before + 1), r.status_code


async def test_engagement_delete_audit_matches_db(make_user, commit_fails):
    owner = await make_user(role="lead")
    # Created out-of-band of the failing commit, so it really exists first.
    eng_id = await _committed_engagement(owner)
    r = await owner.client.delete(f"{API}/engagements/{eng_id}")
    audited = await _records("engagement_deleted", engagement_id=eng_id)
    from models.engagement import Engagement

    still_there = await _get(Engagement, uuid.UUID(eng_id))
    # The request must have reached the handler, or the check proves nothing.
    assert r.status_code < 300, (r.status_code, r.text)
    assert bool(audited) == (still_there is None), r.status_code


async def _committed_engagement(owner) -> str:
    saved = app.dependency_overrides.pop(get_db, None)
    try:
        return (await create_engagement(owner.client, client_name="Durable Eng"))["id"]
    finally:
        if saved is not None:
            app.dependency_overrides[get_db] = saved
