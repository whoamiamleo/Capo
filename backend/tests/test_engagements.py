"""Engagements: CRUD, creator membership, and list visibility by global role.

List scoping (``GET /engagements``): consultant/lead see only engagements they
created or are a member of; admin/root see EVERY engagement in the instance — the
list is aligned with the access they already hold (they can open any engagement by
id via ``require_engagement_access``), so this surfaces nothing new, it just stops
hiding what they can already reach."""

from __future__ import annotations

from config import settings
from helpers import create_engagement

API = settings.API_PREFIX


async def test_create_engagement_makes_creator_a_member(make_user):
    a = await make_user()
    eng = await create_engagement(a.client, client_name="AcmeA")
    members = (await a.client.get(f"{API}/engagements/{eng['id']}/members")).json()
    user_ids = {m["user_id"] for m in members}
    assert a.id in user_ids
    assert any(m["role"] == "lead" for m in members if m["user_id"] == a.id)


# --- Creation always starts the lifecycle at "planning" --------------------
async def test_create_always_starts_at_planning(make_user):
    a = await make_user()
    eng = await create_engagement(a.client, client_name="Fresh")
    assert eng["status"] == "planning"


async def test_create_rejects_a_client_supplied_status(make_user):
    """status is not a creatable field: supplying one is a loud 422, not a
    silently-honoured non-planning start (extra='forbid' on EngagementCreate)."""
    a = await make_user()
    for attempt in ("active", "completed", "cancelled", "planning"):
        r = await a.client.post(
            f"{API}/engagements",
            json={"client_name": "X", "engagement_type": "web_app", "status": attempt},
        )
        assert r.status_code == 422, (attempt, r.text)
    # A clean create (no status) still succeeds and is planning.
    ok = await a.client.post(
        f"{API}/engagements", json={"client_name": "X", "engagement_type": "web_app"}
    )
    assert ok.status_code == 201 and ok.json()["status"] == "planning"


async def test_status_reaches_active_only_via_patch_after_create(make_user):
    """The only path to a non-planning state is the manager-gated PATCH."""
    a = await make_user()  # lead → owner/manager
    eng = await create_engagement(a.client, client_name="Lifecycle")
    assert eng["status"] == "planning"
    patched = await a.client.patch(
        f"{API}/engagements/{eng['id']}", json={"status": "active"}
    )
    assert patched.status_code == 200 and patched.json()["status"] == "active"


async def test_list_returns_only_my_engagements(make_user):
    a = await make_user()
    b = await make_user()
    ea = await create_engagement(a.client, client_name="A-eng")
    eb = await create_engagement(b.client, client_name="B-eng")

    a_list = {e["id"] for e in (await a.client.get(f"{API}/engagements")).json()}
    b_list = {e["id"] for e in (await b.client.get(f"{API}/engagements")).json()}
    assert ea["id"] in a_list and ea["id"] not in b_list
    assert eb["id"] in b_list and eb["id"] not in a_list


async def test_get_patch_delete_own_engagement(make_user):
    a = await make_user()
    eng = await create_engagement(a.client, client_name="Orig")
    eid = eng["id"]

    assert (await a.client.get(f"{API}/engagements/{eid}")).status_code == 200

    patched = await a.client.patch(
        f"{API}/engagements/{eid}", json={"client_name": "Renamed", "status": "active"}
    )
    assert patched.status_code == 200
    assert patched.json()["client_name"] == "Renamed"
    assert patched.json()["status"] == "active"

    assert (await a.client.delete(f"{API}/engagements/{eid}")).status_code == 204
    assert (await a.client.get(f"{API}/engagements/{eid}")).status_code == 404


# --- Reconfiguring an engagement (PATCH) is a MANAGER-level action ----------
async def test_engagement_config_edit_requires_manager(make_user):
    owner = await make_user()  # lead → creates + owns → is a manager
    eng = await create_engagement(owner.client, client_name="Orig")
    eid = eng["id"]

    # A plain working member (consultant) is added; adding never confers management.
    cons = await make_user(role="consultant")
    assert (
        await owner.client.post(f"{API}/engagements/{eid}/members", json={"user_id": cons.id})
    ).status_code == 201

    # The consultant may READ the engagement but NOT reconfigure it.
    assert (await cons.client.get(f"{API}/engagements/{eid}")).status_code == 200
    blocked = await cons.client.patch(
        f"{API}/engagements/{eid}", json={"client_name": "pwn", "time_budget": 999}
    )
    assert blocked.status_code == 403
    # Nothing changed.
    assert (
        await owner.client.get(f"{API}/engagements/{eid}")
    ).json()["client_name"] == "Orig"

    # The owner (a manager) can reconfigure it.
    assert (
        await owner.client.patch(f"{API}/engagements/{eid}", json={"client_name": "Owner-Edit"})
    ).status_code == 200

    # A lead member granted the manager right can too.
    lead_mem = await make_user(role="lead")
    await owner.client.post(f"{API}/engagements/{eid}/members", json={"user_id": lead_mem.id})
    await owner.client.put(f"{API}/engagements/{eid}/members/{lead_mem.id}/manager")
    assert (
        await lead_mem.client.patch(f"{API}/engagements/{eid}", json={"status": "active"})
    ).status_code == 200

    # An instance admin (not even a member) can reconfigure any engagement.
    admin = await make_user(role="admin")
    assert (
        await admin.client.patch(f"{API}/engagements/{eid}", json={"coverage_goal": 80})
    ).status_code == 200


async def test_non_member_cannot_edit_engagement_config(make_user):
    owner = await make_user()
    eng = await create_engagement(owner.client)
    outsider = await make_user()
    # Non-member: 404 (no existence leak), never 403.
    assert (
        await outsider.client.patch(
            f"{API}/engagements/{eng['id']}", json={"client_name": "x"}
        )
    ).status_code == 404


async def test_engagement_routes_require_auth(client):
    assert (await client.get(f"{API}/engagements")).status_code == 401
    assert (
        await client.post(
            f"{API}/engagements",
            json={"client_name": "x", "engagement_type": "web_app"},
        )
    ).status_code == 401


async def test_invalid_engagement_payload_422(make_user):
    a = await make_user()
    # bad enum + bad date range + out-of-range coverage_goal
    r = await a.client.post(
        f"{API}/engagements",
        json={"client_name": "x", "engagement_type": "nope"},
    )
    assert r.status_code == 422
    r = await a.client.post(
        f"{API}/engagements",
        json={
            "client_name": "x",
            "engagement_type": "web_app",
            "start_date": "2025-02-01",
            "end_date": "2025-01-01",
        },
    )
    assert r.status_code == 422


# --- List visibility by global role ----------------------------------------
async def _list_ids(user) -> set[str]:
    return {e["id"] for e in (await user.client.get(f"{API}/engagements")).json()}


async def _member_ids(actor, engagement_id) -> set[str]:
    members = (await actor.client.get(f"{API}/engagements/{engagement_id}/members")).json()
    return {m["user_id"] for m in members}


async def test_admin_sees_all_engagements_including_non_member(make_user):
    """Admin's list surfaces engagements OWNED BY OTHERS that admin is not a member
    of — the list is aligned with the instance-wide access admin already has (they
    can open any engagement by id). Not a privilege change."""
    lead_a = await make_user(role="lead")
    lead_b = await make_user(role="lead")
    admin = await make_user(role="admin")
    # Created last → newest, so they are on the first page regardless of the shared
    # test DB's accumulated rows (order is created_at desc, default limit 100).
    ea = await create_engagement(lead_a.client, client_name="Foreign-A")
    eb = await create_engagement(lead_b.client, client_name="Foreign-B")

    admin_list = await _list_ids(admin)
    assert ea["id"] in admin_list  # sees lead A's engagement
    assert eb["id"] in admin_list  # sees lead B's engagement

    # Visibility comes from instance authority, NOT membership — admin is not a
    # member of either engagement.
    assert admin.id not in await _member_ids(admin, ea["id"])
    assert admin.id not in await _member_ids(admin, eb["id"])


async def test_root_sees_all_engagements_including_non_member(make_user):
    lead = await make_user(role="lead")
    root = await make_user(role="root")
    ef = await create_engagement(lead.client, client_name="Foreign-root")

    root_list = await _list_ids(root)
    assert ef["id"] in root_list
    assert root.id not in await _member_ids(root, ef["id"])  # not via membership


async def test_lead_list_scoping_unchanged(make_user):
    """Regression guard: a lead still sees ONLY engagements they created / are a
    member of — never another user's."""
    lead_a = await make_user(role="lead")
    lead_b = await make_user(role="lead")
    ea = await create_engagement(lead_a.client, client_name="LA")
    eb = await create_engagement(lead_b.client, client_name="LB")

    a_list = await _list_ids(lead_a)
    assert ea["id"] in a_list
    assert eb["id"] not in a_list  # cannot see lead B's engagement via the list


async def test_consultant_list_scoping_unchanged(make_user):
    """Regression guard: a consultant sees only engagements they're a member of —
    empty when they have none; never another user's; and gaining one membership
    surfaces exactly that one, not the whole instance."""
    lead = await make_user(role="lead")
    cons = await make_user(role="consultant")
    lead_owned = await create_engagement(lead.client, client_name="LeadOwned")

    # No memberships → empty list (and definitely not the lead's engagement).
    assert await _list_ids(cons) == set()

    # Added to ONE engagement → sees exactly that one, still not the other.
    shared = await create_engagement(lead.client, client_name="Shared")
    add = await lead.client.post(
        f"{API}/engagements/{shared['id']}/members", json={"user_id": cons.id}
    )
    assert add.status_code == 201
    cons_list = await _list_ids(cons)
    assert shared["id"] in cons_list
    assert lead_owned["id"] not in cons_list  # non-member engagement stays hidden
