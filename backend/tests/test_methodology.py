"""Methodologies and test cases — the shared, instance-wide catalogue.

READS are open to any authenticated user (the bootstrap dropdown / catalogue
views need them). All MUTATIONS (create/update/delete on methodologies and test
cases, including chain-edge wiring via test-case create/patch) are gated to
root/admin (``is_instance_admin``) and audited — consistent with how instance
settings, the registration allowlist, and the audit log are gated.
"""

from __future__ import annotations

import uuid

import pytest

from config import settings
from helpers import create_methodology, create_test_case

API = settings.API_PREFIX
ZERO_UUID = "00000000-0000-0000-0000-000000000000"


# --- Reads: authenticated, open to every role ------------------------------
async def test_catalogue_requires_auth(client):
    assert (await client.get(f"{API}/methodologies")).status_code == 401
    assert (await client.get(f"{API}/test-cases")).status_code == 401


@pytest.mark.parametrize("role", ["consultant", "lead", "admin", "root"])
async def test_reads_open_to_all_roles(make_user, role):
    m = await create_methodology()  # seeded server-side (instance state)
    await create_test_case(methodology_id=m["id"], name="Readable")
    u = await make_user(role=role)
    assert (await u.client.get(f"{API}/methodologies")).status_code == 200
    assert (await u.client.get(f"{API}/methodologies/{m['id']}")).status_code == 200
    tcs = await u.client.get(f"{API}/test-cases", params={"methodology_id": m["id"]})
    assert tcs.status_code == 200 and {t["name"] for t in tcs.json()} == {"Readable"}


# --- ROOT CAN mutate (full CRUD over HTTP, incl. chain wiring) --------------
async def test_root_full_crud(make_user):
    u = await make_user(role="root")

    r = await u.client.post(
        f"{API}/methodologies",
        json={"name": f"WSTG-{uuid.uuid4().hex[:6]}", "version": "4.2"},
    )
    assert r.status_code == 201, r.text
    mid = r.json()["id"]

    assert (
        await u.client.patch(f"{API}/methodologies/{mid}", json={"description": "x"})
    ).status_code == 200

    t1 = await u.client.post(
        f"{API}/test-cases", json={"methodology_id": mid, "category": "c", "name": "SSRF"}
    )
    assert t1.status_code == 201, t1.text
    t2 = await u.client.post(
        f"{API}/test-cases",
        json={
            "methodology_id": mid,
            "category": "c",
            "name": "IMDS",
            "chained_test_case_ids": [t1.json()["id"]],
        },
    )
    assert t2.status_code == 201, t2.text
    assert [c["name"] for c in t2.json()["chained_test_cases"]] == ["SSRF"]

    # Rewire chains, then delete both — all root-gated writes succeed.
    assert (
        await u.client.patch(
            f"{API}/test-cases/{t2.json()['id']}", json={"chained_test_case_ids": []}
        )
    ).status_code == 200
    assert (await u.client.delete(f"{API}/test-cases/{t1.json()['id']}")).status_code == 204
    assert (await u.client.delete(f"{API}/methodologies/{mid}")).status_code == 204


# --- Everyone below root (incl. ADMIN) CANNOT mutate (403) on every route ---
@pytest.mark.parametrize("role", ["consultant", "lead", "admin"])
async def test_non_root_cannot_mutate_methodologies(make_user, role):
    m = await create_methodology()
    u = await make_user(role=role)
    assert (
        await u.client.post(f"{API}/methodologies", json={"name": "N", "version": "1"})
    ).status_code == 403
    assert (
        await u.client.patch(f"{API}/methodologies/{m['id']}", json={"description": "x"})
    ).status_code == 403
    assert (await u.client.delete(f"{API}/methodologies/{m['id']}")).status_code == 403


@pytest.mark.parametrize("role", ["consultant", "lead", "admin"])
async def test_non_root_cannot_mutate_test_cases(make_user, role):
    m = await create_methodology()
    tc = await create_test_case(methodology_id=m["id"], name="Existing")
    u = await make_user(role=role)

    # Create — including chain-edge wiring — is blocked.
    assert (
        await u.client.post(
            f"{API}/test-cases", json={"methodology_id": m["id"], "category": "c", "name": "Y"}
        )
    ).status_code == 403
    assert (
        await u.client.post(
            f"{API}/test-cases",
            json={
                "methodology_id": m["id"],
                "category": "c",
                "name": "Z",
                "chained_test_case_ids": [tc["id"]],
            },
        )
    ).status_code == 403
    # Update — including chain rewiring — is blocked.
    assert (
        await u.client.patch(f"{API}/test-cases/{tc['id']}", json={"name": "hacked"})
    ).status_code == 403
    assert (
        await u.client.patch(
            f"{API}/test-cases/{tc['id']}", json={"chained_test_case_ids": []}
        )
    ).status_code == 403
    # Delete is blocked.
    assert (await u.client.delete(f"{API}/test-cases/{tc['id']}")).status_code == 403


async def test_blocked_consultant_write_does_not_persist(make_user):
    """A refused consultant mutation leaves the shared catalogue untouched."""
    m = await create_methodology()
    tc = await create_test_case(methodology_id=m["id"], name="Original")
    cons = await make_user(role="consultant")

    await cons.client.patch(f"{API}/test-cases/{tc['id']}", json={"name": "hacked"})
    await cons.client.delete(f"{API}/test-cases/{tc['id']}")

    # Still present and unchanged (reads are open, so the consultant can confirm).
    got = await cons.client.get(f"{API}/test-cases/{tc['id']}")
    assert got.status_code == 200 and got.json()["name"] == "Original"


# --- Validation still applies AFTER authz passes ---------------------------
async def test_root_chained_id_must_exist(make_user):
    root = await make_user(role="root")
    m = await create_methodology()
    r = await root.client.post(
        f"{API}/test-cases",
        json={
            "methodology_id": m["id"],
            "category": "c",
            "name": "x",
            "chained_test_case_ids": [ZERO_UUID],
        },
    )
    assert r.status_code == 422  # authz passed; the bogus chain target is rejected


async def test_test_case_filtering_by_category(make_user):
    # Reads are open — any authenticated role can filter the catalogue.
    viewer = await make_user(role="consultant")
    m = await create_methodology()
    await create_test_case(methodology_id=m["id"], name="a", category="Injection")
    await create_test_case(methodology_id=m["id"], name="b", category="Cloud")
    by_cat = await viewer.client.get(
        f"{API}/test-cases", params={"methodology_id": m["id"], "category": "Cloud"}
    )
    assert {tc["name"] for tc in by_cat.json()} == {"b"}


# --- Mutations are audited -------------------------------------------------
async def test_catalogue_mutation_is_audited(make_user):
    root = await make_user(role="root")
    name = f"Audited-{uuid.uuid4().hex[:6]}"
    assert (
        await root.client.post(
            f"{API}/methodologies", json={"name": name, "version": "1.0"}
        )
    ).status_code == 201

    # Root reads the (root-only) audit log and finds the catalogue_changed event.
    entries = (
        await root.client.get(f"{API}/audit", params={"event_type": "catalogue_changed"})
    ).json()
    assert any(
        e["detail"]
        and e["detail"].get("resource") == "methodology"
        and e["detail"].get("action") == "create"
        and e["detail"].get("name") == name
        and e["actor_email"] == root.email
        for e in entries
    )
