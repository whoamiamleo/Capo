"""Service layer for coverage items.

Handles the (engagement, test_case) coverage state that the crew updates in real
time, including bootstrapping coverage for an engagement from a methodology and
producing a simple status summary.
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from models.coverage_item import CoverageItem
from models.engagement import Engagement
from models.enums import CoverageStatus
from models.test_case import TestCase
from schemas.coverage_item import CoverageItemCreate, CoverageItemUpdate


async def _load_coverage_item(
    db: AsyncSession, coverage_item_id: uuid.UUID
) -> CoverageItem:
    result = await db.execute(
        select(CoverageItem)
        .where(CoverageItem.id == coverage_item_id)
        .options(
            selectinload(CoverageItem.linked_coverage_items),
            selectinload(CoverageItem.test_case),
        )
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Coverage item not found",
        )
    return item


async def _ensure_engagement(db: AsyncSession, engagement_id: uuid.UUID) -> Engagement:
    """The engagement, held FOR SHARE until the transaction ends. Cards can then
    be added without racing a delete: a delete in progress is waited for (and
    this answers 404), and a delete that comes later waits for these cards."""
    engagement = (
        await db.execute(
            select(Engagement)
            .where(Engagement.id == engagement_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if engagement is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Engagement not found",
        )
    return engagement


async def create_coverage_item(
    db: AsyncSession, data: CoverageItemCreate
) -> CoverageItem:
    await _ensure_engagement(db, data.engagement_id)
    if await db.get(TestCase, data.test_case_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Test case not found",
        )
    item = CoverageItem(**data.model_dump(exclude_unset=True))
    db.add(item)
    try:
        await db.flush()
    except IntegrityError as exc:  # unique (engagement, test_case) violation
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Coverage item already exists for this engagement/test case",
        ) from exc
    return await _load_coverage_item(db, item.id)


async def bootstrap_engagement_coverage(
    db: AsyncSession, engagement_id: uuid.UUID, methodology_id: uuid.UUID
) -> list[CoverageItem]:
    """Create a coverage item for every test case in a methodology.

    Existing items (same engagement/test case) are left untouched so this is
    safe to call repeatedly, e.g. after extending a methodology.
    """
    await _ensure_engagement(db, engagement_id)

    test_case_ids = (
        await db.execute(
            select(TestCase.id).where(TestCase.methodology_id == methodology_id)
        )
    ).scalars().all()
    if not test_case_ids:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Methodology has no test cases (or does not exist)",
        )

    # ON CONFLICT DO NOTHING on (engagement, test case): a card that already
    # exists, including one a concurrent bootstrap or create just added, is left
    # alone instead of failing the whole request.
    created_ids = list(
        (
            await db.execute(
                pg_insert(CoverageItem)
                .values(
                    [
                        {
                            "id": uuid.uuid4(),
                            "engagement_id": engagement_id,
                            "test_case_id": test_case_id,
                            "status": CoverageStatus.NOT_STARTED,
                        }
                        for test_case_id in test_case_ids
                    ]
                )
                .on_conflict_do_nothing(index_elements=["engagement_id", "test_case_id"])
                .returning(CoverageItem.id)
            )
        )
        .scalars()
        .all()
    )
    if not created_ids:
        return []

    # Re-select with the relationship eagerly loaded so the response can be
    # serialised without triggering async lazy-loads.
    result = await db.execute(
        select(CoverageItem)
        .where(CoverageItem.id.in_(created_ids))
        .options(selectinload(CoverageItem.linked_coverage_items))
        .order_by(CoverageItem.timestamp.desc())
    )
    return list(result.scalars().all())


async def list_coverage_items(
    db: AsyncSession,
    engagement_id: uuid.UUID | None = None,
    assigned_to: uuid.UUID | None = None,
    status_filter: CoverageStatus | None = None,
    skip: int = 0,
    limit: int = 500,
) -> list[CoverageItem]:
    query = select(CoverageItem).options(
        selectinload(CoverageItem.linked_coverage_items)
    )
    if engagement_id is not None:
        query = query.where(CoverageItem.engagement_id == engagement_id)
    if assigned_to is not None:
        query = query.where(CoverageItem.assigned_to == assigned_to)
    if status_filter is not None:
        query = query.where(CoverageItem.status == status_filter)
    # Ordered by creation, which never changes, with id breaking ties (a
    # bootstrap creates many rows at once). The order is total and stable, so a
    # card edited while the board is read page by page stays where it was, and
    # paging never repeats or skips a row. (The activity timestamp changes on
    # every edit, so it would move cards between pages mid-read.)
    query = query.order_by(CoverageItem.created_at, CoverageItem.id).offset(skip).limit(limit)
    result = await db.execute(query)
    return list(result.scalars().all())


async def update_coverage_item(
    db: AsyncSession, coverage_item_id: uuid.UUID, data: CoverageItemUpdate
) -> CoverageItem:
    item = await _load_coverage_item(db, coverage_item_id)
    changes = data.model_dump(exclude_unset=True)
    linked_ids = changes.pop("linked_coverage_item_ids", None)

    if "assigned_to" in changes and changes["assigned_to"] is not None:
        from models.user import User  # local import avoids cycle at module load

        if await db.get(User, changes["assigned_to"]) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Assignee user not found",
            )

    for field, value in changes.items():
        setattr(item, field, value)

    if linked_ids is not None:
        if coverage_item_id in linked_ids:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="A coverage item cannot be linked to itself",
            )
        # Only this engagement's items are looked up, so an id from another
        # engagement and an id that does not exist get the same answer.
        result = await db.execute(
            select(CoverageItem).where(
                CoverageItem.id.in_(linked_ids),
                CoverageItem.engagement_id == item.engagement_id,
            )
        )
        linked = list(result.scalars().all())
        if len(linked) != len(set(linked_ids)):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Linked coverage items must exist in this engagement",
            )
        item.linked_coverage_items = linked

    await db.flush()
    return await _load_coverage_item(db, item.id)


async def delete_coverage_item(db: AsyncSession, coverage_item_id: uuid.UUID) -> None:
    item = await _load_coverage_item(db, coverage_item_id)
    await db.delete(item)
    await db.flush()


async def chain_suggestions(
    db: AsyncSession, source_id: uuid.UUID
) -> list[CoverageItem]:
    """The coverage items a Pwned finding suggests looking at next.

    A suggestion is nothing more than the source test case's outgoing chain edges
    resolved to the *existing* single card for each target in the same engagement.
    Nothing is created: chains point at cards, they do not make them. That is why
    there is no cycle guard here — a suggestion list is one hop, and a cycle in
    the graph just means two cards suggest each other, which is finite and true.

    A target with no card in this engagement (its methodology was never
    bootstrapped here) is skipped: there is nothing to suggest looking at.
    """
    result = await db.execute(
        select(CoverageItem)
        .where(CoverageItem.id == source_id)
        .options(
            selectinload(CoverageItem.test_case).selectinload(
                TestCase.chained_test_cases
            )
        )
    )
    source = result.scalar_one_or_none()
    if source is None:
        return []

    target_ids = [chained.id for chained in source.test_case.chained_test_cases]
    if not target_ids:
        return []

    targets = await db.execute(
        select(CoverageItem)
        .where(
            CoverageItem.engagement_id == source.engagement_id,
            CoverageItem.test_case_id.in_(target_ids),
        )
        .options(selectinload(CoverageItem.test_case))
    )
    by_test_case = {item.test_case_id: item for item in targets.scalars().all()}
    return [by_test_case[tid] for tid in target_ids if tid in by_test_case]


async def coverage_summary(db: AsyncSession, engagement_id: uuid.UUID) -> dict:
    """Methodology completion for an engagement.

    One card per test case means the denominator simply *is* the methodology size
    — there are no chain occurrences that could inflate it.
    """
    await _ensure_engagement(db, engagement_id)

    result = await db.execute(
        select(CoverageItem.status, func.count())
        .where(CoverageItem.engagement_id == engagement_id)
        .group_by(CoverageItem.status)
    )
    counts = {s.value: 0 for s in CoverageStatus}
    total = 0
    for item_status, count in result.all():
        key = item_status.value if hasattr(item_status, "value") else str(item_status)
        counts[key] = count
        total += count

    # Completion excludes not-applicable items from the denominator.
    applicable = total - counts[CoverageStatus.NOT_APPLICABLE.value]
    completed = counts[CoverageStatus.COMPLETED.value]
    percent = round((completed / applicable) * 100, 2) if applicable else 0.0

    return {
        "engagement_id": str(engagement_id),
        "total": total,
        "by_status": counts,
        "completion_percent": percent,
    }
