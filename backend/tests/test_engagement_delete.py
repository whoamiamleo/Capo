"""Engagement hard-delete: authz boundary (owner/admin/root only) and cascade."""

from __future__ import annotations

import uuid

from config import settings
from helpers import (
    bootstrap,
    coverage_by_test_case,
    create_engagement,
    list_coverage,
    methodology_id_by_name,
    methodology_seed_payload,
    seed,
)

API = settings.API_PREFIX


async def _add(client, eid, user_id, role="member"):
    return await client.post(
        f"{API}/engagements/{eid}/members", json={"user_id": user_id, "role": role}
    )


# --- Authorization boundary ------------------------------------------------
async def test_owner_can_delete(make_user):
    owner = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    assert (await owner.client.delete(f"{API}/engagements/{eng['id']}")).status_code == 204


async def test_admin_and_root_can_delete_any_engagement(make_user):
    for actor_role in ("admin", "root"):
        owner = await make_user(role="lead")
        actor = await make_user(role=actor_role)
        eng = await create_engagement(owner.client)
        # actor is not a member, but instance admin/root may delete.
        assert (
            await actor.client.delete(f"{API}/engagements/{eng['id']}")
        ).status_code == 204, actor_role


async def test_non_owner_manager_cannot_delete(make_user):
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="lead")
    await owner.client.put(f"{API}/engagements/{eid}/members/{deputy.id}/manager")
    # A manager who is not the owner still cannot delete.
    assert (await deputy.client.delete(f"{API}/engagements/{eid}")).status_code == 403
    # And it is still there.
    assert (await owner.client.get(f"{API}/engagements/{eid}")).status_code == 200


async def test_consultant_member_cannot_delete(make_user):
    owner = await make_user(role="lead")
    cons = await make_user(role="consultant")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, cons.id)
    assert (await cons.client.delete(f"{API}/engagements/{eid}")).status_code == 403


async def test_non_member_gets_404_no_leak(make_user):
    owner = await make_user(role="lead")
    stranger = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    assert (
        await stranger.client.delete(f"{API}/engagements/{eng['id']}")
    ).status_code == 404


# --- Cascade integrity -----------------------------------------------------
async def test_delete_cascades_coverage_items(db_session, make_user):
    from sqlalchemy import func, select

    from models.coverage_item import CoverageItem

    owner = await make_user(role="lead")
    name = f"M-{uuid.uuid4().hex[:8]}"
    await seed(db_session, methodology_seed_payload(name))  # T-01 chains to T-02
    mid = await methodology_id_by_name(owner.client, name)
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await bootstrap(owner.client, eid, mid)

    # Pwn T-01 — a state change on its one card, creating nothing.
    cov = await coverage_by_test_case(owner.client, eid)
    ext = {  # external_id -> tc_id
        t["external_id"]: t["id"]
        for t in (
            await owner.client.get(f"{API}/test-cases", params={"methodology_id": mid, "limit": 500})
        ).json()
    }
    await owner.client.patch(
        f"{API}/coverage-items/{cov[ext['T-01']]['id']}", json={"chaining_flag": True}
    )
    items = await list_coverage(owner.client, eid)
    assert len({i["test_case_id"] for i in items}) == len(items)  # one card each
    eid_uuid = uuid.UUID(eid)
    before = await db_session.scalar(
        select(func.count()).select_from(CoverageItem).where(CoverageItem.engagement_id == eid_uuid)
    )
    assert before > 0

    # Hard delete the engagement.
    assert (await owner.client.delete(f"{API}/engagements/{eid}")).status_code == 204

    after = await db_session.scalar(
        select(func.count()).select_from(CoverageItem).where(CoverageItem.engagement_id == eid_uuid)
    )
    assert after == 0  # every coverage item is gone with the engagement
