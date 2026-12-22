"""Reusable FastAPI dependencies for authentication and authorization.

These are the chokepoints. Handlers depend on them rather than re-implementing
identity or membership checks. ``authenticate_token`` is shared with the
WebSocket handler so HTTP and WS resolve identity identically.
"""

from __future__ import annotations

import uuid

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from config import settings
from database import get_db
from models.coverage_item import CoverageItem
from models.engagement import Engagement
from models.enums import UserRole
from models.user import User
from security import TokenError, decode_access_token
from services import authz

_UNAUTHENTICATED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Not authenticated",
    headers={"WWW-Authenticate": "Cookie"},
)
_FORBIDDEN_CREATE = HTTPException(
    status_code=status.HTTP_403_FORBIDDEN,
    detail="Creating engagements requires the lead, admin, or root role",
)


async def authenticate_token(db: AsyncSession, token: str | None) -> User | None:
    """Resolve a bearer/cookie token to a live user, or None if invalid.

    Identity is re-resolved from the DB every call (deletion and role changes take
    effect immediately, no token trust). The ``ver`` claim is then checked against
    the loaded user's current ``token_version`` — layered on top of, not replacing,
    the fresh load — so a token minted before the user's last logout is rejected.
    """
    if not token:
        return None
    try:
        claims = decode_access_token(token)
    except TokenError:
        return None
    user = await db.get(User, claims.sub)
    if user is None:
        return None
    # Revocation check: a stale version means the token was invalidated (logout).
    if user.token_version != claims.ver:
        return None
    return user


async def get_current_user(
    request: Request, db: AsyncSession = Depends(get_db, scope="function")
) -> User:
    """Authenticated principal from the session cookie, or 401."""
    token = request.cookies.get(settings.COOKIE_NAME)
    user = await authenticate_token(db, token)
    if user is None:
        raise _UNAUTHENTICATED
    return user


def require_can_create_engagement(
    user: User = Depends(get_current_user),
) -> User:
    """Gate engagement creation to leads, admins, and root; consultants get 403."""
    if user.role not in (UserRole.ROOT, UserRole.ADMIN, UserRole.LEAD):
        raise _FORBIDDEN_CREATE
    return user


def require_root(user: User = Depends(get_current_user)) -> User:
    """Gate root-only actions (instance settings). Root is the sole authority for
    instance configuration; admins and below get 403."""
    if user.role != UserRole.ROOT:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This action requires the root role",
        )
    return user


def require_instance_admin(user: User = Depends(get_current_user)) -> User:
    """Gate instance-admin actions (root or admin), e.g. listing all users."""
    if user.role not in (UserRole.ROOT, UserRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This action requires the admin or root role",
        )
    return user


async def require_engagement_access(
    engagement_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Engagement:
    """Authn + access for routes carrying ``engagement_id`` in the path.

    Returns the engagement so handlers need not re-fetch it. Members and admins
    pass; everyone else gets a 404 (indistinguishable from a non-existent
    engagement, so membership is never leaked).
    """
    engagement = await db.get(Engagement, engagement_id)
    if engagement is None or not await authz.can_access(db, user, engagement_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Engagement not found"
        )
    return engagement


async def require_engagement_manager(
    engagement: Engagement = Depends(require_engagement_access),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Engagement:
    """Member-management gate: layers the manager right on top of access.

    Access is established first (non-members still 404 here, no leak); a member
    who is not a manager is then refused with 403.
    """
    await authz.ensure_manager(db, user, engagement.id)
    return engagement


def require_engagement_deleter(
    engagement: Engagement = Depends(require_engagement_access),
    user: User = Depends(get_current_user),
) -> Engagement:
    """Destructive-delete gate: only the engagement owner or an instance admin/root.

    Access is established first (non-members 404, no leak); a member who is neither
    the owner nor an instance admin is refused with 403.
    """
    if authz.is_instance_admin(user) or (
        engagement.created_by == user.id and authz.can_own(user)
    ):
        return engagement
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only the engagement owner or an admin may delete it",
    )


def require_engagement_owner_or_admin(
    engagement: Engagement = Depends(require_engagement_access),
    user: User = Depends(get_current_user),
) -> Engagement:
    """High-authority engagement gate: only the owner or an instance admin/root.

    Used for ownership transfer. Access is established first (non-members 404, no
    existence leak); a member who is neither the owner nor an admin/root is then
    refused with 403 — nobody else can initiate a transfer.
    """
    if authz.is_instance_admin(user) or (
        engagement.created_by == user.id and authz.can_own(user)
    ):
        return engagement
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Only the engagement owner or an admin may transfer ownership",
    )


async def require_coverage_item_access(
    coverage_item_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> CoverageItem:
    """Authn + access for routes carrying ``coverage_item_id`` in the path.

    Resolves the child object up to its engagement and enforces access there
    (member or admin), returning the loaded item (linked items eagerly loaded).
    """
    result = await db.execute(
        select(CoverageItem)
        .where(CoverageItem.id == coverage_item_id)
        .options(selectinload(CoverageItem.linked_coverage_items))
    )
    item = result.scalar_one_or_none()
    if item is None or not await authz.can_access(db, user, item.engagement_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Coverage item not found"
        )
    return item
