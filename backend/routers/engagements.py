"""Engagement CRUD + membership management.

Access is membership-based: listing returns only the caller's engagements (an
admin sees them all), and every single-engagement route is gated by at least
``require_engagement_access`` (member or instance admin/root). Creating an
engagement requires the lead or admin global role and records the creator as both
owner (``created_by``) and the engagement's first manager. Reconfiguring the
engagement (PATCH) and member-management routes additionally require the
engagement-manager right (``require_engagement_manager``); delete and ownership
transfer require the owner or an instance admin/root.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import get_db
from dependencies import (
    get_current_user,
    require_can_create_engagement,
    require_engagement_access,
    require_engagement_deleter,
    require_engagement_manager,
    require_engagement_owner_or_admin,
)
from models.audit import AuditEventType, AuditOutcome
from models.engagement import Engagement
from models.enums import EngagementRole
from models.user import User
from schemas.paging import MAX_OFFSET
from schemas.engagement import (
    EngagementCreate,
    EngagementRead,
    EngagementTransfer,
    EngagementUpdate,
)
from schemas.membership import MemberAdd, MemberDetail, MemberRead
from schemas.user import UserSearchResult
from services import audit, authz
from services import coverage as coverage_service

router = APIRouter(prefix="/engagements", tags=["engagements"])


async def _audit_engagement_change(
    db: AsyncSession,
    request: Request,
    *,
    event_type: AuditEventType,
    actor: User,
    engagement_id: uuid.UUID,
    client_name: str,
    target_id: uuid.UUID | None = None,
) -> None:
    """Commit the change, then record it.

    The audit write runs in its own session, so committing first means a record
    only ever describes a change that is durable. A change that fails or is
    refused never reaches this point and leaves no success record.
    """
    target = await db.get(User, target_id) if target_id else None
    target_email = await audit.email_for(db, target_id) if target_id else None
    actor_email = await audit.email_for(db, actor.id)
    await db.commit()
    await audit.record(
        event_type=event_type,
        actor_id=actor.id,
        actor_email=actor_email,
        actor_name=actor.name,
        target_id=target_id,
        target_email=target_email,
        target_name=target.name if target else None,
        outcome=AuditOutcome.SUCCESS,
        source_ip=audit.client_ip(request),
        detail={"engagement_id": str(engagement_id), "client_name": client_name},
    )


@router.post("", response_model=EngagementRead, status_code=status.HTTP_201_CREATED)
async def create_engagement(
    data: EngagementCreate,
    user: User = Depends(require_can_create_engagement),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Engagement:
    engagement = Engagement(**data.model_dump(), created_by=user.id)
    db.add(engagement)
    await db.flush()
    # The creator is the first member, a lead, and the seed manager.
    await authz.add_member(
        db, engagement.id, user.id, role=EngagementRole.LEAD, is_manager=True
    )
    await db.refresh(engagement)
    return engagement


@router.get("", response_model=list[EngagementRead])
async def list_engagements(
    skip: int = Query(0, ge=0, le=MAX_OFFSET),
    limit: int = Query(100, ge=1, le=settings.MAX_PAGE_LIMIT),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[Engagement]:
    query = select(Engagement).order_by(Engagement.created_at.desc(), Engagement.id)
    # Root/admins see the whole instance; everyone else only their memberships
    # (which, for a creator, includes the engagements they created).
    if not authz.is_instance_admin(user):
        member_ids = await authz.member_engagement_ids(db, user.id)
        if not member_ids:
            return []
        query = query.where(Engagement.id.in_(member_ids))
    result = await db.execute(query.offset(skip).limit(limit))
    return list(result.scalars().all())


@router.get("/{engagement_id}", response_model=EngagementRead)
async def get_engagement(
    engagement: Engagement = Depends(require_engagement_access),
) -> Engagement:
    return engagement


@router.patch("/{engagement_id}", response_model=EngagementRead)
async def update_engagement(
    data: EngagementUpdate,
    engagement: Engagement = Depends(require_engagement_manager),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Engagement:
    """Edit engagement configuration (scope, dates, status, budget, coverage goal,
    …). This reconfigures the engagement itself, so it is a MANAGER-level action
    (``require_engagement_manager`` — owner/engagement-manager or instance
    admin/root), not something any working member may do. Non-members still 404
    (no existence leak); a member without the manager right gets 403.
    """
    changes = data.model_dump(exclude_unset=True)
    # Validate the range the engagement will actually have: a new date checked
    # against the stored other end, not only against the request.
    start = changes.get("start_date", engagement.start_date)
    end = changes.get("end_date", engagement.end_date)
    if start and end and end < start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="end_date must not be before start_date",
        )
    for field, value in changes.items():
        setattr(engagement, field, value)
    await db.flush()
    await db.refresh(engagement)
    return engagement


@router.delete("/{engagement_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_engagement(
    request: Request,
    engagement: Engagement = Depends(require_engagement_deleter),
    actor: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Hard-delete an engagement and, by DB cascade, its memberships and coverage
    items. Owner or instance admin/root only. Audited."""
    engagement_id, client_name = engagement.id, engagement.client_name
    await db.delete(engagement)
    await db.flush()
    await _audit_engagement_change(
        db,
        request,
        event_type=AuditEventType.ENGAGEMENT_DELETED,
        actor=actor,
        engagement_id=engagement_id,
        client_name=client_name,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{engagement_id}/transfer", response_model=EngagementRead)
async def transfer_ownership(
    data: EngagementTransfer,
    request: Request,
    engagement: Engagement = Depends(require_engagement_owner_or_admin),
    actor: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Engagement:
    """Transfer engagement ownership to an existing, eligible member.

    Actor must be the current owner or an instance admin/root
    (``require_engagement_owner_or_admin``). Target eligibility (member + able to
    own) and the owner invariant are enforced in ``authz.transfer_ownership``.
    Records an ``ownership_transferred`` audit event on success. This is the
    in-app path that unblocks deleting a user who owns engagements.
    """
    # Snapshot the outgoing owner for the audit trail before the move.
    old_owner_id = engagement.created_by
    old_owner = await db.get(User, old_owner_id) if old_owner_id else None
    old_owner_email = await audit.email_for(db, old_owner_id)

    updated = await authz.transfer_ownership(db, engagement, data.new_owner_id)

    new_owner = await db.get(User, updated.created_by)
    actor_email = await audit.email_for(db, actor.id)
    new_owner_email = await audit.email_for(db, updated.created_by)
    # Commit before recording, so the record only ever describes a durable change.
    await db.commit()
    await audit.record(
        event_type=AuditEventType.OWNERSHIP_TRANSFERRED,
        actor_id=actor.id,
        actor_email=actor_email,
        actor_name=actor.name,
        target_id=updated.created_by,
        target_email=new_owner_email,
        target_name=new_owner.name if new_owner else None,
        outcome=AuditOutcome.SUCCESS,
        source_ip=audit.client_ip(request),
        detail={
            "engagement_id": str(updated.id),
            "client_name": updated.client_name,
            "old_owner_name": old_owner.name if old_owner else None,
            "old_owner_email": old_owner_email,
            "new_owner_name": new_owner.name if new_owner else None,
            "new_owner_email": new_owner_email,
        },
    )
    return updated


@router.get("/{engagement_id}/coverage-summary")
async def coverage_summary(
    engagement: Engagement = Depends(require_engagement_access),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    return await coverage_service.coverage_summary(db, engagement.id)


# --- Membership ------------------------------------------------------------
# Reading the roster is available to any member (require_engagement_access);
# mutating it (add/remove, grant/revoke manager) requires the manager right
# (require_engagement_manager — admins and engagement managers only).
@router.get("/{engagement_id}/members", response_model=list[MemberDetail])
async def list_members(
    engagement: Engagement = Depends(require_engagement_access),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    # Any member may view the roster (name/email/role/manager status).
    return await authz.list_members_detailed(db, engagement.id)


@router.get("/{engagement_id}/member-search", response_model=list[UserSearchResult])
async def search_members(
    q: str = Query(..., min_length=1, max_length=255),
    engagement: Engagement = Depends(require_engagement_manager),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Find users to add — admins/engagement-managers only (require_engagement_manager).

    Excludes current members, root and unverified accounts; returns name + email
    (+ id for the add call). At least three characters are required, so the
    directory cannot be walked one letter at a time.
    """
    if len(q.strip()) < 3:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Type at least three characters to search",
        )
    return await authz.search_addable_users(db, engagement.id, q)


@router.post(
    "/{engagement_id}/members",
    response_model=MemberRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_member(
    data: MemberAdd,
    request: Request,
    engagement: Engagement = Depends(require_engagement_manager),
    actor: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    # Adding a member never confers management — that is a separate, explicit
    # grant (PUT .../manager), even for a global lead.
    already = await authz.is_member(db, data.user_id, engagement.id)
    membership = await authz.add_member(db, engagement.id, data.user_id, role=data.role)
    if not already:
        await _audit_engagement_change(
            db,
            request,
            event_type=AuditEventType.MEMBER_ADDED,
            actor=actor,
            engagement_id=engagement.id,
            client_name=engagement.client_name,
            target_id=data.user_id,
        )
    return membership


@router.delete(
    "/{engagement_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def remove_member(
    user_id: uuid.UUID,
    request: Request,
    engagement: Engagement = Depends(require_engagement_manager),
    actor: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    await authz.remove_member(db, engagement.id, user_id, actor=actor)
    await _audit_engagement_change(
        db,
        request,
        event_type=AuditEventType.MEMBER_REMOVED,
        actor=actor,
        engagement_id=engagement.id,
        client_name=engagement.client_name,
        target_id=user_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/{engagement_id}/members/{user_id}/manager", response_model=MemberRead)
async def grant_manager(
    user_id: uuid.UUID,
    request: Request,
    engagement: Engagement = Depends(require_engagement_manager),
    actor: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Grant the engagement-manager right to an existing (lead) member. Audited
    when it changes something."""
    membership, changed = await authz.set_manager(
        db, engagement.id, user_id, grant=True, actor=actor
    )
    if not changed:
        return membership
    await _audit_engagement_change(
        db,
        request,
        event_type=AuditEventType.MANAGER_GRANTED,
        actor=actor,
        engagement_id=engagement.id,
        client_name=engagement.client_name,
        target_id=user_id,
    )
    return membership


@router.delete(
    "/{engagement_id}/members/{user_id}/manager", response_model=MemberRead
)
async def revoke_manager(
    user_id: uuid.UUID,
    request: Request,
    engagement: Engagement = Depends(require_engagement_manager),
    actor: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Revoke the engagement-manager right from a member. Audited when it changes
    something."""
    membership, changed = await authz.set_manager(
        db, engagement.id, user_id, grant=False, actor=actor
    )
    if not changed:
        return membership
    await _audit_engagement_change(
        db,
        request,
        event_type=AuditEventType.MANAGER_REVOKED,
        actor=actor,
        engagement_id=engagement.id,
        client_name=engagement.client_name,
        target_id=user_id,
    )
    return membership
