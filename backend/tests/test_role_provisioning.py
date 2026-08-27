"""Role hierarchy + provisioning invariants (root > admin > lead > consultant).

Registration always mints consultant; nobody changes their own role; only root
assigns/revokes admin; admins/root assign lead/consultant; root is immutable and
exists only via the host CLI. Escalation attempts are phrased as must-be-rejected.
"""

from __future__ import annotations

import uuid

import pytest

from config import settings

API = settings.API_PREFIX
PW = "correct-horse-battery-staple"


def _email() -> str:
    return f"{uuid.uuid4().hex}@crew.internal"


# --- Registration always mints a consultant -------------------------------
async def test_default_registration_is_consultant(client):
    email = _email()
    r = await client.post(
        f"{API}/auth/register", json={"name": "x", "email": email, "password": PW}
    )
    assert r.status_code == 201
    # The role invariant is unchanged; it is just no longer echoed to the caller.
    from helpers import user_id_for
    from database import AsyncSessionLocal
    from models.user import User
    import uuid as _uuid

    async with AsyncSessionLocal() as session:
        created = await session.get(User, _uuid.UUID(await user_id_for(email)))
    assert created is not None and created.role.value == "consultant"


async def test_self_register_elevated_role_rejected(client):
    for role in ("lead", "admin", "root"):
        r = await client.post(
            f"{API}/auth/register",
            json={"name": "x", "email": _email(), "password": PW, "role": role},
        )
        assert r.status_code == 422, role


async def test_self_update_role_rejected(make_user):
    cons = await make_user(role="consultant")
    for target in ("lead", "admin", "root"):
        r = await cons.client.patch(f"{API}/users/me", json={"role": target, "name": "n"})
        assert r.status_code == 422, target
    assert (await cons.client.get(f"{API}/users/me")).json()["role"] == "consultant"


# --- Who may assign what ---------------------------------------------------
async def test_non_admin_cannot_manage_roles(make_user):
    target = await make_user(role="consultant")
    for actor_role in ("consultant", "lead"):
        actor = await make_user(role=actor_role)
        r = await actor.client.patch(f"{API}/users/{target.id}/role", json={"role": "lead"})
        assert r.status_code == 403, actor_role
    assert (await target.client.get(f"{API}/users/me")).json()["role"] == "consultant"


async def test_admin_assigns_lead_and_consultant(make_user):
    admin = await make_user(role="admin")
    t = await make_user(role="consultant")
    up = await admin.client.patch(f"{API}/users/{t.id}/role", json={"role": "lead"})
    assert up.status_code == 200 and up.json()["role"] == "lead"
    down = await admin.client.patch(f"{API}/users/{t.id}/role", json={"role": "consultant"})
    assert down.status_code == 200 and down.json()["role"] == "consultant"


async def test_admin_cannot_assign_admin(make_user):
    admin = await make_user(role="admin")
    target = await make_user(role="consultant")
    r = await admin.client.patch(f"{API}/users/{target.id}/role", json={"role": "admin"})
    assert r.status_code == 403
    assert (await target.client.get(f"{API}/users/me")).json()["role"] == "consultant"


async def test_root_assigns_and_revokes_admin(make_user):
    root = await make_user(role="root")
    target = await make_user(role="consultant")
    up = await root.client.patch(f"{API}/users/{target.id}/role", json={"role": "admin"})
    assert up.status_code == 200 and up.json()["role"] == "admin"
    down = await root.client.patch(f"{API}/users/{target.id}/role", json={"role": "consultant"})
    assert down.status_code == 200 and down.json()["role"] == "consultant"


async def test_admin_cannot_revoke_admin_but_root_can(make_user):
    root = await make_user(role="root")
    admin = await make_user(role="admin")
    victim = await make_user(role="admin")
    # Revoking admin is root-only.
    assert (
        await admin.client.patch(f"{API}/users/{victim.id}/role", json={"role": "consultant"})
    ).status_code == 403
    assert (
        await root.client.patch(f"{API}/users/{victim.id}/role", json={"role": "consultant"})
    ).status_code == 200


# --- Nobody changes their own role ----------------------------------------
async def test_admin_cannot_change_own_role(make_user):
    admin = await make_user(role="admin")
    r = await admin.client.patch(f"{API}/users/{admin.id}/role", json={"role": "consultant"})
    assert r.status_code == 403
    assert (await admin.client.get(f"{API}/users/me")).json()["role"] == "admin"


async def test_root_cannot_change_own_role(make_user):
    root = await make_user(role="root")
    r = await root.client.patch(f"{API}/users/{root.id}/role", json={"role": "admin"})
    assert r.status_code == 403
    assert (await root.client.get(f"{API}/users/me")).json()["role"] == "root"


# --- Root immutability -----------------------------------------------------
async def test_root_role_cannot_be_assigned_over_network(make_user):
    root = await make_user(role="root")
    target = await make_user(role="consultant")
    r = await root.client.patch(f"{API}/users/{target.id}/role", json={"role": "root"})
    assert r.status_code == 403
    assert (await target.client.get(f"{API}/users/me")).json()["role"] == "consultant"


async def test_root_target_is_immutable(make_user):
    root = await make_user(role="root")
    other_root = await make_user(role="root")
    r = await root.client.patch(
        f"{API}/users/{other_root.id}/role", json={"role": "consultant"}
    )
    assert r.status_code == 403
    assert (await other_root.client.get(f"{API}/users/me")).json()["role"] == "root"


# --- Last-admin guard removed (zero admins is recoverable) -----------------
async def test_last_admin_can_be_demoted(make_user):
    root = await make_user(role="root")
    admin = await make_user(role="admin")
    r = await root.client.patch(f"{API}/users/{admin.id}/role", json={"role": "consultant"})
    assert r.status_code == 200 and r.json()["role"] == "consultant"


async def test_role_management_rejects_unknown_field(make_user):
    admin = await make_user(role="admin")
    target = await make_user(role="consultant")
    r = await admin.client.patch(
        f"{API}/users/{target.id}/role", json={"role": "lead", "name": "haxx"}
    )
    assert r.status_code == 422


async def test_no_network_path_creates_admin_or_root(make_user, client):
    # Registration role field rejected.
    assert (
        await client.post(
            f"{API}/auth/register",
            json={"name": "x", "email": _email(), "password": PW, "role": "admin"},
        )
    ).status_code == 422
    # Self-update rejected.
    cons = await make_user(role="consultant")
    assert (await cons.client.patch(f"{API}/users/me", json={"role": "admin"})).status_code == 422
    # An admin cannot mint another admin (root-only).
    admin = await make_user(role="admin")
    victim = await make_user(role="consultant")
    assert (
        await admin.client.patch(f"{API}/users/{victim.id}/role", json={"role": "admin"})
    ).status_code == 403
    assert (await victim.client.get(f"{API}/users/me")).json()["role"] == "consultant"


# --- Bootstrap: the single root exists only via the host CLI ---------------
async def test_create_root_creates_one_then_resets(db_session, client, root_env):
    from manage import create_root

    email = _email()
    user, created = await create_root(db_session, email, PW)
    await db_session.commit()
    assert created is True and user.role.value == "root"

    r = await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200
    assert (await client.get(f"{API}/auth/me")).json()["role"] == "root"

    # Re-running with the root's email resets it; never a second root.
    user2, created2 = await create_root(db_session, email, PW)
    await db_session.commit()
    assert created2 is False and user2.id == user.id


async def test_create_root_refuses_second_root(db_session, root_env):
    from sqlalchemy import func, select

    from manage import create_root
    from models.enums import UserRole
    from models.user import User

    _, created = await create_root(db_session, _email(), PW)
    await db_session.commit()
    assert created is True

    # A different email while a root exists is refused — no second root.
    with pytest.raises(ValueError):
        await create_root(db_session, _email(), PW)
    await db_session.rollback()

    count = await db_session.scalar(
        select(func.count()).select_from(User).where(User.role == UserRole.ROOT)
    )
    assert count == 1


async def test_create_root_rejects_weak_password(db_session, root_env):
    from manage import create_root

    with pytest.raises(ValueError):
        await create_root(db_session, _email(), "short")


# --- List-all-users endpoint (admin/root only) -----------------------------
async def test_list_users_forbidden_for_lead_and_consultant(make_user):
    target = await make_user(role="consultant")  # exists to be (not) listed
    assert target  # noqa: used for instance population
    for role in ("consultant", "lead"):
        actor = await make_user(role=role)
        assert (await actor.client.get(f"{API}/users")).status_code == 403


async def test_list_users_returns_name_email_role_for_admin_and_root(make_user):
    for role in ("admin", "root"):
        viewer = await make_user(role=role)
        r = await viewer.client.get(f"{API}/users")
        assert r.status_code == 200
        rows = r.json()
        me = next(u for u in rows if u["id"] == viewer.id)
        assert me["name"] == "Tester"
        assert me["email"] == viewer.email
        assert me["role"] == role


# --- Single-user read endpoint (GET /users/{id}) is admin/root only ---------
async def test_get_user_by_id_requires_admin(make_user, client):
    """Reading an arbitrary user's profile by id is admin/root only — consistent
    with the directory list, closing the any-authenticated-user lookup surface."""
    target = await make_user(role="consultant")

    # Unauthenticated → 401.
    assert (await client.get(f"{API}/users/{target.id}")).status_code == 401

    # Non-admin authenticated roles → 403 (even reading themselves by id).
    for role in ("consultant", "lead"):
        actor = await make_user(role=role)
        assert (await actor.client.get(f"{API}/users/{target.id}")).status_code == 403
        assert (await actor.client.get(f"{API}/users/{actor.id}")).status_code == 403

    # Admin and root → 200 with the profile.
    for role in ("admin", "root"):
        viewer = await make_user(role=role)
        r = await viewer.client.get(f"{API}/users/{target.id}")
        assert r.status_code == 200
        assert r.json()["id"] == target.id and r.json()["role"] == "consultant"
