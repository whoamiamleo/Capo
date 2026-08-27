"""Instance-level company config: registration drops company; company is set
out-of-band via the host CLI and read back over the API."""

from __future__ import annotations

import uuid

import pytest_asyncio

from config import settings

API = settings.API_PREFIX
PW = "correct-horse-battery-staple"


@pytest_asyncio.fixture
async def clean_company():
    """The instance_config row is a shared singleton; reset it around each test."""
    from database import AsyncSessionLocal
    from models.instance_config import SINGLETON_ID, InstanceConfig

    async def _clear():
        async with AsyncSessionLocal() as session:
            row = await session.get(InstanceConfig, SINGLETON_ID)
            if row is not None:
                await session.delete(row)
                await session.commit()

    await _clear()
    yield
    await _clear()


def _email() -> str:
    return f"{uuid.uuid4().hex}@crew.internal"


# --- Registration no longer accepts company --------------------------------
async def test_registration_rejects_company(client):
    r = await client.post(
        f"{API}/auth/register",
        json={"name": "x", "email": _email(), "password": PW, "company": "Acme"},
    )
    assert r.status_code == 422


async def test_registered_user_has_no_company_field(client):
    r = await client.post(
        f"{API}/auth/register", json={"name": "x", "email": _email(), "password": PW}
    )
    assert r.status_code == 201
    assert "company" not in r.json()


# --- Read path -------------------------------------------------------------
async def test_instance_company_unset_is_null(make_user, clean_company):
    a = await make_user()
    r = await a.client.get(f"{API}/instance")
    assert r.status_code == 200
    assert r.json()["company"] is None  # unset, does not crash


async def test_instance_requires_auth(client):
    assert (await client.get(f"{API}/instance")).status_code == 401


# --- Set via the host CLI --------------------------------------------------
async def test_set_company_command_is_reflected(make_user, clean_company):
    import manage

    await manage._set_company_command("MAFIAsec")
    a = await make_user()
    assert (await a.client.get(f"{API}/instance")).json()["company"] == "MAFIAsec"


async def test_set_company_is_changeable(make_user, clean_company):
    import manage

    await manage._set_company_command("OldCo")
    await manage._set_company_command("NewCo")  # acquisition / rebrand
    a = await make_user()
    assert (await a.client.get(f"{API}/instance")).json()["company"] == "NewCo"


async def test_create_root_command_sets_company(client, clean_company, root_env, monkeypatch):
    import manage

    monkeypatch.setattr(manage, "_prompt_password", lambda: PW)
    email = _email()
    await manage._create_root_command(email, "BootstrapCo")

    # The bootstrap root logs in and sees the company it set.
    r = await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200
    assert (await client.get(f"{API}/instance")).json()["company"] == "BootstrapCo"
