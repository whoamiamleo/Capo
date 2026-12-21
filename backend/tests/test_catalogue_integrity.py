"""Catalogue edits through the API keep the same integrity the seeder enforces:
duplicates are a clean 409, chain edges stay within one methodology and never
point at themselves, editing chains keeps the authored rationale of edges that
survive, and a test case that live coverage depends on cannot be deleted."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from config import settings
from database import AsyncSessionLocal
from helpers import (
    bootstrap,
    create_engagement,
    create_methodology,
    list_coverage,
    methodology_seed_payload,
    seed,
    edge,
)
from models.methodology import Methodology
from models.test_case import TestCase as CatalogueCase

API = settings.API_PREFIX


async def _seeded(chains=None):
    name = f"Int-{uuid.uuid4().hex[:8]}"
    async with AsyncSessionLocal() as db:
        await seed(db, methodology_seed_payload(name, chains=chains))
    async with AsyncSessionLocal() as db:
        m = await db.scalar(select(Methodology).where(Methodology.name == name))
        tcs = (await db.scalars(select(CatalogueCase).where(CatalogueCase.methodology_id == m.id))).all()
        return str(m.id), {t.external_id: str(t.id) for t in tcs}


# --- Duplicates are 409, never 500 ------------------------------------------
async def test_duplicate_methodology_create_is_409(make_user):
    root = await make_user(role="root")
    m = await create_methodology(version="9")
    r = await root.client.post(f"{API}/methodologies", json={"name": m["name"], "version": "9"})
    assert r.status_code == 409, r.text


async def test_methodology_rename_onto_existing_is_409(make_user):
    root = await make_user(role="root")
    a = await create_methodology(version="1")
    b = await create_methodology(version="1")
    r = await root.client.patch(f"{API}/methodologies/{b['id']}", json={"name": a["name"]})
    assert r.status_code == 409, r.text


async def test_duplicate_test_case_external_id_is_409(make_user):
    root = await make_user(role="root")
    mid, ids = await _seeded()
    r = await root.client.post(
        f"{API}/test-cases",
        json={"methodology_id": mid, "category": "A", "name": "Dup", "external_id": "T-01"},
    )
    assert r.status_code == 409, r.text


@pytest.mark.parametrize("field", ["name", "version"])
async def test_null_required_methodology_field_is_422(make_user, field):
    root = await make_user(role="root")
    m = await create_methodology()
    r = await root.client.patch(f"{API}/methodologies/{m['id']}", json={field: None})
    assert r.status_code == 422, r.text


@pytest.mark.parametrize(
    "field", ["name", "category", "base_priority", "compliance_mappings", "chained_test_case_ids"]
)
async def test_null_required_test_case_field_is_422(make_user, field):
    root = await make_user(role="root")
    mid, ids = await _seeded()
    r = await root.client.patch(f"{API}/test-cases/{ids['T-01']}", json={field: None})
    assert r.status_code == 422, r.text


# --- Chain edges ---------------------------------------------------------------
async def test_chain_edit_keeps_rationale_of_surviving_edges(make_user):
    root = await make_user(role="root")
    mid, ids = await _seeded(chains=[{"from": "T-01", "to": [edge("T-02", "alpha unlocks bravo")]}])
    r = await root.client.patch(
        f"{API}/test-cases/{ids['T-01']}",
        json={"chained_test_case_ids": [ids["T-02"], ids["T-03"]]},
    )
    assert r.status_code == 200, r.text
    by_id = {c["id"]: c for c in r.json()["chained_test_cases"]}
    assert by_id[ids["T-02"]]["rationale"] == "alpha unlocks bravo"
    assert by_id[ids["T-03"]]["rationale"] is None


async def test_unrelated_edit_keeps_chain_rationale(make_user):
    root = await make_user(role="root")
    mid, ids = await _seeded(chains=[{"from": "T-01", "to": [edge("T-02", "kept")]}])
    r = await root.client.patch(f"{API}/test-cases/{ids['T-01']}", json={"name": "Renamed"})
    assert r.status_code == 200, r.text
    assert r.json()["chained_test_cases"][0]["rationale"] == "kept"


async def test_chain_to_another_methodology_is_422(make_user):
    root = await make_user(role="root")
    mid, ids = await _seeded()
    _, other = await _seeded()
    r = await root.client.patch(
        f"{API}/test-cases/{ids['T-01']}", json={"chained_test_case_ids": [other["T-01"]]}
    )
    assert r.status_code == 422, r.text
    r = await root.client.post(
        f"{API}/test-cases",
        json={"methodology_id": mid, "category": "A", "name": "X",
              "chained_test_case_ids": [other["T-02"]]},
    )
    assert r.status_code == 422, r.text


async def test_chain_to_itself_is_422(make_user):
    root = await make_user(role="root")
    mid, ids = await _seeded()
    r = await root.client.patch(
        f"{API}/test-cases/{ids['T-01']}", json={"chained_test_case_ids": [ids["T-01"]]}
    )
    assert r.status_code == 422, r.text


# --- Deleting a test case live coverage depends on ---------------------------
async def test_delete_in_use_test_case_is_409_and_keeps_coverage(make_user):
    root = await make_user(role="root")
    lead = await make_user(role="lead")
    mid, ids = await _seeded()
    eng = await create_engagement(lead.client)
    await bootstrap(lead.client, eng["id"], mid)
    r = await root.client.delete(f"{API}/test-cases/{ids['T-01']}")
    assert r.status_code == 409, r.text
    assert len(await list_coverage(lead.client, eng["id"])) == 3


async def test_delete_unused_test_case_succeeds(make_user):
    root = await make_user(role="root")
    mid, ids = await _seeded()
    assert (await root.client.delete(f"{API}/test-cases/{ids['T-03']}")).status_code == 204
