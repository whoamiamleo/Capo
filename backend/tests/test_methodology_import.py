"""Root-only in-app methodology import (POST /methodologies/import).

Same validation + upsert as the CLI seeder (one code path). Root-only; malformed
uploads → 422; re-importing a live methodology requires an explicit confirm.
"""

from __future__ import annotations

import json

import pytest

from config import settings
from helpers import (
    edge,
    bootstrap,
    create_engagement,
    methodology_id_by_name,
    methodology_seed_payload,
    seed,
)

API = settings.API_PREFIX


async def _import(user, payload_or_bytes, *, confirm=None, filename="m.json"):
    if isinstance(payload_or_bytes, (bytes, bytearray)):
        body = bytes(payload_or_bytes)
    else:
        body = json.dumps(payload_or_bytes).encode()
    files = {"file": (filename, body, "application/json")}
    data = {"confirm": str(confirm).lower()} if confirm is not None else None
    return await user.client.post(f"{API}/methodologies/import", files=files, data=data)


def _name() -> str:
    import uuid

    return f"Imported-{uuid.uuid4().hex[:10]}"


# --- Happy path: created / updated / new version ---------------------------
async def test_root_imports_valid_methodology_created(make_user):
    root = await make_user(role="root")
    name = _name()
    r = await _import(root, methodology_seed_payload(name))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "created"
    assert body["name"] == name and body["version"] == "1.0"
    assert body["cases"] == 3 and body["chains"] == 1
    assert body["inserted"] == 3 and body["updated"] == 0
    assert body["in_use_engagements"] == 0

    # It is now in the catalogue (bootstrap dropdown source).
    a = await make_user()
    assert await methodology_id_by_name(a.client, name)


async def test_reimport_same_version_updates_not_duplicated(make_user):
    root = await make_user(role="root")
    a = await make_user()
    name = _name()
    await _import(root, methodology_seed_payload(name))
    r = await _import(root, methodology_seed_payload(name))  # again
    assert r.status_code == 200
    assert r.json()["status"] == "updated"
    assert r.json()["inserted"] == 0 and r.json()["updated"] == 3

    listing = (await a.client.get(f"{API}/methodologies", params={"limit": 500})).json()
    assert sum(1 for m in listing if m["name"] == name) == 1  # exactly one


async def test_new_version_creates_alongside(make_user):
    root = await make_user(role="root")
    a = await make_user()
    name = _name()
    assert (await _import(root, methodology_seed_payload(name, version="1.0"))).json()["status"] == "created"
    assert (await _import(root, methodology_seed_payload(name, version="2.0"))).json()["status"] == "created"
    listing = (await a.client.get(f"{API}/methodologies", params={"limit": 500})).json()
    versions = {m["version"] for m in listing if m["name"] == name}
    assert versions == {"1.0", "2.0"}


# --- Malformed input rejected (422) ----------------------------------------
async def test_malformed_json_rejected(make_user):
    root = await make_user(role="root")
    r = await _import(root, b"{ this is not json ")
    assert r.status_code == 422
    assert "not valid json" in r.json()["detail"].lower()


def _bad_payloads():
    dup = methodology_seed_payload(_name())
    dup["categories"][0]["test_cases"].append(
        {"id": "T-01", "order": 9, "name": "dup", "base_priority": "low"}
    )
    rel = methodology_seed_payload(_name())
    rel["categories"][0]["test_cases"][0]["reference_url"] = "/relative/path"
    comp = methodology_seed_payload(_name())
    comp["reference_base"] = "https://x.test/"  # removed composition field
    badchain = methodology_seed_payload(_name())
    badchain["chains"] = [{"from": "T-01", "to": [edge("T-404")]}]
    selfchain = methodology_seed_payload(_name())
    selfchain["chains"] = [{"from": "T-01", "to": [edge("T-01")]}]
    return {
        "duplicate id": dup,
        "relative reference_url": rel,
        "composition field": comp,
        "broken chain target": badchain,
        "self chain": selfchain,
    }


@pytest.mark.parametrize("label,payload", list(_bad_payloads().items()), ids=list(_bad_payloads()))
async def test_invalid_schema_rejected_with_clear_error(make_user, label, payload):
    root = await make_user(role="root")
    r = await _import(root, payload)
    assert r.status_code == 422, f"{label}: {r.status_code}"
    assert "invalid methodology file" in r.json()["detail"].lower()


# --- Root-only -------------------------------------------------------------
async def test_import_requires_auth(client):
    files = {"file": ("m.json", b"{}", "application/json")}
    assert (await client.post(f"{API}/methodologies/import", files=files)).status_code == 401


@pytest.mark.parametrize("role", ["consultant", "lead", "admin"])
async def test_non_root_cannot_import(make_user, role):
    """Even an instance admin cannot import — this writes the instance catalogue and
    is root-only (like settings / the audit log)."""
    u = await make_user(role=role)
    name = _name()
    r = await _import(u, methodology_seed_payload(name))
    assert r.status_code == 403
    # The blocked import created nothing.
    a = await make_user()
    listing = (await a.client.get(f"{API}/methodologies", params={"limit": 500})).json()
    assert not any(m["name"] == name for m in listing)


# --- In-use conflict: warn + require confirm before clobbering --------------
async def test_in_use_reimport_requires_confirm(make_user):
    root = await make_user(role="root")
    lead = await make_user()  # lead → can create + bootstrap an engagement
    name = _name()
    await _import(root, methodology_seed_payload(name))
    mid = await methodology_id_by_name(lead.client, name)

    # Bootstrap an engagement from it → it is now "in use".
    eng = await create_engagement(lead.client)
    await bootstrap(lead.client, eng["id"], mid)

    # Re-import WITHOUT confirm → 409 with the in-use preview (no clobber).
    r = await _import(root, methodology_seed_payload(name))
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["requires_confirmation"] is True
    assert detail["in_use_engagements"] == 1
    assert name in detail["message"]

    # Re-import WITH confirm → proceeds; reports the in-use engagement count.
    r2 = await _import(root, methodology_seed_payload(name), confirm=True)
    assert r2.status_code == 200, r2.text
    assert r2.json()["status"] == "updated"
    assert r2.json()["in_use_engagements"] == 1


async def test_new_methodology_imports_without_confirm_friction(make_user):
    """A brand-new (name, version) never triggers the confirm gate."""
    root = await make_user(role="root")
    r = await _import(root, methodology_seed_payload(_name()))  # no confirm arg
    assert r.status_code == 200 and r.json()["status"] == "created"


# --- Audited ---------------------------------------------------------------
async def test_import_is_audited(make_user):
    root = await make_user(role="root")
    name = _name()
    await _import(root, methodology_seed_payload(name))
    entries = (
        await root.client.get(f"{API}/audit", params={"event_type": "catalogue_changed"})
    ).json()
    assert any(
        e["detail"]
        and e["detail"].get("action") == "import"
        and e["detail"].get("resource") == "methodology"
        and e["detail"].get("name") == name
        and e["detail"].get("result") == "created"
        and e["actor_email"] == root.email
        for e in entries
    )


# --- One code path: import == CLI seed -------------------------------------
async def test_import_and_cli_seed_produce_identical_catalogue(make_user, db_session):
    root = await make_user(role="root")
    a = await make_user()

    http_name, cli_name = _name(), _name()
    r = await _import(root, methodology_seed_payload(http_name))
    assert r.status_code == 200
    await seed(db_session, methodology_seed_payload(cli_name))  # service/CLI path

    def norm(tcs):
        return sorted(
            (
                t["external_id"],
                t["name"],
                t["reference_url"],
                t["base_priority"],
                tuple(sorted(c["external_id"] for c in t["chained_test_cases"])),
            )
            for t in tcs
        )

    http_mid = await methodology_id_by_name(a.client, http_name)
    cli_mid = await methodology_id_by_name(a.client, cli_name)
    http_tcs = (await a.client.get(f"{API}/methodologies/{http_mid}")).json()["test_cases"]
    cli_tcs = (await a.client.get(f"{API}/methodologies/{cli_mid}")).json()["test_cases"]
    assert norm(http_tcs) == norm(cli_tcs)  # identical catalogue from one code path
