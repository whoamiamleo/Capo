"""Root-only instance settings: the notes-policy enablement toggle.

Covers the authz boundary (only root may read/write the setting — server-side, at
the chokepoint) and that toggling flips enforcement everywhere while never
touching the append-only acknowledgment trail.
"""

from __future__ import annotations

import uuid

import pytest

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


async def _an_item(user) -> str:
    m = await create_methodology(user.client)
    await create_test_case(user.client, m["id"])
    eng = await create_engagement(user.client)
    await bootstrap(user.client, eng["id"], m["id"])
    return (await list_coverage(user.client, eng["id"]))[0]["id"]


async def _set_enabled(root, enabled: bool):
    # PUT is a full replacement — always include the allowlist (required in the
    # payload; may be empty, but here we keep a domain so the value is unambiguous).
    r = await root.client.put(
        f"{API}/settings",
        json={
            "notes_policy_enabled": enabled,
            "allowed_registration_domains": ["crew.internal"],
        },
    )
    assert r.status_code == 200, r.text
    return r


# --- Instance company name (live-editable in root Settings) ----------------
async def _set_company(root, company):
    return await root.client.put(f"{API}/settings/company", json={"company": company})


async def test_root_updates_company_persists_and_shows_in_header_source(
    make_user, reset_instance_config
):
    """Root sets the company from Settings; it persists (GET /settings) and is
    reflected wherever the header reads it (GET /instance)."""
    root = await make_user(role="root")
    r = await _set_company(root, "Acme Security")
    assert r.status_code == 200, r.text
    assert r.json()["company"] == "Acme Security"
    # Read back through the same settings surface…
    assert (await root.client.get(f"{API}/settings")).json()["company"] == "Acme Security"
    # …and through the public instance read that the app header uses.
    assert (await root.client.get(f"{API}/instance")).json()["company"] == "Acme Security"


async def test_company_update_trims_and_can_rename_live(make_user, reset_instance_config):
    root = await make_user(role="root")
    await _set_company(root, "First Name")
    r = await _set_company(root, "  Renamed Co  ")  # surrounding whitespace trimmed
    assert r.status_code == 200
    assert r.json()["company"] == "Renamed Co"
    assert (await root.client.get(f"{API}/instance")).json()["company"] == "Renamed Co"


@pytest.mark.parametrize("bad", ["", "   ", "\t\n", "x" * 256])
async def test_company_validation_rejects_bad_input(make_user, reset_instance_config, bad):
    root = await make_user(role="root")
    r = await _set_company(root, bad)
    assert r.status_code == 422, f"unexpectedly accepted {bad!r}: {r.status_code}"


async def test_company_update_requires_auth(client):
    assert (await client.put(f"{API}/settings/company", json={"company": "X"})).status_code == 401


@pytest.mark.parametrize("role", ["consultant", "lead", "admin"])
async def test_company_update_is_root_only(make_user, reset_instance_config, role):
    u = await make_user(role=role)
    r = await _set_company(u, "Sneaky Rename")
    assert r.status_code == 403
    # The non-root attempt did not land (nothing was written to the shared config).
    from services import instance_config

    from database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        assert await instance_config.get_company(db) != "Sneaky Rename"


async def test_cli_service_and_settings_company_are_consistent(
    make_user, reset_instance_config
):
    """The host CLI (`set-company`) and the Settings edit write the SAME config
    row through the SAME service — one source of truth."""
    from database import AsyncSessionLocal
    from services import instance_config

    root = await make_user(role="root")
    # CLI path (manage set-company calls this exact service): value shows in the UI.
    async with AsyncSessionLocal() as db:
        await instance_config.set_company(db, "Via CLI")
        await db.commit()
    assert (await root.client.get(f"{API}/settings")).json()["company"] == "Via CLI"

    # Settings edit path: a fresh CLI-style reader sees the same new value.
    await _set_company(root, "Via Settings")
    async with AsyncSessionLocal() as db:
        assert await instance_config.get_company(db) == "Via Settings"


# --- Authz: the settings surface is root-only ------------------------------
async def test_read_settings_requires_auth(client):
    assert (await client.get(f"{API}/settings")).status_code == 401


@pytest.mark.parametrize("role", ["consultant", "lead", "admin"])
async def test_non_root_cannot_read_settings(make_user, role, reset_instance_config):
    u = await make_user(role=role)
    assert (await u.client.get(f"{API}/settings")).status_code == 403


@pytest.mark.parametrize("role", ["consultant", "lead", "admin"])
async def test_non_root_cannot_write_settings(make_user, role, reset_instance_config):
    u = await make_user(role=role)
    r = await u.client.put(
        f"{API}/settings",
        json={
            "notes_policy_enabled": False,
            "allowed_registration_domains": ["crew.internal"],
        },
    )
    assert r.status_code == 403
    # The disable attempt did not land: the policy is still enforced for everyone.
    other = await make_user(role="lead")
    assert (await other.client.get(f"{API}/notes-policy")).json()["enabled"] is True


async def test_root_reads_and_writes_settings(make_user, reset_instance_config):
    root = await make_user(role="root")
    # Default on a fresh instance is enabled.
    assert (
        await root.client.get(f"{API}/settings")
    ).json()["notes_policy_enabled"] is True

    await _set_enabled(root, False)
    assert (
        await root.client.get(f"{API}/settings")
    ).json()["notes_policy_enabled"] is False


# --- Toggling flips enforcement (server-authoritative) ---------------------
async def test_disabling_lets_notes_through_without_ack(make_user, reset_instance_config):
    root = await make_user(role="root")
    await _set_enabled(root, False)

    a = await make_user(role="lead")  # no acknowledgment on record
    iid = await _an_item(a)
    assert (await a.client.get(f"{API}/notes-policy")).json()["enabled"] is False
    # Gate off: the write goes through — no reminder, no ack, no 403.
    r = await a.client.patch(f"{API}/coverage-items/{iid}", json={"notes": "free"})
    assert r.status_code == 200 and r.json()["notes"] == "free"


async def test_enabling_reapplies_gate_for_unacknowledged_user(
    make_user, reset_instance_config
):
    root = await make_user(role="root")
    await _set_enabled(root, False)
    await _set_enabled(root, True)  # off → on

    a = await make_user(role="lead")  # never acknowledged the current version
    iid = await _an_item(a)
    assert (await a.client.get(f"{API}/notes-policy")).json()["enabled"] is True
    # Gate is back: blocked until acknowledged, then allowed.
    assert (
        await a.client.patch(f"{API}/coverage-items/{iid}", json={"notes": "x"})
    ).status_code == 403
    await acknowledge_notes(a.client)
    assert (
        await a.client.patch(f"{API}/coverage-items/{iid}", json={"notes": "x"})
    ).status_code == 200


async def test_toggling_preserves_acknowledgment_records(
    db_session, make_user, reset_instance_config
):
    from sqlalchemy import func, select

    from models.notes_policy import NotesPolicyAcknowledgment

    root = await make_user(role="root")
    a = await make_user(role="lead")
    iid = await _an_item(a)

    # Acknowledge while enabled, then write.
    await acknowledge_notes(a.client)
    assert (
        await a.client.patch(f"{API}/coverage-items/{iid}", json={"notes": "ok"})
    ).status_code == 200

    # Disable then re-enable — the forensic trail must survive untouched.
    await _set_enabled(root, False)
    await _set_enabled(root, True)

    count = await db_session.scalar(
        select(func.count())
        .select_from(NotesPolicyAcknowledgment)
        .where(NotesPolicyAcknowledgment.user_id == uuid.UUID(a.id))
    )
    assert count == 1  # not deleted, not duplicated

    # A user with a valid acknowledgment is NOT forced to re-acknowledge.
    assert (await a.client.get(f"{API}/notes-policy")).json()["acknowledged"] is True
    assert (
        await a.client.patch(f"{API}/coverage-items/{iid}", json={"notes": "again"})
    ).status_code == 200
