"""User endpoints.

Accounts are created through the auth endpoints, so there is no user-creation
route here. All routes require authentication; a user may read the directory
(to pick engagement members) and edit their own profile.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from dependencies import get_current_user, require_instance_admin
from models.audit import AuditEventType, AuditOutcome
from models.user import User
from schemas.user import UserAdminView, UserRead, UserRoleUpdate, UserSelfUpdate
from services import audit, authz

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserRead)
async def get_me(user: User = Depends(get_current_user)) -> User:
    return user


@router.patch("/me", response_model=UserRead)
async def update_me(
    data: UserSelfUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    await db.flush()
    await db.refresh(user)
    return user


@router.patch("/{user_id}/role", response_model=UserRead)
async def set_user_role(
    user_id: uuid.UUID,
    data: UserRoleUpdate,
    request: Request,
    actor: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    """Assign a user's global role.

    The hierarchy is enforced at the chokepoint (``authz.assign_user_role``):
    only root may assign/revoke admin; admins/root may assign lead/consultant;
    nobody changes their own role; root is immutable and never network-assignable.
    """
    before = await db.get(User, user_id)
    old_role = before.role.value if before else None
    updated = await authz.assign_user_role(db, actor, user_id, data.role)
    actor_email = await audit.email_for(db, actor.id)
    target_email = await audit.email_for(db, updated.id)
    # Commit before recording, so the record only ever describes a durable change.
    await db.commit()
    await audit.record(
        event_type=AuditEventType.ROLE_CHANGE,
        actor_id=actor.id,
        actor_email=actor_email,
        actor_name=actor.name,
        target_id=updated.id,
        target_email=target_email,
        target_name=updated.name,
        outcome=AuditOutcome.SUCCESS,
        source_ip=audit.client_ip(request),
        detail={"old_role": old_role, "new_role": updated.role.value},
    )
    return updated


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: uuid.UUID,
    request: Request,
    actor: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Delete a user.

    The hierarchy, self-lockout guard, root immutability, owned-engagement block,
    and referential/forensic handling are all enforced at the chokepoint
    (``authz.delete_user``) — the UI only mirrors permissions.
    """
    # Snapshot target identity BEFORE deletion so the audit record is attributable.
    target = await db.get(User, user_id)
    target_email = await audit.email_for(db, user_id)
    target_name = target.name if target else None
    await authz.delete_user(db, actor, user_id)
    actor_email = await audit.email_for(db, actor.id)
    await db.commit()
    await audit.record(
        event_type=AuditEventType.USER_DELETED,
        actor_id=actor.id,
        actor_email=actor_email,
        actor_name=actor.name,
        target_id=user_id,
        target_email=target_email,
        target_name=target_name,
        outcome=AuditOutcome.SUCCESS,
        source_ip=audit.client_ip(request),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("", response_model=list[UserAdminView])
async def list_users(
    _admin: User = Depends(require_instance_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """List every user (name, email, role) for the admin Users screen.

    Admin/root only — closing the old any-authenticated-user enumeration surface.
    """
    return await authz.list_all_users(db)


@router.get("/{user_id}", response_model=UserRead)
async def get_user(
    user_id: uuid.UUID,
    _admin: User = Depends(require_instance_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> User:
    """Read one user's profile — admin/root only, consistent with the directory
    list (``GET /users``). A non-admin has no need to resolve arbitrary users by id
    (member identities come from the engagement roster), so this closes the last
    any-authenticated-user profile-lookup surface."""
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return user
