"""Authorization / IDOR: a non-member must not reach another engagement.

Every cross-engagement access returns 404 (indistinguishable from non-existent),
so the engagement id space cannot be enumerated.
"""

from __future__ import annotations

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


@pytest.fixture
async def victim_setup(make_user):
    """Alice owns an engagement with one coverage item; Bob is an outsider."""
    alice = await make_user()
    bob = await make_user()
    m = await create_methodology(alice.client)
    tc = await create_test_case(alice.client, m["id"])
    eng = await create_engagement(alice.client, client_name="Victim")
    await bootstrap(alice.client, eng["id"], m["id"])
    item = (await list_coverage(alice.client, eng["id"]))[0]
    return {
        "alice": alice,
        "bob": bob,
        "eid": eng["id"],
        "mid": m["id"],
        "tcid": tc["id"],
        "cid": item["id"],
    }


async def test_outsider_cannot_read_engagement(victim_setup):
    bob, eid = victim_setup["bob"], victim_setup["eid"]
    assert (await bob.client.get(f"{API}/engagements/{eid}")).status_code == 404


async def test_outsider_cannot_mutate_engagement(victim_setup):
    bob, eid = victim_setup["bob"], victim_setup["eid"]
    assert (
        await bob.client.patch(f"{API}/engagements/{eid}", json={"client_name": "pwn"})
    ).status_code == 404
    assert (await bob.client.delete(f"{API}/engagements/{eid}")).status_code == 404


async def test_outsider_cannot_read_summary_or_list(victim_setup):
    bob, eid = victim_setup["bob"], victim_setup["eid"]
    assert (
        await bob.client.get(f"{API}/engagements/{eid}/coverage-summary")
    ).status_code == 404
    assert (
        await bob.client.get(f"{API}/coverage-items", params={"engagement_id": eid})
    ).status_code == 404


async def test_outsider_cannot_touch_coverage_item(victim_setup):
    bob, cid = victim_setup["bob"], victim_setup["cid"]
    assert (await bob.client.get(f"{API}/coverage-items/{cid}")).status_code == 404
    assert (
        await bob.client.patch(f"{API}/coverage-items/{cid}", json={"status": "completed"})
    ).status_code == 404
    assert (await bob.client.delete(f"{API}/coverage-items/{cid}")).status_code == 404


async def test_outsider_create_coverage_is_404_not_409(victim_setup):
    """Creating against a real, already-covered test case must not leak via 409."""
    bob = victim_setup["bob"]
    r = await bob.client.post(
        f"{API}/coverage-items",
        json={"engagement_id": victim_setup["eid"], "test_case_id": victim_setup["tcid"]},
    )
    assert r.status_code == 404  # membership denied before any existence check


async def test_outsider_cannot_bootstrap(victim_setup):
    bob, eid, mid = victim_setup["bob"], victim_setup["eid"], victim_setup["mid"]
    r = await bob.client.post(
        f"{API}/engagements/{eid}/coverage/bootstrap", params={"methodology_id": mid}
    )
    assert r.status_code == 404


async def test_outsider_engagement_not_in_list(victim_setup):
    bob, eid = victim_setup["bob"], victim_setup["eid"]
    listing = await bob.client.get(f"{API}/engagements")
    assert eid not in {e["id"] for e in listing.json()}
