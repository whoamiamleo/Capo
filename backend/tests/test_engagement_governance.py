"""Engagement governance: who may change an engagement's shape and its managers,
and the audit trail those changes leave.

Settled design:
  * Creating or deleting a coverage item and bootstrapping are manager actions.
    A plain member (a consultant) still works the board: status, claim, notes,
    assign.
  * Only the owner or an instance admin/root may revoke a manager or remove a
    manager from the engagement. A non-owner manager cannot unseat another.
  * Member add and remove, manager grant and revoke, and engagement delete are
    all audited, with the engagement named in the record."""

from __future__ import annotations

from config import settings
from helpers import (
    bootstrap,
    create_engagement,
    create_methodology,
    create_test_case,
    list_coverage,
)

API = settings.API_PREFIX


async def _add(client, eid, user_id):
    return await client.post(f"{API}/engagements/{eid}/members", json={"user_id": user_id})


async def _grant(client, eid, user_id):
    return await client.put(f"{API}/engagements/{eid}/members/{user_id}/manager")


async def _revoke(client, eid, user_id):
    return await client.delete(f"{API}/engagements/{eid}/members/{user_id}/manager")


async def _remove(client, eid, user_id):
    return await client.delete(f"{API}/engagements/{eid}/members/{user_id}")


async def _board(owner, cons):
    """An engagement owned by ``owner`` with ``cons`` as a plain member."""
    m = await create_methodology()
    await create_test_case(methodology_id=m["id"], name="tc0", category="c0")
    await create_test_case(methodology_id=m["id"], name="tc1", category="c1")
    eng = await create_engagement(owner.client)
    await _add(owner.client, eng["id"], cons.id)
    return m, eng


async def _audit(root, event_type):
    r = await root.client.get(f"{API}/audit", params={"event_type": event_type})
    assert r.status_code == 200, r.text
    return r.json()


# --- Delete and bootstrap are manager actions ------------------------------
async def test_consultant_member_cannot_bootstrap(make_user):
    owner = await make_user(role="lead")
    cons = await make_user(role="consultant")
    m, eng = await _board(owner, cons)
    r = await cons.client.post(
        f"{API}/engagements/{eng['id']}/coverage/bootstrap",
        params={"methodology_id": m["id"]},
    )
    assert r.status_code == 403
    assert await list_coverage(owner.client, eng["id"]) == []


async def test_consultant_member_cannot_delete_coverage_item(make_user):
    owner = await make_user(role="lead")
    cons = await make_user(role="consultant")
    m, eng = await _board(owner, cons)
    await bootstrap(owner.client, eng["id"], m["id"])
    item = (await list_coverage(cons.client, eng["id"]))[0]

    r = await cons.client.delete(f"{API}/coverage-items/{item['id']}")
    assert r.status_code == 403
    assert len(await list_coverage(owner.client, eng["id"])) == 2


async def test_consultant_member_still_works_the_board(make_user):
    owner = await make_user(role="lead")
    cons = await make_user(role="consultant")
    m, eng = await _board(owner, cons)
    await bootstrap(owner.client, eng["id"], m["id"])
    item = (await list_coverage(cons.client, eng["id"]))[0]

    r = await cons.client.patch(
        f"{API}/coverage-items/{item['id']}",
        json={"status": "in_progress", "assigned_to": owner.id, "chaining_flag": True},
    )
    assert r.status_code == 200, r.text
    assert r.json()["assigned_to"] == owner.id


async def test_granted_manager_can_bootstrap_and_delete(make_user):
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    m, eng = await _board(owner, deputy)
    assert (await _grant(owner.client, eng["id"], deputy.id)).status_code == 200

    created = await bootstrap(deputy.client, eng["id"], m["id"])
    r = await deputy.client.delete(f"{API}/coverage-items/{created[0]['id']}")
    assert r.status_code == 204


async def test_admin_non_member_can_delete_coverage_item(make_user):
    owner = await make_user(role="lead")
    cons = await make_user(role="consultant")
    admin = await make_user(role="admin")
    m, eng = await _board(owner, cons)
    created = await bootstrap(owner.client, eng["id"], m["id"])
    assert (await admin.client.delete(f"{API}/coverage-items/{created[0]['id']}")).status_code == 204


async def test_outsider_delete_and_bootstrap_stay_404(make_user):
    owner = await make_user(role="lead")
    cons = await make_user(role="consultant")
    outsider = await make_user(role="lead")
    m, eng = await _board(owner, cons)
    created = await bootstrap(owner.client, eng["id"], m["id"])

    assert (await outsider.client.delete(f"{API}/coverage-items/{created[0]['id']}")).status_code == 404
    r = await outsider.client.post(
        f"{API}/engagements/{eng['id']}/coverage/bootstrap",
        params={"methodology_id": m["id"]},
    )
    assert r.status_code == 404


async def test_consultant_member_cannot_create_coverage_item(make_user):
    owner = await make_user(role="lead")
    cons = await make_user(role="consultant")
    m, eng = await _board(owner, cons)
    tc = await create_test_case(methodology_id=m["id"], name="extra", category="c9")

    r = await cons.client.post(
        f"{API}/coverage-items", json={"engagement_id": eng["id"], "test_case_id": tc["id"]}
    )
    assert r.status_code == 403
    assert await list_coverage(owner.client, eng["id"]) == []


async def test_consultant_create_on_covered_test_case_is_403_not_409(make_user):
    """The manager check runs before the duplicate check."""
    owner = await make_user(role="lead")
    cons = await make_user(role="consultant")
    m, eng = await _board(owner, cons)
    created = await bootstrap(owner.client, eng["id"], m["id"])

    r = await cons.client.post(
        f"{API}/coverage-items",
        json={"engagement_id": eng["id"], "test_case_id": created[0]["test_case_id"]},
    )
    assert r.status_code == 403


async def test_granted_manager_can_create_coverage_item(make_user):
    owner = await make_user(role="lead")
    deputy = await make_user(role="lead")
    m, eng = await _board(owner, deputy)
    await _grant(owner.client, eng["id"], deputy.id)
    tc = await create_test_case(methodology_id=m["id"], name="extra", category="c9")

    r = await deputy.client.post(
        f"{API}/coverage-items", json={"engagement_id": eng["id"], "test_case_id": tc["id"]}
    )
    assert r.status_code == 201, r.text


async def test_outsider_create_coverage_item_stays_404(make_user):
    owner = await make_user(role="lead")
    cons = await make_user(role="consultant")
    outsider = await make_user(role="lead")
    m, eng = await _board(owner, cons)
    tc = await create_test_case(methodology_id=m["id"], name="extra", category="c9")

    r = await outsider.client.post(
        f"{API}/coverage-items", json={"engagement_id": eng["id"], "test_case_id": tc["id"]}
    )
    assert r.status_code == 404


# --- Only the owner or an admin may unseat a manager -----------------------
async def _two_managers(make_user):
    owner = await make_user(role="lead")
    a = await make_user(role="lead")
    b = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    for u in (a, b):
        await _add(owner.client, eng["id"], u.id)
        assert (await _grant(owner.client, eng["id"], u.id)).status_code == 200
    return owner, a, b, eng["id"]


async def test_non_owner_manager_cannot_revoke_another_manager(make_user):
    _, a, b, eid = await _two_managers(make_user)
    assert (await _revoke(a.client, eid, b.id)).status_code == 403
    members = (await a.client.get(f"{API}/engagements/{eid}/members")).json()
    assert next(m for m in members if m["user_id"] == b.id)["is_manager"] is True


async def test_non_owner_manager_cannot_remove_another_manager(make_user):
    _, a, b, eid = await _two_managers(make_user)
    assert (await _remove(a.client, eid, b.id)).status_code == 403
    members = (await a.client.get(f"{API}/engagements/{eid}/members")).json()
    assert any(m["user_id"] == b.id for m in members)


async def test_non_owner_manager_can_still_remove_plain_member(make_user):
    owner, a, _, eid = await _two_managers(make_user)
    cons = await make_user(role="consultant")
    await _add(owner.client, eid, cons.id)
    assert (await _remove(a.client, eid, cons.id)).status_code == 204


async def test_owner_can_revoke_and_remove_a_manager(make_user):
    owner, a, b, eid = await _two_managers(make_user)
    assert (await _revoke(owner.client, eid, a.id)).status_code == 200
    assert (await _remove(owner.client, eid, b.id)).status_code == 204


async def test_admin_can_revoke_and_remove_a_manager(make_user):
    _, a, b, eid = await _two_managers(make_user)
    admin = await make_user(role="admin")
    assert (await _revoke(admin.client, eid, a.id)).status_code == 200
    assert (await _remove(admin.client, eid, b.id)).status_code == 204


# --- Membership changes and engagement delete are audited -------------------
async def test_membership_changes_are_audited(make_user):
    root = await make_user(role="root")
    owner = await make_user(role="lead")
    lead = await make_user(role="lead")
    eng = await create_engagement(owner.client, client_name="Audited Co")
    eid = eng["id"]

    await _add(owner.client, eid, lead.id)
    await _grant(owner.client, eid, lead.id)
    await _revoke(owner.client, eid, lead.id)
    await _remove(owner.client, eid, lead.id)

    for event in ("member_added", "manager_granted", "manager_revoked", "member_removed"):
        rows = [
            r
            for r in await _audit(root, event)
            if (r["detail"] or {}).get("engagement_id") == eid
        ]
        assert len(rows) == 1, event
        row = rows[0]
        assert row["actor_user_id"] == owner.id
        assert row["target_user_id"] == lead.id
        assert row["target_email"] == lead.email
        assert row["outcome"] == "success"
        assert row["detail"]["client_name"] == "Audited Co"


async def test_refused_membership_change_is_not_audited_as_success(make_user):
    root = await make_user(role="root")
    _, a, b, eid = await _two_managers(make_user)
    await _revoke(a.client, eid, b.id)  # refused, 403
    rows = [
        r
        for r in await _audit(root, "manager_revoked")
        if (r["detail"] or {}).get("engagement_id") == eid
    ]
    assert rows == []


async def test_engagement_delete_is_audited(make_user):
    root = await make_user(role="root")
    owner = await make_user(role="lead")
    eng = await create_engagement(owner.client, client_name="Gone Co")
    assert (await owner.client.delete(f"{API}/engagements/{eng['id']}")).status_code == 204

    rows = [
        r
        for r in await _audit(root, "engagement_deleted")
        if (r["detail"] or {}).get("engagement_id") == eng["id"]
    ]
    assert len(rows) == 1
    assert rows[0]["actor_user_id"] == owner.id
    assert rows[0]["detail"]["client_name"] == "Gone Co"
    assert rows[0]["outcome"] == "success"


# --- A lead without the manager right is a plain member ----------------------
# The rights follow the per-engagement manager flag, not the global role, so a
# lead who was only added (never granted) has a consultant's powers here.
async def test_plain_lead_member_cannot_change_the_engagement_shape(make_user):
    owner = await make_user(role="lead")
    lead = await make_user(role="lead")
    m, eng = await _board(owner, lead)
    eid = eng["id"]

    r = await lead.client.post(
        f"{API}/engagements/{eid}/coverage/bootstrap", params={"methodology_id": m["id"]}
    )
    assert r.status_code == 403
    assert await list_coverage(owner.client, eid) == []

    tc = await create_test_case(methodology_id=m["id"], name="extra", category="c9")
    r = await lead.client.post(
        f"{API}/coverage-items", json={"engagement_id": eid, "test_case_id": tc["id"]}
    )
    assert r.status_code == 403

    await bootstrap(owner.client, eid, m["id"])
    item = (await list_coverage(lead.client, eid))[0]
    assert (await lead.client.delete(f"{API}/coverage-items/{item['id']}")).status_code == 403
    # tc0, tc1 and "extra": the refused delete removed nothing.
    assert len(await list_coverage(owner.client, eid)) == 3


async def test_plain_lead_member_cannot_manage_membership(make_user):
    owner = await make_user(role="lead")
    lead = await make_user(role="lead")
    other = await make_user(role="consultant")
    _, eng = await _board(owner, lead)
    eid = eng["id"]

    assert (await _add(lead.client, eid, other.id)).status_code == 403
    await _add(owner.client, eid, other.id)
    assert (await _grant(lead.client, eid, other.id)).status_code == 403
    assert (await _grant(lead.client, eid, lead.id)).status_code == 403
    assert (await _remove(lead.client, eid, other.id)).status_code == 403

    members = (await owner.client.get(f"{API}/engagements/{eid}/members")).json()
    by_id = {m["user_id"]: m for m in members}
    assert other.id in by_id and by_id[other.id]["is_manager"] is False
    assert by_id[lead.id]["is_manager"] is False
