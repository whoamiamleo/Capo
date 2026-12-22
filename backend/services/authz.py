"""Authorization: global role + engagement membership/management checks.

This is the single source of truth for "may this user touch this engagement".
Both the HTTP dependencies and the WebSocket handler funnel through here so the
policy is defined exactly once.

Two cleanly separated concepts:

* **Global role** (``User.role``) — what a user *is* across the instance:
  ``admin`` (superuser), ``lead`` (may create/own engagements), ``consultant``
  (works only where they are a member).
* **Per-engagement standing** — what a user may *do on a given engagement*:
  membership (the access boundary) and, on top of it, the *manager* right
  (``EngagementMember.is_manager``) which permits administering members.

Access policy:
* Non-members are treated as if the engagement does not exist (404) to avoid
  leaking which engagement ids are valid.
* A member who lacks the manager right is a legitimate viewer, so being denied a
  *management* action returns 403 (no existence concern — they can already see
  the engagement).
* A global ``admin`` bypasses both gates: full access to, and management of,
  every engagement that exists.
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from sqlalchemy import func, update

from models.coverage_item import CoverageItem
from models.credential import Credential
from models.engagement import Engagement
from models.engagement_member import EngagementMember
from models.enums import CredentialType, EngagementRole, UserRole
from models.notes_policy import NotesPolicyAcknowledgment
from models.user import User
from schemas.membership import MemberDetail
from schemas.user import UserAdminView, UserSearchResult

_NOT_FOUND = HTTPException(
    status_code=status.HTTP_404_NOT_FOUND, detail="Engagement not found"
)
_NOT_MANAGER = HTTPException(
    status_code=status.HTTP_403_FORBIDDEN,
    detail="Managing members requires the engagement-manager right",
)

# Instance-wide authority. Root inherits every admin capability, so anywhere the
# old code asked "is this the admin?" now asks "does this user hold instance-wide
# authority?" — true for both root and admin.
_INSTANCE_AUTHORITY = (UserRole.ROOT, UserRole.ADMIN)
# The global roles that may hold an engagement's manager right or own one.
# Checked when a right is USED as well as when it is granted, so a demotion
# takes effect immediately whatever a stored row still says.
CAN_MANAGE = (UserRole.LEAD, UserRole.ADMIN, UserRole.ROOT)


def can_own(user: User) -> bool:
    return user.role in CAN_MANAGE


async def _lock_engagement(db: AsyncSession, engagement_id: uuid.UUID) -> None:
    """Serialize every membership, manager and ownership change on one
    engagement, so check-then-act decisions (who owns it, who manages it) cannot
    interleave and leave an owner who is not a member, or no owner at all."""
    await db.execute(
        select(Engagement.id).where(Engagement.id == engagement_id).with_for_update()
    )


async def _lock_user(db: AsyncSession, user_id: uuid.UUID, *, share: bool = False) -> User | None:
    """Load a user under a row lock. Role changes and deletion take it FOR UPDATE;
    grants and transfers that depend on the role take it FOR SHARE."""
    return (
        await db.execute(
            select(User)
            .where(User.id == user_id)
            .with_for_update(read=share)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


def is_instance_admin(user: User) -> bool:
    """True for root or admin — holders of instance-wide authority."""
    return user.role in _INSTANCE_AUTHORITY


async def is_member(
    db: AsyncSession, user_id: uuid.UUID, engagement_id: uuid.UUID
) -> bool:
    result = await db.execute(
        select(EngagementMember.user_id).where(
            EngagementMember.engagement_id == engagement_id,
            EngagementMember.user_id == user_id,
        )
    )
    return result.first() is not None


async def _engagement_exists(db: AsyncSession, engagement_id: uuid.UUID) -> bool:
    result = await db.execute(
        select(Engagement.id).where(Engagement.id == engagement_id)
    )
    return result.first() is not None


async def can_access(
    db: AsyncSession, user: User, engagement_id: uuid.UUID
) -> bool:
    """May ``user`` view/work this engagement? Root/admins reach any engagement
    that exists; everyone else must be a member."""
    if is_instance_admin(user):
        return await _engagement_exists(db, engagement_id)
    return await is_member(db, user.id, engagement_id)


async def ensure_access(
    db: AsyncSession, user: User, engagement_id: uuid.UUID
) -> None:
    """Raise 404 unless ``user`` may access ``engagement_id`` (admin or member).

    Indistinguishable from a non-existent engagement, preserving Phase 2's
    no-existence-leak property for non-members.
    """
    if not await can_access(db, user, engagement_id):
        raise _NOT_FOUND


async def is_manager(
    db: AsyncSession, user: User, engagement_id: uuid.UUID
) -> bool:
    """May ``user`` manage members on this engagement? Root/admins manage every
    engagement; otherwise the user must hold the manager right on it."""
    if is_instance_admin(user):
        return True
    if user.role not in CAN_MANAGE:
        return False
    membership = await db.get(
        EngagementMember, {"engagement_id": engagement_id, "user_id": user.id}
    )
    return membership is not None and membership.is_manager


async def ensure_manager(
    db: AsyncSession, user: User, engagement_id: uuid.UUID
) -> None:
    """Raise 403 unless ``user`` may manage members on ``engagement_id``.

    Assumes access has already been established (caller is admin or a member),
    so a denial here means "member but not a manager" — 403, not 404.
    """
    if not await is_manager(db, user, engagement_id):
        raise _NOT_MANAGER


async def member_engagement_ids(
    db: AsyncSession, user_id: uuid.UUID
) -> list[uuid.UUID]:
    result = await db.execute(
        select(EngagementMember.engagement_id).where(
            EngagementMember.user_id == user_id
        )
    )
    return list(result.scalars().all())


async def add_member(
    db: AsyncSession,
    engagement_id: uuid.UUID,
    user_id: uuid.UUID,
    role: EngagementRole = EngagementRole.MEMBER,
    *,
    is_manager: bool = False,
) -> EngagementMember:
    """Idempotently add a user to an engagement; returns the membership.

    ``is_manager`` is only set when *creating* the membership (used to seed the
    creator as the engagement's first manager). Adding an already-present member
    never silently changes their management right — that is always an explicit
    grant via :func:`set_manager`.
    """
    existing = await db.get(EngagementMember, {"engagement_id": engagement_id, "user_id": user_id})
    if existing is not None:
        return existing
    target = await db.get(User, user_id)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    if not target.is_verified:
        # An unverified account belongs to nobody yet: whoever registered it has
        # not proved they hold the address, so it must not join a crew.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="That account has not verified its email yet",
        )
    # ON CONFLICT DO NOTHING: two managers adding the same person at once both
    # succeed, and the membership exists once.
    await db.execute(
        pg_insert(EngagementMember)
        .values(
            engagement_id=engagement_id,
            user_id=user_id,
            role=role,
            is_manager=is_manager,
        )
        .on_conflict_do_nothing(index_elements=["engagement_id", "user_id"])
    )
    return await db.get(
        EngagementMember,
        {"engagement_id": engagement_id, "user_id": user_id},
        populate_existing=True,
    )


async def _engagement_owner(
    db: AsyncSession, engagement_id: uuid.UUID
) -> uuid.UUID | None:
    """The engagement's owner (``created_by``), or None if the account is gone."""
    return await db.scalar(
        select(Engagement.created_by).where(Engagement.id == engagement_id)
    )


async def _ensure_may_unseat_manager(
    db: AsyncSession, actor: User, engagement_id: uuid.UUID
) -> None:
    """Raise 403 unless ``actor`` may revoke or remove a manager.

    Managers run the crew, so they cannot unseat one another. Only the owner or
    an instance admin/root may take a manager's right away or remove a manager.
    """
    if is_instance_admin(actor) or actor.id == await _engagement_owner(db, engagement_id):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only the engagement owner or an admin may revoke or remove a manager",
    )


async def remove_member(
    db: AsyncSession, engagement_id: uuid.UUID, user_id: uuid.UUID, *, actor: User
) -> None:
    """Remove a member.

    The engagement **owner** (``created_by``) is protected and cannot be removed
    while they own the engagement. Because the owner is always a member-manager,
    this also guarantees the engagement never loses its last member or manager.
    Removing a member who holds the manager right is reserved to the owner and
    instance admins/root. Cards assigned to the removed member are unassigned.
    """
    await _lock_engagement(db, engagement_id)
    membership = await db.get(
        EngagementMember,
        {"engagement_id": engagement_id, "user_id": user_id},
        populate_existing=True,
    )
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Membership not found"
        )
    if user_id == await _engagement_owner(db, engagement_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot remove the engagement owner",
        )
    if membership.is_manager:
        await _ensure_may_unseat_manager(db, actor, engagement_id)
    await db.execute(
        update(CoverageItem)
        .where(CoverageItem.engagement_id == engagement_id, CoverageItem.assigned_to == user_id)
        .values(assigned_to=None)
        .execution_options(synchronize_session=False)
    )
    await db.delete(membership)
    await db.flush()


async def set_manager(
    db: AsyncSession,
    engagement_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    grant: bool,
    actor: User,
) -> tuple[EngagementMember, bool]:
    """Grant or revoke the manager right on an existing membership.

    * The target must already be a member (add them first) — 404 otherwise.
    * Only a global lead or admin may *hold* the manager right; a consultant
      cannot be promoted to manage an engagement — 422 otherwise.
    * The engagement **owner**'s manager right is protected and cannot be
      revoked while they own the engagement — 409 otherwise.
    * Revoking is reserved to the owner and instance admins/root, 403 otherwise.

    Returns ``(membership, changed)``. Granting to a manager or revoking from a
    plain member changes nothing, needs no authority, and is not audited.
    """
    await _lock_engagement(db, engagement_id)
    membership = await db.get(
        EngagementMember,
        {"engagement_id": engagement_id, "user_id": user_id},
        populate_existing=True,
    )
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Membership not found"
        )

    if grant:
        target = await _lock_user(db, user_id, share=True)
        if target is None or target.role not in CAN_MANAGE:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Only a lead may be granted the manager right",
            )
        if membership.is_manager:
            return membership, False
        membership.is_manager = True
    else:
        if not membership.is_manager:
            return membership, False
        if user_id == await _engagement_owner(db, engagement_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot revoke the engagement owner's manager right",
            )
        await _ensure_may_unseat_manager(db, actor, engagement_id)
        membership.is_manager = False

    await db.flush()
    return membership, True


async def transfer_ownership(
    db: AsyncSession,
    engagement: Engagement,
    new_owner_id: uuid.UUID,
) -> Engagement:
    """Transfer ownership of ``engagement`` to an existing, eligible member.

    The single chokepoint for the ownership move. Caller has already established
    that the actor may initiate the transfer (owner or instance admin/root); this
    enforces *target* eligibility and keeps the owner invariant intact:

    * The new owner must already be a member (add them first) — 422 otherwise, so
      "put them on the engagement" and "hand them the keys" stay two deliberate
      steps.
    * The new owner must be able to own — global role lead/admin/root; a
      consultant cannot own an engagement — 422 otherwise (mirrors the
      manager-grant rule; consultants manage nothing).
    * Transferring to the current owner is a no-op the caller shouldn't ask for —
      422.

    State changes (old_owner → new_owner), preserving "the owner is always a
    member AND a manager, and there is exactly one owner":

    * ``created_by`` → new owner.
    * New owner → engagement lead + manager (owner-protection is derived from
      ``created_by`` and thus automatic).
    * Old owner → stays on the engagement but drops to a plain member: no longer
      owner-protected (``created_by`` has moved) and does NOT auto-retain the
      manager right (it can be re-granted explicitly if wanted).

    No global roles change — the new owner is already lead/admin/root.
    """
    await _lock_engagement(db, engagement.id)
    await db.refresh(engagement)
    old_owner_id = engagement.created_by

    if new_owner_id == old_owner_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="That user already owns this engagement",
        )

    target = await _lock_user(db, new_owner_id, share=True)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    if target.role not in CAN_MANAGE:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A consultant cannot own an engagement; the new owner must be a lead or admin",
        )

    new_membership = await db.get(
        EngagementMember,
        {"engagement_id": engagement.id, "user_id": new_owner_id},
        populate_existing=True,
    )
    if new_membership is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The new owner must already be a member of the engagement",
        )

    # New owner takes owner standing: engagement lead + manager right.
    new_membership.role = EngagementRole.LEAD
    new_membership.is_manager = True

    # Old owner drops to a plain member (no longer protected, no manager right).
    # The owner invariant guarantees they are a member, but guard defensively in
    # case created_by was orphaned (SET NULL) or the row is somehow absent.
    if old_owner_id is not None:
        old_membership = await db.get(
            EngagementMember,
            {"engagement_id": engagement.id, "user_id": old_owner_id},
        )
        if old_membership is not None:
            old_membership.role = EngagementRole.MEMBER
            old_membership.is_manager = False

    engagement.created_by = new_owner_id
    await db.flush()
    await db.refresh(engagement)
    return engagement


async def assign_user_role(
    db: AsyncSession, actor: User, target_id: uuid.UUID, new_role: UserRole
) -> User:
    """The role-assignment chokepoint. Enforces the four-tier hierarchy:

    * ``root`` is never assignable over the network and is immutable — you cannot
      assign root, nor change/demote/transfer an existing root (CLI only).
    * No one changes their own role (admins and root included).
    * Assigning or revoking ``admin`` requires ``root``.
    * Assigning ``lead``/``consultant`` requires ``admin`` or ``root``.

    There is deliberately no "last admin" guard: root is the permanent authority
    floor, so zero admins is a recoverable state, not a lockout.

    A caller without instance authority is refused before the target is looked
    up, so the answer is the same whether or not the id exists.

    Demoting to consultant takes away every engagement manager right in the same
    change, and is refused while the user still owns engagements (transfer them
    first), because a consultant can neither manage nor own.
    """
    if actor.role not in _INSTANCE_AUTHORITY:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Assigning roles requires the admin or root role",
        )
    target = await _lock_user(db, target_id)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )

    # Root is immutable and not network-assignable.
    if new_role == UserRole.ROOT:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The root role cannot be assigned over the network",
        )
    if target.role == UserRole.ROOT:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The root user is immutable",
        )

    # No self-role-change, for anyone.
    if target.id == actor.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot change your own role",
        )

    # Assigning or revoking admin is root-only; other assignments are admin/root.
    involves_admin = new_role == UserRole.ADMIN or target.role == UserRole.ADMIN
    if involves_admin:
        if actor.role != UserRole.ROOT:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only root may assign or revoke the admin role",
            )
    elif actor.role not in _INSTANCE_AUTHORITY:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Assigning roles requires the admin or root role",
        )

    if new_role == UserRole.CONSULTANT and target.role in CAN_MANAGE:
        owned = await db.scalar(
            select(func.count()).select_from(Engagement).where(Engagement.created_by == target.id)
        )
        if owned:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"This user owns {owned} engagement(s). Transfer ownership before "
                    "making them a consultant, since a consultant cannot own one."
                ),
            )
        await db.execute(
            update(EngagementMember)
            .where(EngagementMember.user_id == target.id)
            .values(is_manager=False)
            .execution_options(synchronize_session=False)
        )

    target.role = new_role
    await db.flush()
    await db.refresh(target)
    return target


def can_delete_user(actor: User, target: User) -> bool:
    """The user-deletion matrix (pure, so the UI can mirror it):

    * root may delete admin / lead / consultant;
    * admin may delete lead / consultant (NOT admin, NOT root);
    * lead / consultant may delete no one;
    * no one may delete themselves (self-lockout guard);
    * root is never deletable by anyone (immutable singular authority).
    """
    if not is_instance_admin(actor):
        return False
    if target.id == actor.id:
        return False
    if target.role == UserRole.ROOT:
        return False
    if actor.role == UserRole.ADMIN and target.role == UserRole.ADMIN:
        return False
    return True


async def delete_user(db: AsyncSession, actor: User, target_id: uuid.UUID) -> None:
    """Delete a user at the single authz chokepoint, preserving referential and
    forensic integrity. Caller commits.

    Enforcement order (fail closed):
      * unknown target → 404;
      * matrix violation (incl. self-delete and root) → 403;
      * caller without instance authority → 403 before any lookup (no id oracle);
      * owns ≥1 engagement → 409 (blocked; ownership must be transferred first).

    Referential effects (DB-level FKs + explicit snapshot):
      * engagement memberships → removed (ON DELETE CASCADE);
      * coverage items assigned_to the user → set unassigned (ON DELETE SET NULL);
      * credentials & verification tokens → removed (ON DELETE CASCADE);
      * notes-policy acknowledgments → PRESERVED; the user's identity is snapshotted
        onto them and user_id is nulled (ON DELETE SET NULL) — the forensic trail
        survives, never destroyed.
    """
    if not is_instance_admin(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not permitted to delete this user",
        )
    # Locked, so an ownership transfer to this user cannot slip in between the
    # owned-engagements check and the delete.
    target = await _lock_user(db, target_id)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )

    if not can_delete_user(actor, target):
        # One deliberate exception: self-delete gets a specific message, but still
        # 403 — you cannot delete yourself.
        if target.id == actor.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You cannot delete your own account",
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not permitted to delete this user",
        )

    # Owned engagements block: never orphan ownership. Refuse with a clear count.
    owned = await db.scalar(
        select(func.count())
        .select_from(Engagement)
        .where(Engagement.created_by == target_id)
    )
    if owned:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This user owns {owned} engagement(s). Transfer ownership or "
                f"delete those engagements before deleting the user."
            ),
        )

    # Snapshot identity onto the forensic acknowledgment trail BEFORE deletion,
    # while the credential still exists — so "email accepted policy vN at ts"
    # survives even after user_id is nulled.
    email = await db.scalar(
        select(Credential.identifier).where(
            Credential.user_id == target_id,
            Credential.type == CredentialType.LOCAL,
        )
    )
    await db.execute(
        update(NotesPolicyAcknowledgment)
        .where(NotesPolicyAcknowledgment.user_id == target_id)
        .values(user_email=email, user_name=target.name)
    )

    await db.delete(target)
    await db.flush()


async def list_all_users(db: AsyncSession) -> list[UserAdminView]:
    """Every user with name, email, and global role — for the admin Users screen.

    Admin-only at the endpoint; the id is returned for the role-change call but is
    display-irrelevant.
    """
    result = await db.execute(
        select(User.id, User.name, User.role, Credential.identifier)
        .outerjoin(
            Credential,
            (Credential.user_id == User.id)
            & (Credential.type == CredentialType.LOCAL),
        )
        .order_by(User.name)
    )
    return [
        UserAdminView(id=user_id, name=name, role=role, email=email)
        for user_id, name, role, email in result.all()
    ]


async def list_members_detailed(
    db: AsyncSession, engagement_id: uuid.UUID
) -> list[MemberDetail]:
    """Members enriched for display: name, email, global role, manager status."""
    result = await db.execute(
        select(EngagementMember, User.name, User.role, Credential.identifier)
        .join(User, User.id == EngagementMember.user_id)
        .outerjoin(
            Credential,
            (Credential.user_id == User.id)
            & (Credential.type == CredentialType.LOCAL),
        )
        .where(EngagementMember.engagement_id == engagement_id)
        .order_by(User.name)
    )
    return [
        MemberDetail(
            user_id=member.user_id,
            name=name,
            email=email,
            role=member.role,
            user_role=user_role,
            is_manager=member.is_manager,
        )
        for member, name, user_role, email in result.all()
    ]


async def search_addable_users(
    db: AsyncSession, engagement_id: uuid.UUID, query: str, limit: int = 20
) -> list[UserSearchResult]:
    """Users matching ``query`` (name or email) who are NOT already members.

    The id is returned for the subsequent add call but is display-irrelevant;
    callers (admins/managers only) surface name + email. Results are capped to
    bound enumeration.
    """
    # The query is literal text: escape LIKE's own wildcards so "%" or "_"
    # match only themselves rather than every user.
    escaped = query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{escaped}%"
    already_members = select(EngagementMember.user_id).where(
        EngagementMember.engagement_id == engagement_id
    )
    result = await db.execute(
        select(User.id, User.name, Credential.identifier)
        .outerjoin(
            Credential,
            (Credential.user_id == User.id)
            & (Credential.type == CredentialType.LOCAL),
        )
        .where(
            User.id.not_in(already_members),
            # Root is never added to a crew, and an unverified account belongs to
            # nobody yet, so neither is offered.
            User.role != UserRole.ROOT,
            User.is_verified.is_(True),
            or_(
                User.name.ilike(pattern, escape="\\"),
                Credential.identifier.ilike(pattern, escape="\\"),
            ),
        )
        .order_by(User.name)
        .limit(limit)
    )
    return [
        UserSearchResult(id=user_id, name=name, email=email)
        for user_id, name, email in result.all()
    ]
