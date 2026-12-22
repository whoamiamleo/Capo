"""Coverage item endpoints.

Every route is membership-gated. ``engagement_id`` is required when listing so a
caller can only ever see one engagement's items (and only if a member of it).
Creating or deleting an item and bootstrapping change the engagement's shape,
so they also need the engagement-manager right. Any member still works the board.
Mutations broadcast the resulting state to that engagement's WebSocket
subscribers.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.encoders import jsonable_encoder
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import get_db
from dependencies import (
    get_current_user,
    require_coverage_item_access,
    require_engagement_manager,
)
from models.coverage_item import CoverageItem
from models.engagement import Engagement
from models.enums import CoverageStatus
from models.user import User
from schemas.paging import MAX_OFFSET
from schemas.chaining import ChainNode
from schemas.coverage_item import (
    CoverageItemCreate,
    CoverageItemRead,
    CoverageItemUpdate,
)
from services import authz
from services import coverage as svc
from services import notes_policy
from websockets.coverage import manager

router = APIRouter(tags=["coverage"])


def _chain_node(item: CoverageItem) -> dict:
    """Build the WS toast node for a finding (test_case must be loaded)."""
    return jsonable_encoder(
        ChainNode(
            coverage_item_id=item.id,
            test_case_id=item.test_case_id,
            external_id=item.test_case.external_id,
            name=item.test_case.name,
        )
    )


async def _ensure_assignee_is_member(
    db: AsyncSession, assigned_to: uuid.UUID | None, engagement_id: uuid.UUID
) -> None:
    """An item may only be assigned to a member of its engagement."""
    if assigned_to is not None and not await authz.is_member(
        db, assigned_to, engagement_id
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Assignee must be a member of the engagement",
        )


CoverageEvent = tuple[uuid.UUID, str, dict]


async def _commit_and_broadcast(db: AsyncSession, events: list[CoverageEvent]) -> None:
    """Make the change durable, *then* notify subscribers.

    WS events must reflect committed state: otherwise a client's event-driven
    refetch can read the pre-commit row (e.g. re-adding an item it just deleted).
    Callers build every payload as a plain dict **before** the commit, while ORM
    attributes are still loaded; nothing touches the session after the commit.
    """
    await db.commit()
    for engagement_id, event, payload in events:
        await manager.broadcast(engagement_id, event, payload)


def _item_event(item: CoverageItem, event: str) -> CoverageEvent:
    read = CoverageItemRead.model_validate(item)
    return (read.engagement_id, event, jsonable_encoder(read))


@router.post(
    "/coverage-items",
    response_model=CoverageItemRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_coverage_item(
    data: CoverageItemCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    # Access first (non-members get 404, no existence leak), then the manager
    # right (403), and only then anything that could reveal existing rows.
    await authz.ensure_access(db, user, data.engagement_id)
    await authz.ensure_manager(db, user, data.engagement_id)
    await _ensure_assignee_is_member(db, data.assigned_to, data.engagement_id)
    if data.notes is not None:  # writing notes requires a policy acknowledgment
        await notes_policy.ensure_can_write_notes(db, user)
    item = await svc.create_coverage_item(db, data)
    read = CoverageItemRead.model_validate(item)
    await _commit_and_broadcast(db, [_item_event(item, "coverage_item.created")])
    return read


@router.get("/coverage-items", response_model=list[CoverageItemRead])
async def list_coverage_items(
    engagement_id: uuid.UUID = Query(...),
    assigned_to: uuid.UUID | None = None,
    status_filter: CoverageStatus | None = Query(default=None, alias="status"),
    skip: int = Query(0, ge=0, le=MAX_OFFSET),
    limit: int = Query(500, ge=1, le=settings.MAX_PAGE_LIMIT),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    await authz.ensure_access(db, user, engagement_id)
    return await svc.list_coverage_items(
        db,
        engagement_id=engagement_id,
        assigned_to=assigned_to,
        status_filter=status_filter,
        skip=skip,
        limit=limit,
    )


@router.get("/coverage-items/{coverage_item_id}", response_model=CoverageItemRead)
async def get_coverage_item(
    item: CoverageItem = Depends(require_coverage_item_access),
):
    return item


@router.patch("/coverage-items/{coverage_item_id}", response_model=CoverageItemRead)
async def update_coverage_item(
    data: CoverageItemUpdate,
    item: CoverageItem = Depends(require_coverage_item_access),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    await _ensure_assignee_is_member(db, data.assigned_to, item.engagement_id)
    # Writing notes requires a current notes-policy acknowledgment (reading is
    # never gated; other fields like status/claim are unaffected).
    if "notes" in data.model_dump(exclude_unset=True):
        await notes_policy.ensure_can_write_notes(db, user)
    # Capture before mutating: only the rising edge of Pwned announces suggestions.
    was_flagged = item.chaining_flag
    updated = await svc.update_coverage_item(db, item.id, data)
    read = CoverageItemRead.model_validate(updated)
    # Build every event payload now, while the session is still loaded; they are
    # broadcast only after the commit below.
    events: list[CoverageEvent] = [_item_event(updated, "coverage_item.updated")]

    if updated.chaining_flag and not was_flagged:
        # Rising edge: tell the crew what this finding points at next. Purely a
        # notification — the suggested cards already exist and are untouched, so
        # there is nothing to create here and nothing to undo on the falling edge.
        suggestions = await svc.chain_suggestions(db, updated.id)
        if suggestions:
            events.append(
                (
                    read.engagement_id,
                    "chain.unlocked",
                    {
                        "source": _chain_node(updated),
                        "suggestions": [_chain_node(s) for s in suggestions],
                    },
                )
            )

    await _commit_and_broadcast(db, events)
    return read


@router.delete(
    "/coverage-items/{coverage_item_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_coverage_item(
    item: CoverageItem = Depends(require_coverage_item_access),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    # Access first (non-members already got 404), then the manager right (403).
    await authz.ensure_manager(db, user, item.engagement_id)
    engagement_id = item.engagement_id
    deleted_id = item.id
    # Delete and commit *before* announcing it, so a client's event-driven refetch
    # can never read the row back.
    await svc.delete_coverage_item(db, deleted_id)
    await _commit_and_broadcast(
        db, [(engagement_id, "coverage_item.deleted", {"id": str(deleted_id)})]
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/engagements/{engagement_id}/coverage/bootstrap",
    response_model=list[CoverageItemRead],
    status_code=status.HTTP_201_CREATED,
)
async def bootstrap_coverage(
    methodology_id: uuid.UUID = Query(...),
    engagement: Engagement = Depends(require_engagement_manager),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Populate an engagement with a coverage item per methodology test case.
    Manager right required."""
    created = await svc.bootstrap_engagement_coverage(
        db, engagement.id, methodology_id
    )
    # Snapshot the response before committing (objects must not be re-read after
    # commit), then announce only once the rows are durable.
    reads = [CoverageItemRead.model_validate(c) for c in created]
    await _commit_and_broadcast(
        db,
        [
            (
                engagement.id,
                "coverage.bootstrapped",
                {"created": len(created), "methodology_id": str(methodology_id)},
            )
        ],
    )
    return reads
