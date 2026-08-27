"""Coverage items: bootstrap, lifecycle, summary math, links, assignment."""

from __future__ import annotations

from config import settings
from helpers import (
    acknowledge_notes,
    bootstrap,
    create_engagement,
    create_methodology,
    create_test_case,
    list_coverage,
)

API = settings.API_PREFIX


async def _engagement_with_coverage(user, n_test_cases=2):
    m = await create_methodology(user.client)
    for i in range(n_test_cases):
        await create_test_case(user.client, m["id"], name=f"tc{i}", category=f"c{i}")
    eng = await create_engagement(user.client)
    await bootstrap(user.client, eng["id"], m["id"])
    return m, eng


async def test_bootstrap_creates_one_item_per_test_case(make_user):
    a = await make_user()
    _, eng = await _engagement_with_coverage(a, n_test_cases=3)
    items = await list_coverage(a.client, eng["id"])
    assert len(items) == 3
    assert all(it["status"] == "not_started" for it in items)


async def test_list_requires_engagement_id(make_user):
    a = await make_user()
    r = await a.client.get(f"{API}/coverage-items")
    assert r.status_code == 422  # missing required query param


async def test_summary_completion_math(make_user):
    a = await make_user()
    _, eng = await _engagement_with_coverage(a, n_test_cases=2)
    items = await list_coverage(a.client, eng["id"])

    summary = (await a.client.get(f"{API}/engagements/{eng['id']}/coverage-summary")).json()
    assert summary["total"] == 2
    assert summary["completion_percent"] == 0.0

    await a.client.patch(f"{API}/coverage-items/{items[0]['id']}", json={"status": "completed"})
    s = (await a.client.get(f"{API}/engagements/{eng['id']}/coverage-summary")).json()
    assert s["completion_percent"] == 50.0

    # not_applicable is excluded from the denominator -> remaining item complete = 100%.
    await a.client.patch(
        f"{API}/coverage-items/{items[1]['id']}", json={"status": "not_applicable"}
    )
    s = (await a.client.get(f"{API}/engagements/{eng['id']}/coverage-summary")).json()
    assert s["completion_percent"] == 100.0


async def test_create_get_delete_coverage_item(make_user):
    a = await make_user()
    m = await create_methodology(a.client)
    tc = await create_test_case(a.client, m["id"])
    eng = await create_engagement(a.client)

    created = await a.client.post(
        f"{API}/coverage-items",
        json={"engagement_id": eng["id"], "test_case_id": tc["id"]},
    )
    assert created.status_code == 201
    cid = created.json()["id"]

    assert (await a.client.get(f"{API}/coverage-items/{cid}")).status_code == 200
    assert (await a.client.delete(f"{API}/coverage-items/{cid}")).status_code == 204
    assert (await a.client.get(f"{API}/coverage-items/{cid}")).status_code == 404


async def test_duplicate_coverage_item_conflict(make_user):
    a = await make_user()
    m = await create_methodology(a.client)
    tc = await create_test_case(a.client, m["id"])
    eng = await create_engagement(a.client)
    body = {"engagement_id": eng["id"], "test_case_id": tc["id"]}
    assert (await a.client.post(f"{API}/coverage-items", json=body)).status_code == 201
    assert (await a.client.post(f"{API}/coverage-items", json=body)).status_code == 409


async def test_cross_engagement_link_rejected(make_user):
    a = await make_user()
    m = await create_methodology(a.client)
    await create_test_case(a.client, m["id"], name="t0", category="c0")
    await create_test_case(a.client, m["id"], name="t1", category="c1")
    e1 = await create_engagement(a.client, client_name="E1")
    e2 = await create_engagement(a.client, client_name="E2")
    await bootstrap(a.client, e1["id"], m["id"])
    await bootstrap(a.client, e2["id"], m["id"])
    i1 = (await list_coverage(a.client, e1["id"]))
    i2 = (await list_coverage(a.client, e2["id"]))

    # Linking across engagements is rejected...
    bad = await a.client.patch(
        f"{API}/coverage-items/{i1[0]['id']}",
        json={"linked_coverage_item_ids": [i2[0]["id"]]},
    )
    assert bad.status_code == 422
    # ...but within the same engagement it works.
    good = await a.client.patch(
        f"{API}/coverage-items/{i1[0]['id']}",
        json={"linked_coverage_item_ids": [i1[1]["id"]]},
    )
    assert good.status_code == 200
    assert {c["id"] for c in good.json()["linked_coverage_items"]} == {i1[1]["id"]}


async def test_self_link_rejected(make_user):
    a = await make_user()
    _, eng = await _engagement_with_coverage(a, n_test_cases=1)
    item = (await list_coverage(a.client, eng["id"]))[0]
    r = await a.client.patch(
        f"{API}/coverage-items/{item['id']}",
        json={"linked_coverage_item_ids": [item["id"]]},
    )
    assert r.status_code == 422


async def test_assigned_to_must_be_member(make_user):
    a = await make_user()
    b = await make_user()
    _, eng = await _engagement_with_coverage(a, n_test_cases=1)
    item = (await list_coverage(a.client, eng["id"]))[0]

    # B is not a member -> assignment rejected.
    r = await a.client.patch(
        f"{API}/coverage-items/{item['id']}", json={"assigned_to": b.id}
    )
    assert r.status_code == 422

    # Add B, then assignment is allowed.
    await a.client.post(f"{API}/engagements/{eng['id']}/members", json={"user_id": b.id})
    r = await a.client.patch(
        f"{API}/coverage-items/{item['id']}", json={"assigned_to": b.id}
    )
    assert r.status_code == 200
    assert r.json()["assigned_to"] == b.id


async def test_notes_round_trip(make_user):
    """Notes are first-class and persist across requests (survives evidence removal)."""
    a = await make_user()
    await acknowledge_notes(a.client)
    _, eng = await _engagement_with_coverage(a, n_test_cases=1)
    item = (await list_coverage(a.client, eng["id"]))[0]

    note = "Confirmed IDOR on /api/orders/{id}; see notes."
    r = await a.client.patch(
        f"{API}/coverage-items/{item['id']}",
        json={"status": "completed", "notes": note},
    )
    assert r.status_code == 200
    assert r.json()["notes"] == note

    # Persisted on re-fetch.
    fetched = await a.client.get(f"{API}/coverage-items/{item['id']}")
    assert fetched.json()["notes"] == note


async def test_evidence_field_is_gone(make_user):
    """The removed evidence feature must not linger in the API surface."""
    a = await make_user()
    await acknowledge_notes(a.client)
    _, eng = await _engagement_with_coverage(a, n_test_cases=1)
    item = (await list_coverage(a.client, eng["id"]))[0]

    # No evidence field on responses.
    assert "evidence" not in item

    # Extra/unknown fields are ignored by Pydantic (forbid not set), so sending
    # evidence simply has no effect — there is no evidence handling left.
    r = await a.client.patch(
        f"{API}/coverage-items/{item['id']}",
        json={"notes": "n", "evidence": [{"type": "url", "value": "x"}]},
    )
    assert r.status_code == 200
    assert "evidence" not in r.json()
