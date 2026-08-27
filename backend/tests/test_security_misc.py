"""Miscellaneous hardening: body size, pagination, integer bounds, injection,
CORS guard."""

from __future__ import annotations

import uuid

import pytest

from config import settings

API = settings.API_PREFIX
PW = "correct-horse-battery-staple"


async def test_oversized_body_rejected(client):
    # Body-size middleware runs before routing, so an unauthenticated huge body
    # is rejected with 413 (not 401).
    big = "A" * (settings.MAX_REQUEST_BODY_BYTES + 1024)
    r = await client.post(
        f"{API}/auth/register",
        json={"name": big, "email": "x@example.com", "password": PW},
    )
    assert r.status_code == 413


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 10_000_000}, {"skip": -1}])
async def test_pagination_bounds_enforced(make_user, params):
    a = await make_user()
    r = await a.client.get(f"{API}/engagements", params=params)
    assert r.status_code == 422


async def test_integer_overflow_rejected(make_user):
    a = await make_user()
    r = await a.client.post(
        f"{API}/engagements",
        json={
            "client_name": "x",
            "engagement_type": "web_app",
            "time_budget": 9_000_000_000_000_000_000,
        },
    )
    assert r.status_code == 422


async def test_sql_injection_input_is_inert(make_user):
    a = await make_user()
    payload = "Acme' OR 1=1;-- DROP TABLE engagements"
    created = await a.client.post(
        f"{API}/engagements",
        json={"client_name": payload, "engagement_type": "web_app"},
    )
    assert created.status_code == 201
    # Stored verbatim as data, and the table still works afterwards.
    assert created.json()["client_name"] == payload
    again = await a.client.post(
        f"{API}/engagements",
        json={"client_name": "still-here", "engagement_type": "web_app"},
    )
    assert again.status_code == 201


def test_cors_wildcard_with_credentials_refused(monkeypatch):
    import main

    monkeypatch.setattr(settings, "BACKEND_CORS_ORIGINS", ["*"])
    with pytest.raises(RuntimeError):
        main.build_app()


async def test_unknown_route_404(client):
    assert (await client.get(f"{API}/does-not-exist-{uuid.uuid4().hex}")).status_code == 404
