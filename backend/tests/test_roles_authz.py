"""Phase 5 — global roles + per-engagement management authorization.

Every rule in the model is asserted at the API level (not just the UI), with an
emphasis on the privilege-escalation paths an attacker would actually try:
a consultant reaching management, a member self-promoting, a manager of one
engagement reaching across to another, and self-assigning admin.

Roles default in ``make_user`` to ``lead``; consultants and admins are requested
explicitly. Admin is provisioned out-of-band (it is never self-assignable).
"""

from __future__ import annotations

from config import settings
from helpers import create_engagement

API = settings.API_PREFIX


async def _members(client, eid: str) -> dict[str, dict]:
    """user_id -> membership row for an engagement."""
    r = await client.get(f"{API}/engagements/{eid}/members")
    assert r.status_code == 200, r.text
    return {m["user_id"]: m for m in r.json()}


async def _add(client, eid: str, user_id: str, role: str = "member"):
    return await client.post(
        f"{API}/engagements/{eid}/members", json={"user_id": user_id, "role": role}
    )


# --- Create-engagement gate (global role) ---------------------------------
async def test_consultant_cannot_create_engagement(make_user):
    c = await make_user(role="consultant")
    r = await c.client.post(
        f"{API}/engagements", json={"client_name": "X", "engagement_type": "web_app"}
    )
    assert r.status_code == 403


async def test_lead_can_create_and_is_recorded_owner_and_manager(make_user):
    lead = await make_user(role="lead")
    eng = await create_engagement(lead.client)
    assert eng["created_by"] == lead.id
    members = await _members(lead.client, eng["id"])
    assert members[lead.id]["is_manager"] is True
    assert members[lead.id]["role"] == "lead"


async def test_admin_can_create_engagement(make_user):
    admin = await make_user(role="admin")
    r = await admin.client.post(
        f"{API}/engagements", json={"client_name": "X", "engagement_type": "web_app"}
    )
    assert r.status_code == 201


# --- Creator manages; added member does not inherit management ------------
async def test_creator_can_manage_members(make_user):
    lead = await make_user()
    member = await make_user()
    eng = await create_engagement(lead.client)
    assert (await _add(lead.client, eng["id"], member.id)).status_code == 201


async def test_added_lead_without_grant_cannot_manage(make_user):
    owner = await make_user(role="lead")
    added = await make_user(role="lead")  # a lead, but only added as a member
    outsider = await make_user()
    eng = await create_engagement(owner.client)
    assert (await _add(owner.client, eng["id"], added.id)).status_code == 201

    # The added lead can view (member) ...
    assert (await added.client.get(f"{API}/engagements/{eng['id']}")).status_code == 200
    # ... but cannot manage members: member, not manager -> 403 (not 404, no leak).
    r = await _add(added.client, eng["id"], outsider.id)
    assert r.status_code == 403
    # And the side effect did not happen.
    assert outsider.id not in await _members(owner.client, eng["id"])


async def test_consultant_member_cannot_manage(make_user):
    owner = await make_user(role="lead")
    cons = await make_user(role="consultant")
    outsider = await make_user()
    eng = await create_engagement(owner.client)
    assert (await _add(owner.client, eng["id"], cons.id)).status_code == 201
    assert (await cons.client.get(f"{API}/engagements/{eng['id']}")).status_code == 200
    assert (await _add(cons.client, eng["id"], outsider.id)).status_code == 403


# --- Granting / revoking the manager right --------------------------------
async def test_granted_lead_can_manage(make_user):
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    newcomer = await make_user()
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="lead")

    grant = await owner.client.put(f"{API}/engagements/{eid}/members/{deputy.id}/manager")
    assert grant.status_code == 200
    assert grant.json()["is_manager"] is True

    # Now the deputy can manage.
    assert (await _add(deputy.client, eid, newcomer.id)).status_code == 201


async def test_grant_manager_to_consultant_rejected(make_user):
    owner = await make_user(role="lead")
    cons = await make_user(role="consultant")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, cons.id)
    r = await owner.client.put(f"{API}/engagements/{eid}/members/{cons.id}/manager")
    assert r.status_code == 422


async def test_grant_to_non_member_is_404(make_user):
    owner = await make_user(role="lead")
    stranger = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    r = await owner.client.put(
        f"{API}/engagements/{eng['id']}/members/{stranger.id}/manager"
    )
    assert r.status_code == 404


async def test_revoke_manager_removes_capability(make_user):
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    newcomer = await make_user()
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="lead")
    await owner.client.put(f"{API}/engagements/{eid}/members/{deputy.id}/manager")

    revoke = await owner.client.delete(f"{API}/engagements/{eid}/members/{deputy.id}/manager")
    assert revoke.status_code == 200
    assert revoke.json()["is_manager"] is False
    assert (await _add(deputy.client, eid, newcomer.id)).status_code == 403


async def test_owner_manager_right_is_protected(make_user):
    # The owner's manager right cannot be revoked (replaces the last-manager guard).
    owner = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    r = await owner.client.delete(
        f"{API}/engagements/{eng['id']}/members/{owner.id}/manager"
    )
    assert r.status_code == 409


async def test_owner_cannot_be_removed(make_user):
    # The owner cannot be removed from their own engagement (owner protection).
    owner = await make_user(role="lead")
    member = await make_user()
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, member.id)
    r = await owner.client.delete(f"{API}/engagements/{eid}/members/{owner.id}")
    assert r.status_code == 409


# --- Admin: full-instance access + management -----------------------------
async def test_admin_manages_any_engagement(make_user):
    owner = await make_user(role="lead")
    admin = await make_user(role="admin")
    newcomer = await make_user()
    eng = await create_engagement(owner.client)
    eid = eng["id"]

    # Admin is not a member yet can view and manage.
    assert (await admin.client.get(f"{API}/engagements/{eid}")).status_code == 200
    assert (await _add(admin.client, eid, newcomer.id)).status_code == 201
    assert (
        await admin.client.delete(f"{API}/engagements/{eid}/members/{newcomer.id}")
    ).status_code == 204


async def test_admin_sees_all_engagements_others_do_not(make_user):
    owner = await make_user(role="lead")
    admin = await make_user(role="admin")
    other = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    eid = eng["id"]

    admin_list = {e["id"] for e in (await admin.client.get(f"{API}/engagements")).json()}
    other_list = {e["id"] for e in (await other.client.get(f"{API}/engagements")).json()}
    assert eid in admin_list
    assert eid not in other_list


# --- Cross-engagement isolation (no manager bleed-through) ----------------
async def test_manager_of_one_cannot_manage_another(make_user):
    lead1 = await make_user(role="lead")
    lead2 = await make_user(role="lead")
    victim = await make_user()
    eng2 = await create_engagement(lead2.client)  # lead1 is a stranger to eng2

    # lead1 manages their own engagement, but eng2 must be invisible: 404, and
    # management is refused the same way (no existence leak across engagements).
    assert (await lead1.client.get(f"{API}/engagements/{eng2['id']}")).status_code == 404
    assert (await _add(lead1.client, eng2["id"], victim.id)).status_code == 404


async def test_non_member_management_is_404_no_leak(make_user):
    owner = await make_user(role="lead")
    stranger = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    assert (await stranger.client.get(f"{API}/engagements/{eid}/members")).status_code == 404
    assert (await _add(stranger.client, eid, stranger.id)).status_code == 404
    assert (
        await stranger.client.put(f"{API}/engagements/{eid}/members/{owner.id}/manager")
    ).status_code == 404


# --- Self-escalation attempts ---------------------------------------------
async def test_member_cannot_self_grant_manager(make_user):
    owner = await make_user(role="lead")
    member = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, member.id, role="lead")
    # A non-manager member tries to promote themselves -> 403.
    r = await member.client.put(f"{API}/engagements/{eid}/members/{member.id}/manager")
    assert r.status_code == 403
    assert (await _members(owner.client, eid))[member.id]["is_manager"] is False
