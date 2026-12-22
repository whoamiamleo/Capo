"""Authorization hardening.

- Engagement powers follow the global role: a demoted consultant keeps none,
  and demoting someone who still owns engagements is refused.
- Member search needs three characters and never lists root or unverified
  accounts. Unverified accounts cannot be added.
- Removing a member unassigns their cards. Membership races serialize.
- Role and delete endpoints, and coverage links, do not reveal which ids exist.
- Concurrent duplicates answer cleanly, oversized link lists are refused, and
  manager no-ops leave no audit record.
- State-changing requests from a foreign browser Origin are refused.
"""

from __future__ import annotations

import asyncio
import uuid

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from config import settings
from database import AsyncSessionLocal
from helpers import (
    bootstrap,
    create_engagement,
    create_methodology,
    create_test_case,
    list_coverage,
    set_display_name,
    set_role,
    set_verified,
)
from main import app
from models.engagement import Engagement
from models.engagement_member import EngagementMember

API = settings.API_PREFIX


async def _add(client, eid, user_id):
    return await client.post(f"{API}/engagements/{eid}/members", json={"user_id": user_id})


async def _grant(client, eid, user_id):
    return await client.put(f"{API}/engagements/{eid}/members/{user_id}/manager")


async def _board(owner, *members):
    m = await create_methodology()
    await create_test_case(methodology_id=m["id"], name="tc0", category="c0")
    await create_test_case(methodology_id=m["id"], name="tc1", category="c1")
    eng = await create_engagement(owner.client)
    for u in members:
        assert (await _add(owner.client, eng["id"], u.id)).status_code in (200, 201)
    return m, eng


async def _membership(eid, uid):
    async with AsyncSessionLocal() as s:
        return await s.get(
            EngagementMember, {"engagement_id": uuid.UUID(eid), "user_id": uuid.UUID(uid)}
        )


# --- Demotion -----------------------------------------------------------------
async def test_demoting_a_manager_to_consultant_strips_the_manager_right(make_user):
    owner, admin, mgr = await make_user("lead"), await make_user("admin"), await make_user("lead")
    m, eng = await _board(owner, mgr)
    assert (await _grant(owner.client, eng["id"], mgr.id)).status_code == 200

    r = await admin.client.patch(f"{API}/users/{mgr.id}/role", json={"role": "consultant"})
    assert r.status_code == 200, r.text
    assert (await _membership(eng["id"], mgr.id)).is_manager is False
    r = await mgr.client.patch(f"{API}/engagements/{eng['id']}", json={"status": "active"})
    assert r.status_code == 403
    r = await mgr.client.post(
        f"{API}/engagements/{eng['id']}/coverage/bootstrap", params={"methodology_id": m["id"]}
    )
    assert r.status_code == 403


async def test_demoting_an_owner_to_consultant_is_refused(make_user):
    owner, admin = await make_user("lead"), await make_user("admin")
    await create_engagement(owner.client)
    r = await admin.client.patch(f"{API}/users/{owner.id}/role", json={"role": "consultant"})
    assert r.status_code == 409, r.text
    assert (await owner.client.get(f"{API}/auth/me")).json()["role"] == "lead"


async def test_a_consultant_never_exercises_a_stored_manager_or_owner_right(make_user):
    """Defence in depth: even if a stale row says otherwise, a consultant cannot
    manage or own (the rights follow the global role at use time)."""
    owner, cons = await make_user("lead"), await make_user("consultant")
    m, eng = await _board(owner, cons)
    async with AsyncSessionLocal() as s:
        await s.execute(
            update(EngagementMember)
            .where(EngagementMember.user_id == uuid.UUID(cons.id))
            .values(is_manager=True)
        )
        await s.commit()
    r = await cons.client.patch(f"{API}/engagements/{eng['id']}", json={"status": "active"})
    assert r.status_code == 403

    await set_role(owner.id, "consultant")
    assert (await owner.client.delete(f"{API}/engagements/{eng['id']}")).status_code == 403
    r = await owner.client.post(f"{API}/engagements/{eng['id']}/transfer", json={"new_owner_id": cons.id})
    assert r.status_code == 403


# --- Member search and adding --------------------------------------------------
async def test_member_search_needs_three_characters(make_user):
    owner = await make_user("lead")
    eng = await create_engagement(owner.client)
    for q in ("a", "ab", "  ab  "):
        r = await owner.client.get(f"{API}/engagements/{eng['id']}/member-search", params={"q": q})
        assert r.status_code == 422, (q, r.text)


async def test_member_search_never_lists_root_or_unverified_accounts(make_user):
    owner = await make_user("lead")
    root = await make_user("root")
    pending = await make_user("consultant")
    visible = await make_user("consultant")
    tag = uuid.uuid4().hex[:8]
    for u in (root, pending, visible):
        await set_display_name(u.id, f"Findme {tag}")
    await set_verified(pending.id, False)
    eng = await create_engagement(owner.client)

    r = await owner.client.get(f"{API}/engagements/{eng['id']}/member-search", params={"q": tag})
    assert r.status_code == 200
    assert {u["id"] for u in r.json()} == {visible.id}


async def test_unverified_accounts_cannot_be_added(make_user):
    owner, pending = await make_user("lead"), await make_user("consultant")
    await set_verified(pending.id, False)
    eng = await create_engagement(owner.client)
    r = await _add(owner.client, eng["id"], pending.id)
    assert r.status_code == 422, r.text


# --- Removing a member ---------------------------------------------------------
async def test_removing_a_member_unassigns_their_cards(make_user):
    owner, cons = await make_user("lead"), await make_user("consultant")
    m, eng = await _board(owner, cons)
    await bootstrap(owner.client, eng["id"], m["id"])
    item = (await list_coverage(owner.client, eng["id"]))[0]
    r = await owner.client.patch(f"{API}/coverage-items/{item['id']}", json={"assigned_to": cons.id})
    assert r.status_code == 200

    assert (await owner.client.delete(f"{API}/engagements/{eng['id']}/members/{cons.id}")).status_code in (200, 204)
    r = await owner.client.get(f"{API}/coverage-items/{item['id']}")
    assert r.json()["assigned_to"] is None


# --- No existence oracles ------------------------------------------------------
async def test_role_and_delete_endpoints_answer_unauthorized_callers_the_same(make_user):
    cons, admin = await make_user("consultant"), await make_user("admin")
    unknown = str(uuid.uuid4())
    for method, path, body in (
        ("PATCH", "/users/{}/role", {"role": "lead"}),
        ("DELETE", "/users/{}", None),
    ):
        real = await cons.client.request(method, f"{API}{path.format(admin.id)}", json=body)
        fake = await cons.client.request(method, f"{API}{path.format(unknown)}", json=body)
        assert real.status_code == fake.status_code == 403
        assert real.json() == fake.json()


async def test_link_errors_do_not_reveal_other_engagements_items(make_user):
    owner, other = await make_user("lead"), await make_user("lead")
    m, eng = await _board(owner)
    await bootstrap(owner.client, eng["id"], m["id"])
    mine = (await list_coverage(owner.client, eng["id"]))[0]
    m2, eng2 = await _board(other)
    await bootstrap(other.client, eng2["id"], m2["id"])
    theirs = (await list_coverage(other.client, eng2["id"]))[0]

    real = await owner.client.patch(
        f"{API}/coverage-items/{mine['id']}", json={"linked_coverage_item_ids": [theirs["id"]]}
    )
    fake = await owner.client.patch(
        f"{API}/coverage-items/{mine['id']}", json={"linked_coverage_item_ids": [str(uuid.uuid4())]}
    )
    assert real.status_code == fake.status_code == 422
    assert real.json() == fake.json()


# --- Concurrency and size ------------------------------------------------------
async def test_concurrent_duplicate_adds_and_bootstraps_never_500(make_user):
    owner, cons = await make_user("lead"), await make_user("consultant")
    m, eng = await _board(owner)

    async def as_owner(method, path, **kw):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver",
            cookies=owner.client.cookies,
        ) as c:
            return (await c.request(method, f"{API}{path}", **kw)).status_code

    adds = await asyncio.gather(*(
        as_owner("POST", f"/engagements/{eng['id']}/members", json={"user_id": cons.id})
        for _ in range(6)
    ))
    boots = await asyncio.gather(*(
        as_owner("POST", f"/engagements/{eng['id']}/coverage/bootstrap", params={"methodology_id": m["id"]})
        for _ in range(6)
    ))
    assert 500 not in adds + boots, (adds, boots)
    assert len(await list_coverage(owner.client, eng["id"])) == 2


async def test_oversized_link_lists_are_refused(make_user):
    owner = await make_user("lead")
    m, eng = await _board(owner)
    await bootstrap(owner.client, eng["id"], m["id"])
    item = (await list_coverage(owner.client, eng["id"]))[0]
    r = await owner.client.patch(
        f"{API}/coverage-items/{item['id']}",
        json={"linked_coverage_item_ids": [str(uuid.uuid4()) for _ in range(501)]},
    )
    assert r.status_code == 422


async def test_transfer_and_remove_racing_never_orphan_the_owner(make_user):
    for _ in range(5):
        owner, nxt = await make_user("lead"), await make_user("lead")
        _, eng = await _board(owner, nxt)
        await asyncio.gather(
            owner.client.post(f"{API}/engagements/{eng['id']}/transfer", json={"new_owner_id": nxt.id}),
            owner.client.delete(f"{API}/engagements/{eng['id']}/members/{nxt.id}"),
        )
        async with AsyncSessionLocal() as s:
            created_by = await s.scalar(
                select(Engagement.created_by).where(Engagement.id == uuid.UUID(eng["id"]))
            )
            owner_row = await s.get(
                EngagementMember, {"engagement_id": uuid.UUID(eng["id"]), "user_id": created_by}
            )
        assert owner_row is not None and owner_row.is_manager


# --- Manager no-ops ------------------------------------------------------------
async def test_manager_no_ops_change_nothing_and_leave_no_record(make_user):
    owner, root = await make_user("lead"), await make_user("root")
    mgr, lead = await make_user("lead"), await make_user("lead")
    _, eng = await _board(owner, mgr, lead)
    await _grant(owner.client, eng["id"], mgr.id)

    async def count(event):
        r = await root.client.get(f"{API}/audit", params={"event_type": event, "limit": 500})
        return sum(1 for x in r.json() if x.get("detail", {}).get("engagement_id") == eng["id"])

    granted, revoked = await count("manager_granted"), await count("manager_revoked")
    assert (await _grant(owner.client, eng["id"], mgr.id)).status_code == 200  # already one
    r = await mgr.client.delete(f"{API}/engagements/{eng['id']}/members/{lead.id}/manager")
    assert r.status_code == 200, r.text  # lead was never a manager: nothing to unseat
    assert await count("manager_granted") == granted
    assert await count("manager_revoked") == revoked


# --- Foreign browser origins ---------------------------------------------------
async def test_writes_from_a_foreign_origin_are_refused(make_user, monkeypatch):
    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", ["https://capo.example.com"])
    owner = await make_user("lead")
    m, eng = await _board(owner)
    url = f"{API}/engagements/{eng['id']}/coverage/bootstrap"

    r = await owner.client.post(url, params={"methodology_id": m["id"]}, headers={"Origin": "https://evil.example.com"})
    assert r.status_code == 403
    r = await owner.client.post(url, params={"methodology_id": m["id"]}, headers={"Sec-Fetch-Site": "same-site"})
    assert r.status_code == 403
    assert await list_coverage(owner.client, eng["id"]) == []

    r = await owner.client.post(url, params={"methodology_id": m["id"]}, headers={"Origin": "https://capo.example.com"})
    assert r.status_code == 201, r.text
    # Reads and non-browser clients (no Origin) are unaffected.
    r = await owner.client.get(f"{API}/engagements/{eng['id']}", headers={"Origin": "https://evil.example.com"})
    assert r.status_code == 200
