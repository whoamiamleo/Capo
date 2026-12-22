"""Input the API must refuse cleanly, and races it must answer cleanly.

Every case here used to reach the database and come back as a 500: an explicit
null for a NOT NULL column, a NUL character, an integer past the column's range,
a pathological import file, or two requests racing to create the same row.
Each now gets a 4xx, or succeeds once. Oversized notes and scope are refused,
and names cannot carry control or bidirectional-override characters.
"""

from __future__ import annotations

import asyncio
import json
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from config import settings
from database import AsyncSessionLocal
from helpers import (
    acknowledge_notes,
    bootstrap,
    create_engagement,
    create_methodology,
    create_test_case,
    list_coverage,
    methodology_seed_payload,
)
from main import app

API = settings.API_PREFIX


def _twin(user):
    """A second client with the same session, so two requests run at once."""
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver", cookies=user.client.cookies
    )


async def _item(owner):
    m = await create_methodology()
    await create_test_case(methodology_id=m["id"], name="tc", category="c")
    eng = await create_engagement(owner.client)
    await bootstrap(owner.client, eng["id"], m["id"])
    return eng, (await list_coverage(owner.client, eng["id"]))[0]


# --- Nulls -----------------------------------------------------------------
async def test_explicit_nulls_for_required_fields_are_422(make_user):
    owner = await make_user("lead")
    _, item = await _item(owner)
    for body in ({"status": None}, {"chaining_flag": None}):
        r = await owner.client.patch(f"{API}/coverage-items/{item['id']}", json=body)
        assert r.status_code == 422, (body, r.status_code)
    r = await owner.client.patch(f"{API}/users/me", json={"name": None})
    assert r.status_code == 422


# --- Sizes -----------------------------------------------------------------
async def test_oversized_notes_and_scope_are_refused(make_user):
    owner = await make_user("lead")
    await acknowledge_notes(owner.client)
    eng, item = await _item(owner)
    r = await owner.client.patch(f"{API}/coverage-items/{item['id']}", json={"notes": "x" * 50_001})
    assert r.status_code == 422
    r = await owner.client.patch(f"{API}/coverage-items/{item['id']}", json={"notes": "x" * 50_000})
    assert r.status_code == 200

    r = await owner.client.patch(f"{API}/engagements/{eng['id']}", json={"scope": ["a" * 2_001]})
    assert r.status_code == 422
    r = await owner.client.patch(f"{API}/engagements/{eng['id']}", json={"scope": ["s"] * 501})
    assert r.status_code == 422
    r = await owner.client.post(
        f"{API}/engagements", json={"client_name": "C", "engagement_type": "api", "scope": ["s"] * 501}
    )
    assert r.status_code == 422


async def test_out_of_range_integers_are_422(make_user):
    owner = await make_user("lead")
    root = await make_user("root")
    m = await create_methodology()
    big = 10**20
    for path in ("/engagements", "/methodologies", "/audit"):
        client = root.client if path == "/audit" else owner.client
        r = await client.get(f"{API}{path}", params={"skip": big})
        assert r.status_code == 422, (path, r.status_code)
    eng = await create_engagement(owner.client)
    r = await owner.client.get(f"{API}/coverage-items", params={"engagement_id": eng["id"], "skip": big})
    assert r.status_code == 422
    r = await owner.client.get(f"{API}/test-cases", params={"methodology_id": m["id"], "skip": big})
    assert r.status_code == 422

    r = await root.client.post(
        f"{API}/test-cases",
        json={"methodology_id": m["id"], "category": "c", "name": "n", "order_index": 2**31},
    )
    assert r.status_code == 422


# --- Characters ------------------------------------------------------------
async def test_nul_characters_are_422_not_500(make_user):
    owner = await make_user("lead")
    await acknowledge_notes(owner.client)
    eng, item = await _item(owner)
    r = await owner.client.patch(f"{API}/users/me", json={"name": "a\x00b"})
    assert r.status_code == 422
    r = await owner.client.patch(f"{API}/coverage-items/{item['id']}", json={"notes": "a\x00b"})
    assert r.status_code == 422
    r = await owner.client.patch(f"{API}/engagements/{eng['id']}", json={"client_name": "a\x00b"})
    assert r.status_code == 422
    r = await owner.client.patch(f"{API}/engagements/{eng['id']}", json={"scope": ["a\x00b"]})
    assert r.status_code == 422


@pytest.mark.parametrize("name", ["Mallory\u202egnp.exe", "a\x07b", "line\nbreak", "zero\u200bwidth"])
async def test_names_refuse_control_and_bidi_characters(make_user, name):
    owner = await make_user("lead")
    r = await owner.client.patch(f"{API}/users/me", json={"name": name})
    assert r.status_code == 422
    r = await owner.client.post(f"{API}/engagements", json={"client_name": name, "engagement_type": "api"})
    assert r.status_code == 422


async def test_names_are_trimmed(make_user):
    owner = await make_user("lead")
    r = await owner.client.patch(f"{API}/users/me", json={"name": "  Ada Lovelace  "})
    assert r.status_code == 200 and r.json()["name"] == "Ada Lovelace"
    r = await owner.client.patch(f"{API}/users/me", json={"name": "   "})
    assert r.status_code == 422


# --- Import files ----------------------------------------------------------
async def _import(root, raw: bytes):
    return await root.client.post(
        f"{API}/methodologies/import", files={"file": ("m.json", raw, "application/json")}
    )


async def test_pathological_import_files_are_422(make_user):
    root = await make_user("root")
    deep = b"[" * 100_000 + b"]" * 100_000
    assert (await _import(root, deep)).status_code == 422
    huge_int = b'{"name": ' + b"9" * 10_000 + b"}"
    assert (await _import(root, huge_int)).status_code == 422
    payload = methodology_seed_payload(f"M{uuid.uuid4().hex[:6]}")
    payload["categories"][0]["test_cases"][0]["order"] = 2**31
    assert (await _import(root, json.dumps(payload).encode())).status_code == 422


# --- Races -----------------------------------------------------------------
async def test_concurrent_imports_of_one_new_methodology_never_500(make_user):
    root = await make_user("root")
    raw = json.dumps(methodology_seed_payload(f"M{uuid.uuid4().hex[:6]}")).encode()

    async def once():
        async with _twin(root) as c:
            r = await c.post(f"{API}/methodologies/import", files={"file": ("m.json", raw, "application/json")})
            return r.status_code

    codes = await asyncio.gather(*(once() for _ in range(4)))
    assert 500 not in codes and (200 in codes or 201 in codes), codes


async def test_concurrent_notes_acknowledgments_never_500(make_user):
    user = await make_user("consultant")

    async def once():
        async with _twin(user) as c:
            return (await c.post(f"{API}/notes-policy/acknowledge")).status_code

    codes = await asyncio.gather(*(once() for _ in range(6)))
    assert set(codes) <= {200, 201}, codes


async def test_concurrent_allowlist_adds_are_all_kept(make_user, reset_instance_config):
    root = await make_user("root")
    domains = [f"d{i}-{uuid.uuid4().hex[:6]}.example.com" for i in range(5)]

    async def add(d):
        async with _twin(root) as c:
            return (await c.post(f"{API}/settings/registration-domains", json={"domain": d})).status_code

    codes = await asyncio.gather(*(add(d) for d in domains))
    assert 500 not in codes, codes
    listed = (await root.client.get(f"{API}/settings")).json()["allowed_registration_domains"]
    assert set(domains) <= set(listed), (codes, listed)


async def test_concurrent_company_writes_on_a_fresh_instance_never_500(make_user, reset_instance_config):
    root = await make_user("root")

    async def put(i):
        async with _twin(root) as c:
            return (await c.put(f"{API}/settings/company", json={"company": f"Co {i}"})).status_code

    codes = await asyncio.gather(*(put(i) for i in range(5)))
    assert set(codes) == {200}, codes


async def test_delete_racing_bootstrap_never_500(make_user):
    for _ in range(4):
        owner = await make_user("lead")
        m = await create_methodology()
        for i in range(30):
            await create_test_case(methodology_id=m["id"], name=f"tc{i}", category="c")
        eng = await create_engagement(owner.client)
        async with _twin(owner) as a, _twin(owner) as b:
            boot, gone = await asyncio.gather(
                a.post(f"{API}/engagements/{eng['id']}/coverage/bootstrap", params={"methodology_id": m["id"]}),
                b.delete(f"{API}/engagements/{eng['id']}"),
            )
        assert boot.status_code in (201, 404), boot.status_code
        assert gone.status_code == 204


# --- Database backstops ------------------------------------------------------
async def test_database_refuses_inverted_dates_and_a_second_root(make_user):
    owner = await make_user("lead")
    await make_user("root")
    eng = await create_engagement(owner.client)
    async with AsyncSessionLocal() as s:
        with pytest.raises(IntegrityError):
            await s.execute(
                text("UPDATE engagements SET start_date='2026-02-01', end_date='2026-01-01' WHERE id=:i"),
                {"i": eng["id"]},
            )
    async with AsyncSessionLocal() as s:
        with pytest.raises(IntegrityError):
            await s.execute(text("UPDATE users SET role='root' WHERE id=:i"), {"i": owner.id})


async def test_database_refuses_oversized_notes(make_user):
    owner = await make_user("lead")
    _, item = await _item(owner)
    async with AsyncSessionLocal() as s:
        with pytest.raises(IntegrityError):
            await s.execute(
                text("UPDATE coverage_items SET notes=repeat('x', 50001) WHERE id=:i"), {"i": item["id"]}
            )


# --- Integrity errors are not all duplicates --------------------------------
async def test_a_missing_reference_is_not_reported_as_a_duplicate(make_user):
    root = await make_user("root")
    r = await root.client.post(
        f"{API}/test-cases", json={"methodology_id": str(uuid.uuid4()), "category": "c", "name": "n"}
    )
    assert r.status_code in (404, 422), r.text
    assert "already" not in r.text


# --- Root-only free text and audit accuracy ----------------------------------
async def test_nul_in_any_other_text_field_is_422(make_user):
    root = await make_user("root")
    m = await create_methodology()
    r = await root.client.post(
        f"{API}/test-cases",
        json={"methodology_id": m["id"], "category": "c", "name": "n", "description": "a\x00b"},
    )
    assert r.status_code == 422, r.status_code


async def _audit_details(event: str) -> list[dict]:
    from sqlalchemy import select

    from models.audit import AuditLogEntry

    async with AsyncSessionLocal() as s:
        rows = await s.execute(
            select(AuditLogEntry).where(AuditLogEntry.event_type == event).order_by(AuditLogEntry.created_at)
        )
        return [r for r in rows.scalars().all()]


async def test_allowlist_audit_records_the_normalized_value(make_user, reset_instance_config):
    root = await make_user("root")
    label = f"b\u00fccher{uuid.uuid4().hex[:6]}.example"
    r = await root.client.post(f"{API}/settings/registration-domains", json={"domain": f"  {label.upper()} "})
    assert r.status_code == 200, r.text
    stored = [d for d in r.json()["allowed_registration_domains"] if d.startswith("xn--")]
    assert stored, r.json()
    details = [row.detail for row in await _audit_details("settings_changed")]
    assert {"added_registration_domain": stored[0]} in details

    r = await root.client.post(f"{API}/settings/registration-domains", json={"domain": label})
    assert r.status_code == 409


async def test_cli_company_changes_are_audited(make_user):
    import manage

    before = len(await _audit_details("settings_changed"))
    name = f"Co {uuid.uuid4().hex[:6]}"
    await manage._set_company_command(name)
    rows = await _audit_details("settings_changed")
    assert len(rows) == before + 1
    assert rows[-1].detail["changed"]["company"]["new"] == name
    assert rows[-1].detail["via"] == "host_cli"
    # Setting the same value again changes nothing and records nothing.
    await manage._set_company_command(name)
    assert len(await _audit_details("settings_changed")) == before + 1


async def test_cli_create_root_audits_the_normalized_email(client, root_env, monkeypatch):
    import manage

    monkeypatch.setattr(manage, "_prompt_password", lambda: "correct-horse-battery-staple")
    local = f"Root{uuid.uuid4().hex[:6]}"
    await manage._create_root_command(f"  {local}@Example.ORG ", "Co")
    rows = await _audit_details("create_root")
    assert rows[-1].target_email == f"{local.lower()}@example.org"


async def test_only_unique_violations_are_reported_as_duplicates():
    from fastapi import HTTPException
    from sqlalchemy.exc import IntegrityError

    from services.methodology import _flush_or_conflict

    class _Orig(Exception):
        def __init__(self, sqlstate):
            self.sqlstate = sqlstate

    class _Db:
        def __init__(self, sqlstate):
            self.sqlstate = sqlstate

        async def flush(self):
            raise IntegrityError("stmt", {}, _Orig(self.sqlstate))

    with pytest.raises(HTTPException) as dup:
        await _flush_or_conflict(_Db("23505"), "duplicate!")
    assert dup.value.status_code == 409 and dup.value.detail == "duplicate!"
    with pytest.raises(HTTPException) as gone:
        await _flush_or_conflict(_Db("23503"), "duplicate!")
    assert gone.value.status_code == 409 and gone.value.detail != "duplicate!"
    with pytest.raises(IntegrityError):
        await _flush_or_conflict(_Db("23514"), "duplicate!")
