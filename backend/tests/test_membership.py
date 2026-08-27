"""Engagement membership management."""

from __future__ import annotations

from config import settings
from helpers import create_engagement

API = settings.API_PREFIX


async def test_add_member_grants_access(make_user):
    a = await make_user()
    b = await make_user()
    eng = await create_engagement(a.client)
    eid = eng["id"]

    # Before being added, B cannot see the engagement.
    assert (await b.client.get(f"{API}/engagements/{eid}")).status_code == 404

    r = await a.client.post(
        f"{API}/engagements/{eid}/members", json={"user_id": b.id}
    )
    assert r.status_code == 201

    # Now B can.
    assert (await b.client.get(f"{API}/engagements/{eid}")).status_code == 200


async def test_remove_member(make_user):
    a = await make_user()
    b = await make_user()
    eng = await create_engagement(a.client)
    eid = eng["id"]
    await a.client.post(f"{API}/engagements/{eid}/members", json={"user_id": b.id})

    r = await a.client.delete(f"{API}/engagements/{eid}/members/{b.id}")
    assert r.status_code == 204
    assert (await b.client.get(f"{API}/engagements/{eid}")).status_code == 404


async def test_cannot_remove_last_member(make_user):
    a = await make_user()
    eng = await create_engagement(a.client)
    eid = eng["id"]
    r = await a.client.delete(f"{API}/engagements/{eid}/members/{a.id}")
    assert r.status_code == 409


async def test_non_member_cannot_manage_members(make_user):
    a = await make_user()
    b = await make_user()
    eng = await create_engagement(a.client)
    eid = eng["id"]
    # B is not a member: listing or adding must 404 (no existence leak).
    assert (await b.client.get(f"{API}/engagements/{eid}/members")).status_code == 404
    assert (
        await b.client.post(
            f"{API}/engagements/{eid}/members", json={"user_id": b.id}
        )
    ).status_code == 404
