"""Member-management surface: user search (authz + scope), member detail list,
and the owner-protection invariant."""

from __future__ import annotations

from config import settings
from helpers import create_engagement

API = settings.API_PREFIX


async def _add(client, eid, user_id, role="member"):
    return await client.post(
        f"{API}/engagements/{eid}/members", json={"user_id": user_id, "role": role}
    )


async def _grant(client, eid, user_id):
    return await client.put(f"{API}/engagements/{eid}/members/{user_id}/manager")


# --- Member detail list ----------------------------------------------------
async def test_member_list_exposes_name_email_role(make_user):
    owner = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    members = (await owner.client.get(f"{API}/engagements/{eng['id']}/members")).json()
    me = next(m for m in members if m["user_id"] == owner.id)
    assert me["name"] == "Tester"
    assert me["email"] == owner.email
    assert me["user_role"] == "lead"
    assert me["is_manager"] is True


# --- User search authz -----------------------------------------------------
async def test_search_forbidden_for_consultant_member(make_user):
    owner = await make_user(role="lead")
    cons = await make_user(role="consultant")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, cons.id)
    r = await cons.client.get(f"{API}/engagements/{eid}/member-search", params={"q": "x"})
    assert r.status_code == 403


async def test_search_non_member_is_404(make_user):
    owner = await make_user(role="lead")
    outsider = await make_user()
    eng = await create_engagement(owner.client)
    r = await outsider.client.get(
        f"{API}/engagements/{eng['id']}/member-search", params={"q": "x"}
    )
    assert r.status_code == 404


async def test_search_allowed_for_manager_and_admin(make_user):
    owner = await make_user(role="lead")
    admin = await make_user(role="admin")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    # Engagement manager (owner) and a global admin (non-member) may both search.
    assert (await owner.client.get(f"{API}/engagements/{eid}/member-search", params={"q": "Tester"})).status_code == 200
    assert (await admin.client.get(f"{API}/engagements/{eid}/member-search", params={"q": "Tester"})).status_code == 200


async def test_search_requires_a_query(make_user):
    owner = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    r = await owner.client.get(f"{API}/engagements/{eng['id']}/member-search")
    assert r.status_code == 422


# --- User search scope (excludes members, returns name+email+id) -----------
async def test_search_returns_name_email_and_excludes_members(make_user):
    owner = await make_user(role="lead")
    target = await make_user()
    eng = await create_engagement(owner.client)
    eid = eng["id"]

    hits = (
        await owner.client.get(
            f"{API}/engagements/{eid}/member-search", params={"q": target.email}
        )
    ).json()
    hit = next(h for h in hits if h["id"] == target.id)
    assert hit["name"] == "Tester"
    assert hit["email"] == target.email

    # Once added, the target is excluded from results.
    await _add(owner.client, eid, target.id)
    hits2 = (
        await owner.client.get(
            f"{API}/engagements/{eid}/member-search", params={"q": target.email}
        )
    ).json()
    assert all(h["id"] != target.id for h in hits2)


# --- Owner protection ------------------------------------------------------
async def test_owner_cannot_be_removed(make_user):
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="lead")
    await _grant(owner.client, eid, deputy.id)  # deputy is a manager too

    r = await deputy.client.delete(f"{API}/engagements/{eid}/members/{owner.id}")
    assert r.status_code == 409
    assert "owner" in r.json()["detail"].lower()


async def test_owner_manager_right_cannot_be_revoked(make_user):
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="lead")
    await _grant(owner.client, eid, deputy.id)

    r = await deputy.client.delete(f"{API}/engagements/{eid}/members/{owner.id}/manager")
    assert r.status_code == 409


async def test_non_owner_member_can_be_removed(make_user):
    owner = await make_user(role="lead")
    member = await make_user()
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, member.id)
    assert (await owner.client.delete(f"{API}/engagements/{eid}/members/{member.id}")).status_code == 204


async def test_non_owner_manager_can_be_revoked(make_user):
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="lead")
    await _grant(owner.client, eid, deputy.id)

    r = await owner.client.delete(f"{API}/engagements/{eid}/members/{deputy.id}/manager")
    assert r.status_code == 200
    assert r.json()["is_manager"] is False


async def test_grant_manager_to_consultant_rejected(make_user):
    owner = await make_user(role="lead")
    cons = await make_user(role="consultant")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, cons.id)
    assert (await _grant(owner.client, eid, cons.id)).status_code == 422
