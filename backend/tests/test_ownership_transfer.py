"""Engagement ownership transfer — authorization, target eligibility, the owner
invariant, audit capture, and the end-to-end deletion-unblock.

Adversarial focus: only the owner or an instance admin/root may initiate; target
eligibility (member + able to own) cannot be bypassed; exactly one owner survives
and is always protected; and transferring away genuinely unblocks deleting the
former owner.
"""

from __future__ import annotations

import uuid

from config import settings
from helpers import create_engagement

API = settings.API_PREFIX


async def _add(client, eid, user_id, role="member"):
    return await client.post(
        f"{API}/engagements/{eid}/members", json={"user_id": user_id, "role": role}
    )


async def _grant(client, eid, user_id):
    return await client.put(f"{API}/engagements/{eid}/members/{user_id}/manager")


async def _transfer(client, eid, new_owner_id):
    return await client.post(
        f"{API}/engagements/{eid}/transfer", json={"new_owner_id": new_owner_id}
    )


async def _members(client, eid):
    return (await client.get(f"{API}/engagements/{eid}/members")).json()


def _member(members, user_id):
    return next((m for m in members if m["user_id"] == user_id), None)


async def audit_rows(root, **params):
    r = await root.client.get(f"{API}/audit", params=params)
    assert r.status_code == 200, r.text
    return r.json()


# --- Who may initiate ------------------------------------------------------
async def test_owner_can_transfer_own_engagement(make_user):
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="lead")

    r = await _transfer(owner.client, eid, deputy.id)
    assert r.status_code == 200, r.text
    assert r.json()["created_by"] == deputy.id


async def test_admin_can_force_transfer_any_engagement(make_user):
    """Admin is not a member yet force-transfers — the left-owner unblock case."""
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    admin = await make_user(role="admin")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="lead")

    r = await _transfer(admin.client, eid, deputy.id)
    assert r.status_code == 200, r.text
    assert r.json()["created_by"] == deputy.id


async def test_root_can_force_transfer_any_engagement(make_user):
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    root = await make_user(role="root")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="lead")

    r = await _transfer(root.client, eid, deputy.id)
    assert r.status_code == 200, r.text
    assert r.json()["created_by"] == deputy.id


async def test_non_owner_manager_cannot_transfer_403(make_user):
    """A plain manager (not owner, not admin) is refused — 403, not a 404 leak."""
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    third = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="lead")
    await _grant(owner.client, eid, deputy.id)  # deputy manages, but does not own
    await _add(owner.client, eid, third.id, role="lead")

    r = await _transfer(deputy.client, eid, third.id)
    assert r.status_code == 403


async def test_non_member_cannot_transfer_404(make_user):
    """An outsider (non-member, non-admin) gets 404 — no existence leak."""
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    outsider = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="lead")

    r = await _transfer(outsider.client, eid, deputy.id)
    assert r.status_code == 404


# --- Target eligibility ----------------------------------------------------
async def test_transfer_to_consultant_member_rejected_422(make_user):
    owner = await make_user(role="lead")
    cons = await make_user(role="consultant")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, cons.id)  # a member, but cannot own

    r = await _transfer(owner.client, eid, cons.id)
    assert r.status_code == 422
    assert "consultant" in r.json()["detail"].lower()


async def test_transfer_to_non_member_rejected_422(make_user):
    owner = await make_user(role="lead")
    stranger = await make_user(role="lead")  # eligible role, but NOT a member
    eng = await create_engagement(owner.client)

    r = await _transfer(owner.client, eng["id"], stranger.id)
    assert r.status_code == 422
    assert "member" in r.json()["detail"].lower()


async def test_transfer_to_unknown_user_404(make_user):
    owner = await make_user(role="lead")
    eng = await create_engagement(owner.client)

    r = await _transfer(owner.client, eng["id"], str(uuid.uuid4()))
    assert r.status_code == 404


async def test_transfer_to_self_rejected_422(make_user):
    owner = await make_user(role="lead")
    eng = await create_engagement(owner.client)

    r = await _transfer(owner.client, eng["id"], owner.id)
    assert r.status_code == 422
    assert "already owns" in r.json()["detail"].lower()


# --- State changes & invariant ---------------------------------------------
async def test_state_after_transfer(make_user):
    """New owner: owner + lead + manager. Old owner: plain member, no manager."""
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="member")  # start as plain member

    assert (await _transfer(owner.client, eid, deputy.id)).status_code == 200

    members = await _members(deputy.client, eid)
    new = _member(members, deputy.id)
    old = _member(members, owner.id)
    # New owner elevated to lead + manager.
    assert new["role"] == "lead"
    assert new["is_manager"] is True
    # Old owner stays on the engagement but drops to a plain, non-managing member.
    assert old is not None
    assert old["role"] == "member"
    assert old["is_manager"] is False


async def test_new_owner_protected_old_owner_removable(make_user):
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="lead")

    assert (await _transfer(owner.client, eid, deputy.id)).status_code == 200

    # The new owner is now protected...
    r_protected = await deputy.client.delete(f"{API}/engagements/{eid}/members/{deputy.id}")
    assert r_protected.status_code == 409
    # ...and the former owner is now an ordinary, removable member.
    r_removable = await deputy.client.delete(f"{API}/engagements/{eid}/members/{owner.id}")
    assert r_removable.status_code == 204


async def test_old_owner_loses_management_rights(make_user):
    """After handing over, the former owner can no longer manage members."""
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    third = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="lead")

    assert (await _transfer(owner.client, eid, deputy.id)).status_code == 200

    # The old owner is now a plain member — adding a member is forbidden (403).
    r = await _add(owner.client, eid, third.id, role="lead")
    assert r.status_code == 403


async def test_exactly_one_owner_after_transfer(make_user):
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="lead")

    assert (await _transfer(owner.client, eid, deputy.id)).status_code == 200
    fetched = (await deputy.client.get(f"{API}/engagements/{eid}")).json()
    assert fetched["created_by"] == deputy.id  # single, moved owner


# --- Audit -----------------------------------------------------------------
async def test_transfer_recorded_in_audit(make_user):
    root = await make_user(role="root")
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="lead")

    assert (await _transfer(owner.client, eid, deputy.id)).status_code == 200

    rows = await audit_rows(root, event_type="ownership_transferred", actor_user_id=owner.id)
    mine = [r for r in rows if r["detail"] and r["detail"].get("engagement_id") == eid]
    assert mine, "ownership_transferred event not recorded"
    rec = mine[0]
    assert rec["target_user_id"] == deputy.id
    assert rec["outcome"] == "success"
    assert rec["detail"]["old_owner_email"] == owner.email
    assert rec["detail"]["new_owner_email"] == deputy.email


# --- End-to-end: transfer unblocks deletion --------------------------------
async def test_transfer_then_delete_former_owner_succeeds(make_user):
    """The headline flow: an owner blocks their own deletion (409); after
    transferring ownership away they own nothing and become deletable."""
    admin = await make_user(role="admin")
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    eid = eng["id"]
    await _add(owner.client, eid, deputy.id, role="lead")

    # Initially blocked — the owner owns one engagement.
    blocked = await admin.client.delete(f"{API}/users/{owner.id}")
    assert blocked.status_code == 409
    assert "1" in blocked.json()["detail"]

    # Admin force-transfers ownership to the deputy.
    assert (await _transfer(admin.client, eid, deputy.id)).status_code == 200

    # Now the former owner owns nothing and can be deleted.
    ok = await admin.client.delete(f"{API}/users/{owner.id}")
    assert ok.status_code == 204
