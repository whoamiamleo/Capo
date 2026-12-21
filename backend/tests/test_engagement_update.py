"""PATCH /engagements/{id}: input that the database cannot hold is a clean 422,
never a 500, and the date range is validated against the stored values."""

from __future__ import annotations

import pytest

from config import settings
from helpers import create_engagement

API = settings.API_PREFIX


@pytest.mark.parametrize("field", ["client_name", "engagement_type", "scope", "status"])
async def test_null_for_a_required_field_is_422(make_user, field):
    owner = await make_user(role="lead")
    eng = await create_engagement(owner.client, client_name="Keep Co")
    r = await owner.client.patch(f"{API}/engagements/{eng['id']}", json={field: None})
    assert r.status_code == 422, r.text
    got = (await owner.client.get(f"{API}/engagements/{eng['id']}")).json()
    assert got["client_name"] == "Keep Co"
    assert got["engagement_type"] == eng["engagement_type"]


async def test_nullable_fields_can_be_cleared(make_user):
    owner = await make_user(role="lead")
    eng = await create_engagement(
        owner.client, start_date="2026-01-01", end_date="2026-02-01", time_budget=40
    )
    r = await owner.client.patch(
        f"{API}/engagements/{eng['id']}", json={"end_date": None, "time_budget": None}
    )
    assert r.status_code == 200, r.text
    assert r.json()["end_date"] is None and r.json()["time_budget"] is None


async def test_end_before_stored_start_is_422(make_user):
    owner = await make_user(role="lead")
    eng = await create_engagement(owner.client, start_date="2026-03-01")
    r = await owner.client.patch(f"{API}/engagements/{eng['id']}", json={"end_date": "2026-02-01"})
    assert r.status_code == 422, r.text
    got = (await owner.client.get(f"{API}/engagements/{eng['id']}")).json()
    assert got["end_date"] is None


async def test_start_after_stored_end_is_422(make_user):
    owner = await make_user(role="lead")
    eng = await create_engagement(owner.client, start_date="2026-01-01", end_date="2026-02-01")
    r = await owner.client.patch(
        f"{API}/engagements/{eng['id']}", json={"start_date": "2026-03-01"}
    )
    assert r.status_code == 422, r.text


async def test_end_before_start_in_same_request_is_422(make_user):
    owner = await make_user(role="lead")
    eng = await create_engagement(owner.client)
    r = await owner.client.patch(
        f"{API}/engagements/{eng['id']}",
        json={"start_date": "2026-03-01", "end_date": "2026-02-01"},
    )
    assert r.status_code == 422, r.text


async def test_valid_range_update_succeeds(make_user):
    owner = await make_user(role="lead")
    eng = await create_engagement(owner.client, start_date="2026-01-01", end_date="2026-02-01")
    r = await owner.client.patch(
        f"{API}/engagements/{eng['id']}",
        json={"start_date": "2026-01-15", "end_date": "2026-03-01", "client_name": "Renamed"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["client_name"] == "Renamed"
