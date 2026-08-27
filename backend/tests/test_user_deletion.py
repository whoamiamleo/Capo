"""User deletion — authorization matrix + referential & forensic safety.

Adversarial focus: the matrix cannot be bypassed (admin→admin, anyone→root,
self-delete), owned engagements block deletion, no data is orphaned, and the
notes-policy acknowledgment trail provably survives with an identity snapshot.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from config import settings
from helpers import acknowledge_notes, bootstrap, create_engagement, create_methodology, create_test_case, list_coverage
from models.credential import Credential
from models.email_verification import EmailVerificationToken
from models.engagement_member import EngagementMember
from models.notes_policy import NotesPolicyAcknowledgment
from models.user import User

API = settings.API_PREFIX
PW = "correct-horse-battery-staple"


async def _delete(actor, target_id):
    return await actor.client.delete(f"{API}/users/{target_id}")


async def _exists(db_session, user_id) -> bool:
    return (await db_session.get(User, uuid.UUID(str(user_id)))) is not None


# --- Authorization matrix --------------------------------------------------
@pytest.mark.parametrize("target_role", ["admin", "lead", "consultant"])
async def test_root_can_delete_admin_lead_consultant(make_user, db_session, target_role):
    root = await make_user(role="root")
    target = await make_user(role=target_role)
    assert (await _delete(root, target.id)).status_code == 204
    assert not await _exists(db_session, target.id)


@pytest.mark.parametrize("target_role", ["lead", "consultant"])
async def test_admin_can_delete_lead_and_consultant(make_user, db_session, target_role):
    admin = await make_user(role="admin")
    target = await make_user(role=target_role)
    assert (await _delete(admin, target.id)).status_code == 204
    assert not await _exists(db_session, target.id)


async def test_admin_cannot_delete_admin(make_user, db_session):
    admin = await make_user(role="admin")
    other_admin = await make_user(role="admin")
    assert (await _delete(admin, other_admin.id)).status_code == 403
    assert await _exists(db_session, other_admin.id)  # survives


@pytest.mark.parametrize("actor_role", ["admin", "lead", "consultant"])
async def test_no_one_can_delete_root(make_user, db_session, actor_role):
    actor = await make_user(role=actor_role)
    root = await make_user(role="root")
    assert (await _delete(actor, root.id)).status_code == 403
    assert await _exists(db_session, root.id)


@pytest.mark.parametrize("actor_role", ["lead", "consultant"])
async def test_lead_and_consultant_cannot_delete_anyone(make_user, db_session, actor_role):
    actor = await make_user(role=actor_role)
    victim = await make_user(role="consultant")
    assert (await _delete(actor, victim.id)).status_code == 403
    assert await _exists(db_session, victim.id)


@pytest.mark.parametrize("role", ["root", "admin", "lead", "consultant"])
async def test_no_self_delete(make_user, db_session, role):
    u = await make_user(role=role)
    r = await _delete(u, u.id)
    assert r.status_code == 403
    assert await _exists(db_session, u.id)  # never lock yourself out


async def test_delete_unknown_user_404(make_user):
    admin = await make_user(role="admin")
    assert (await _delete(admin, uuid.uuid4())).status_code == 404


# --- Owned engagements block (409) -----------------------------------------
async def test_owning_engagements_blocks_deletion(make_user, db_session):
    admin = await make_user(role="admin")
    owner = await make_user(role="lead")
    await create_engagement(owner.client)
    await create_engagement(owner.client)  # owns 2

    r = await _delete(admin, owner.id)
    assert r.status_code == 409
    assert "2" in r.json()["detail"]  # reports the count
    assert await _exists(db_session, owner.id)  # not deleted


# --- Referential handling --------------------------------------------------
async def test_memberships_removed_engagement_survives(make_user, db_session):
    admin = await make_user(role="admin")
    target = await make_user(role="consultant")
    eng = await create_engagement(admin.client)  # admin owns it
    add = await admin.client.post(
        f"{API}/engagements/{eng['id']}/members", json={"user_id": target.id}
    )
    assert add.status_code == 201

    assert (await _delete(admin, target.id)).status_code == 204

    # Membership gone; engagement itself untouched.
    membership = await db_session.get(
        EngagementMember, {"engagement_id": uuid.UUID(eng["id"]), "user_id": uuid.UUID(target.id)}
    )
    assert membership is None
    assert (await admin.client.get(f"{API}/engagements/{eng['id']}")).status_code == 200


async def test_assigned_coverage_items_become_unassigned_and_survive(make_user, db_session):
    admin = await make_user(role="admin")
    target = await make_user(role="consultant")
    m = await create_methodology(admin.client)
    await create_test_case(admin.client, m["id"])
    eng = await create_engagement(admin.client)
    await bootstrap(admin.client, eng["id"], m["id"])
    await admin.client.post(
        f"{API}/engagements/{eng['id']}/members", json={"user_id": target.id}
    )
    item_id = (await list_coverage(admin.client, eng["id"]))[0]["id"]
    assign = await admin.client.patch(
        f"{API}/coverage-items/{item_id}", json={"assigned_to": target.id}
    )
    assert assign.status_code == 200 and assign.json()["assigned_to"] == target.id

    assert (await _delete(admin, target.id)).status_code == 204

    # The work item survives, now unassigned.
    item = (await admin.client.get(f"{API}/coverage-items/{item_id}")).json()
    assert item["assigned_to"] is None


async def test_acknowledgment_trail_survives_with_identity_snapshot(make_user, db_session):
    admin = await make_user(role="admin")
    target = await make_user(role="consultant")
    await acknowledge_notes(target.client)  # forensic record created

    ack_before = await db_session.scalar(
        select(func.count()).select_from(NotesPolicyAcknowledgment).where(
            NotesPolicyAcknowledgment.user_id == uuid.UUID(target.id)
        )
    )
    assert ack_before == 1

    assert (await _delete(admin, target.id)).status_code == 204

    # The row still exists — user_id nulled, identity snapshot intact.
    row = (
        await db_session.execute(
            select(NotesPolicyAcknowledgment).where(
                NotesPolicyAcknowledgment.user_email == target.email
            )
        )
    ).scalar_one()
    assert row.user_id is None  # detached from the deleted account
    assert row.user_email == target.email
    assert row.user_name == "Tester"
    from services.notes_policy import POLICY_VERSION

    assert row.policy_version == POLICY_VERSION
    assert row.policy_text  # the accepted text is preserved


async def test_credentials_and_tokens_are_removed(client, make_user, db_session):
    admin = await make_user(role="admin")
    # A fresh, unverified account carries a credential AND a verification token.
    email = f"{uuid.uuid4().hex}@crew.internal"
    await client.post(
        f"{API}/auth/register",
        json={"name": "Doomed", "email": email, "password": PW},
    )
    from helpers import user_id_for

    uid = uuid.UUID(await user_id_for(email))
    assert await db_session.scalar(
        select(func.count()).select_from(EmailVerificationToken).where(
            EmailVerificationToken.user_id == uid
        )
    ) == 1

    assert (await _delete(admin, str(uid))).status_code == 204

    assert await db_session.scalar(
        select(func.count()).select_from(Credential).where(Credential.user_id == uid)
    ) == 0
    assert await db_session.scalar(
        select(func.count()).select_from(EmailVerificationToken).where(
            EmailVerificationToken.user_id == uid
        )
    ) == 0
