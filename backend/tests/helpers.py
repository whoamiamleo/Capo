"""Helpers for building fixtures' worth of domain objects via the HTTP API."""

from __future__ import annotations

import uuid

from config import settings

API = settings.API_PREFIX


async def set_role(user_id: str, role: str) -> None:
    """Set a user's global role directly in the DB.

    Roles are never client-settable, so tests that need a lead/admin promote
    out-of-band here — standing in for an admin's deliberate role assignment.
    """
    from sqlalchemy import update

    from database import AsyncSessionLocal
    from models.user import User

    async with AsyncSessionLocal() as session:
        if role == "root":
            # One root at a time, as the database requires: tests share one
            # database, so the previous test's root steps down to admin.
            await session.execute(
                update(User).where(User.role == "root").values(role="admin")
            )
        await session.execute(
            update(User).where(User.id == uuid.UUID(user_id)).values(role=role)
        )
        await session.commit()


async def set_display_name(user_id: str, name: str) -> None:
    """Set a user's display name directly in the DB (test setup only)."""
    from sqlalchemy import update

    from database import AsyncSessionLocal
    from models.user import User

    async with AsyncSessionLocal() as session:
        await session.execute(
            update(User).where(User.id == uuid.UUID(user_id)).values(name=name)
        )
        await session.commit()


async def user_id_for(email: str) -> str:
    """The id of the account behind ``email``, read from the DB.

    Registration deliberately returns a generic body that names no account — that
    is the non-enumeration property — so tests that need the id look it up here
    rather than reading it out of the response. Standing in for the operator who
    can see the database.
    """
    from sqlalchemy import func, select

    from database import AsyncSessionLocal
    from models.credential import Credential
    from models.enums import CredentialType

    async with AsyncSessionLocal() as session:
        credential = (
            await session.execute(
                select(Credential).where(
                    Credential.type == CredentialType.LOCAL,
                    func.lower(Credential.identifier) == email.strip().lower(),
                )
            )
        ).scalar_one_or_none()
        assert credential is not None, f"no account for {email}"
        return str(credential.user_id)


async def set_verified(user_id: str, verified: bool = True) -> None:
    """Mark a user's email verified directly in the DB.

    Registration creates unverified accounts (login-gated); tests that need a
    usable session flip the flag out-of-band here — standing in for the user
    clicking the emailed verification link."""
    from sqlalchemy import update

    from database import AsyncSessionLocal
    from models.user import User

    async with AsyncSessionLocal() as session:
        await session.execute(
            update(User).where(User.id == uuid.UUID(user_id)).values(is_verified=verified)
        )
        await session.commit()


async def acknowledge_notes(client):
    """Accept the notes policy so the client may write notes (the gate is on)."""
    r = await client.post(f"{API}/notes-policy/acknowledge")
    assert r.status_code == 201, r.text


# The shared methodology/test-case catalogue is instance-wide state and its
# mutations are gated to root/admin over HTTP. Most tests only need catalogue data
# to EXIST as setup (they are exercising engagements/coverage/chaining, not the
# catalogue authz boundary), so these helpers seed it SERVER-SIDE via the service
# layer — exactly how production catalogue data arrives (the seeder) — independent
# of the acting test user's role. They return the same shape the API returns (the
# Read schema), so call sites are unchanged. Tests that specifically exercise the
# catalogue HTTP endpoints / authz drive them directly with role-specific clients.
async def create_methodology(client=None, name: str | None = None, version: str = "1.0"):
    from database import AsyncSessionLocal
    from schemas.methodology import MethodologyCreate, MethodologyRead
    from services import methodology as svc

    name = name or f"M-{uuid.uuid4().hex[:10]}"
    async with AsyncSessionLocal() as db:
        m = await svc.create_methodology(
            db, MethodologyCreate(name=name, version=version)
        )
        # Serialize BEFORE commit — commit expires attributes and re-reading would
        # trigger an (illegal, in async) lazy load.
        result = MethodologyRead.model_validate(m).model_dump(mode="json")
        await db.commit()
        return result


async def create_test_case(
    client=None,
    methodology_id: str | None = None,
    name: str = "tc",
    category: str = "cat",
    chained: list[str] | None = None,
    base_priority: str | None = None,
):
    from database import AsyncSessionLocal
    from schemas.test_case import TestCaseCreate, TestCaseRead
    from services import methodology as svc

    fields: dict = {
        "methodology_id": methodology_id,
        "category": category,
        "name": name,
    }
    if chained is not None:
        fields["chained_test_case_ids"] = chained
    if base_priority is not None:
        fields["base_priority"] = base_priority
    async with AsyncSessionLocal() as db:
        tc = await svc.create_test_case(db, TestCaseCreate(**fields))
        # Serialize (incl. eager-loaded chained_test_cases) BEFORE commit.
        result = TestCaseRead.model_validate(tc).model_dump(mode="json")
        await db.commit()
        return result


async def create_engagement(client, **over):
    payload = {"client_name": "Acme", "engagement_type": "web_app", **over}
    r = await client.post(f"{API}/engagements", json=payload)
    assert r.status_code == 201, r.text
    return r.json()


async def bootstrap(client, engagement_id: str, methodology_id: str):
    r = await client.post(
        f"{API}/engagements/{engagement_id}/coverage/bootstrap",
        params={"methodology_id": methodology_id},
    )
    assert r.status_code == 201, r.text
    return r.json()


async def list_coverage(client, engagement_id: str):
    r = await client.get(
        f"{API}/coverage-items", params={"engagement_id": engagement_id}
    )
    assert r.status_code == 200, r.text
    return r.json()


# --- Seeding / chaining helpers -------------------------------------------
def edge(target_id: str, rationale: str = "because") -> dict:
    """One directed chain edge's target in the seed format: every edge carries its
    OWN rationale, so `to` is a list of {id, rationale} rather than bare ids."""
    return {"id": target_id, "rationale": rationale}


def methodology_seed_payload(name: str, *, version: str = "1.0", chains=None) -> dict:
    """A small, valid methodology definition for seeder tests (single format:
    direct per-case reference_url, no composition)."""
    return {
        "name": name,
        "version": version,
        "description": "test methodology",
        "categories": [
            {
                "key": "A",
                "name": "Category A",
                "order": 1,
                "test_cases": [
                    {"id": "T-01", "order": 1, "name": "Alpha", "base_priority": "high",
                     "reference_url": "https://example.test/a/01-Alpha"},
                    {"id": "T-02", "order": 2, "name": "Bravo", "base_priority": "critical",
                     "reference_url": "https://example.test/a/02-Bravo"},
                    {"id": "T-03", "order": 3, "name": "Charlie", "base_priority": "low",
                     "reference_url": "https://example.test/a/03-Charlie"},
                ],
            }
        ],
        "chains": chains
        if chains is not None
        else [{"from": "T-01", "to": [edge("T-02", "alpha unlocks bravo")]}],
    }


async def seed(db_session, payload: dict):
    """Validate + seed a methodology definition via the seeder; returns SeedResult."""
    from schemas.seed import MethodologySeed
    from seeder import seed_methodology

    result = await seed_methodology(db_session, MethodologySeed.model_validate(payload))
    await db_session.commit()
    return result


async def methodology_id_by_name(client, name: str) -> str:
    r = await client.get(f"{API}/methodologies", params={"limit": 500})
    assert r.status_code == 200, r.text
    return next(m["id"] for m in r.json() if m["name"] == name)


async def external_id_map(client, methodology_id: str) -> dict[str, str]:
    """external_id -> test_case_id for a methodology."""
    r = await client.get(
        f"{API}/test-cases", params={"methodology_id": methodology_id, "limit": 500}
    )
    assert r.status_code == 200, r.text
    return {t["external_id"]: t["id"] for t in r.json()}


async def coverage_by_test_case(client, engagement_id: str) -> dict[str, dict]:
    """test_case_id -> coverage item, for an engagement."""
    return {c["test_case_id"]: c for c in await list_coverage(client, engagement_id)}
