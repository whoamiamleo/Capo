"""Root/admin methodology management: usage listing + delete with in-use block.

Deleting a methodology cascades to its test cases and (via ON DELETE CASCADE) to
any engagement coverage items for those cases — so a methodology any engagement
has bootstrapped from must NOT be deletable. This proves the block holds and no
coverage is destroyed.
"""

from __future__ import annotations

import uuid

import pytest

from config import settings
from helpers import (
    bootstrap,
    create_engagement,
    create_methodology,
    create_test_case,
    list_coverage,
)

API = settings.API_PREFIX


def _name() -> str:
    return f"Mgmt-{uuid.uuid4().hex[:10]}"


async def _usage_row(client, mid: str):
    rows = (await client.get(f"{API}/methodologies/usage")).json()
    return next((r for r in rows if r["id"] == mid), None)


# --- Usage listing (ROOT only) ---------------------------------------------
async def test_usage_lists_counts_for_root(make_user):
    viewer = await make_user(role="root")
    name = _name()
    m = await create_methodology(name=name)
    await create_test_case(methodology_id=m["id"], name="a")
    await create_test_case(methodology_id=m["id"], name="b")

    row = await _usage_row(viewer.client, m["id"])
    assert row is not None
    assert row["name"] == name and row["test_case_count"] == 2
    assert row["engagements_using"] == 0


@pytest.mark.parametrize("role", ["consultant", "lead", "admin"])
async def test_usage_is_root_only(make_user, role):
    u = await make_user(role=role)
    assert (await u.client.get(f"{API}/methodologies/usage")).status_code == 403


async def test_usage_requires_auth(client):
    assert (await client.get(f"{API}/methodologies/usage")).status_code == 401


async def test_usage_reflects_engagement_bootstrap(make_user):
    root = await make_user(role="root")
    lead = await make_user()
    m = await create_methodology(name=_name())
    await create_test_case(methodology_id=m["id"], name="a")
    eng = await create_engagement(lead.client)
    await bootstrap(lead.client, eng["id"], m["id"])

    row = await _usage_row(root.client, m["id"])
    assert row["engagements_using"] == 1


# --- Delete: unused succeeds (root) -----------------------------------------
async def test_delete_unused_methodology_succeeds(make_user):
    root = await make_user(role="root")
    m = await create_methodology(name=_name())
    assert (await root.client.delete(f"{API}/methodologies/{m['id']}")).status_code == 204
    # Gone from both the catalogue and the usage list.
    assert await _usage_row(root.client, m["id"]) is None
    assert (await root.client.get(f"{API}/methodologies/{m['id']}")).status_code == 404


# --- Delete: in-use blocked (root), nothing destroyed -----------------------
async def test_delete_in_use_methodology_blocked_and_intact(make_user):
    root = await make_user(role="root")
    lead = await make_user()
    name = _name()
    m = await create_methodology(name=name)
    await create_test_case(methodology_id=m["id"], name="a")
    await create_test_case(methodology_id=m["id"], name="b")
    eng = await create_engagement(lead.client)
    await bootstrap(lead.client, eng["id"], m["id"])
    assert len(await list_coverage(lead.client, eng["id"])) == 2

    # Even root's delete is refused with a clear 409 while the methodology is in use
    # (the guard is at the service chokepoint — the in-use block is not an authz gate).
    r = await root.client.delete(f"{API}/methodologies/{m['id']}")
    assert r.status_code == 409, r.text
    assert "cannot be deleted" in r.json()["detail"].lower()
    assert "1 engagement" in r.json()["detail"]

    # The methodology AND the engagement's coverage are fully intact.
    assert (await root.client.get(f"{API}/methodologies/{m['id']}")).status_code == 200
    assert len(await list_coverage(lead.client, eng["id"])) == 2


# --- Delete: ROOT only (admin included in the denied set) -------------------
@pytest.mark.parametrize("role", ["consultant", "lead", "admin"])
async def test_delete_is_root_only(make_user, role):
    root = await make_user(role="root")
    m = await create_methodology(name=_name())
    u = await make_user(role=role)
    assert (await u.client.delete(f"{API}/methodologies/{m['id']}")).status_code == 403
    # Still present.
    assert (await root.client.get(f"{API}/methodologies/{m['id']}")).status_code == 200


# --- Delete: audited --------------------------------------------------------
async def test_delete_is_audited(make_user):
    root = await make_user(role="root")
    name = _name()
    m = await create_methodology(name=name, version="3.0")
    assert (await root.client.delete(f"{API}/methodologies/{m['id']}")).status_code == 204

    entries = (
        await root.client.get(f"{API}/audit", params={"event_type": "catalogue_changed"})
    ).json()
    assert any(
        e["detail"]
        and e["detail"].get("action") == "delete"
        and e["detail"].get("resource") == "methodology"
        and e["detail"].get("name") == name
        and e["detail"].get("version") == "3.0"
        and e["actor_email"] == root.email
        for e in entries
    )
