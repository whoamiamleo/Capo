"""Service layer for methodologies and their test cases.

Encapsulates persistence logic so routers stay thin. All functions operate on a
caller-provided :class:`AsyncSession` and flush (but do not commit) — commit is
owned by the request-scoped session dependency.
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from sqlalchemy import delete, func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from models.coverage_item import CoverageItem
from models.methodology import Methodology
from models.test_case import TestCase, test_case_chains
from schemas.methodology import MethodologyCreate, MethodologyUpdate
from schemas.test_case import TestCaseCreate, TestCaseUpdate


def _sqlstate(exc: IntegrityError) -> str | None:
    for err in (exc.orig, getattr(exc.orig, "__cause__", None)):
        state = getattr(err, "sqlstate", None)
        if isinstance(state, str):
            return state
    return None


async def _flush_or_conflict(db: AsyncSession, detail: str) -> None:
    """Flush, turning a unique-constraint violation into a clean 409. The
    request transaction is then rolled back by the session dependency.

    Only a unique violation (23505) is a duplicate. A foreign-key violation
    (23503) means something referenced was deleted meanwhile, so it is a 409 that
    says so. Any other integrity error is a bug and is not disguised."""
    try:
        await db.flush()
    except IntegrityError as exc:
        state = _sqlstate(exc)
        if state == "23505":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail) from exc
        if state == "23503":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Something this refers to was removed meanwhile. Reload and try again.",
            ) from exc
        raise


_DUPLICATE_METHODOLOGY = "A methodology with this name and version already exists"
_DUPLICATE_EXTERNAL_ID = "This methodology already has a test case with that id"


# --- Methodologies ---------------------------------------------------------
async def get_methodology_by_name_version(
    db: AsyncSession, name: str, version: str
) -> Methodology | None:
    """The methodology uniquely identified by ``(name, version)``, or None. Used by
    import to tell a create from an update (the seeder's upsert key)."""
    return await db.scalar(
        select(Methodology).where(
            Methodology.name == name, Methodology.version == version
        )
    )


async def count_engagements_using_methodology(
    db: AsyncSession, methodology_id: uuid.UUID
) -> int:
    """How many distinct engagements have bootstrapped coverage from this
    methodology (i.e. hold coverage items for its test cases). >0 means a re-import
    would alter a LIVE methodology, so the import path requires explicit confirm,
    and a delete is BLOCKED (deleting would cascade-destroy those coverage items)."""
    count = await db.scalar(
        select(func.count(func.distinct(CoverageItem.engagement_id)))
        .select_from(CoverageItem)
        .join(TestCase, TestCase.id == CoverageItem.test_case_id)
        .where(TestCase.methodology_id == methodology_id)
    )
    return int(count or 0)


async def list_methodologies_with_usage(db: AsyncSession) -> list[dict]:
    """Every methodology with its test-case count and how many engagements use it —
    for the root/admin management view. Two grouped aggregations merged in Python
    (no per-row N+1)."""
    methodologies = (
        await db.execute(
            select(Methodology).order_by(Methodology.name, Methodology.version)
        )
    ).scalars().all()

    tc_counts = dict(
        (
            await db.execute(
                select(TestCase.methodology_id, func.count()).group_by(
                    TestCase.methodology_id
                )
            )
        ).all()
    )
    usage = dict(
        (
            await db.execute(
                select(
                    TestCase.methodology_id,
                    func.count(func.distinct(CoverageItem.engagement_id)),
                )
                .select_from(TestCase)
                .join(CoverageItem, CoverageItem.test_case_id == TestCase.id)
                .group_by(TestCase.methodology_id)
            )
        ).all()
    )
    return [
        {
            "id": m.id,
            "name": m.name,
            "version": m.version,
            "test_case_count": int(tc_counts.get(m.id, 0)),
            "engagements_using": int(usage.get(m.id, 0)),
        }
        for m in methodologies
    ]



async def create_methodology(db: AsyncSession, data: MethodologyCreate) -> Methodology:
    methodology = Methodology(**data.model_dump())
    db.add(methodology)
    await _flush_or_conflict(db, _DUPLICATE_METHODOLOGY)
    await db.refresh(methodology)
    return methodology


async def get_methodology(db: AsyncSession, methodology_id: uuid.UUID) -> Methodology:
    methodology = await db.get(Methodology, methodology_id)
    if methodology is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Methodology not found",
        )
    return methodology


async def get_methodology_with_test_cases(
    db: AsyncSession, methodology_id: uuid.UUID
) -> Methodology:
    result = await db.execute(
        select(Methodology)
        .where(Methodology.id == methodology_id)
        .options(
            selectinload(Methodology.test_cases).selectinload(
                TestCase.chained_test_cases
            ),
            # Edge rows carry each chain's rationale (see TestCaseRead).
            selectinload(Methodology.test_cases).selectinload(TestCase.chain_edges),
        )
    )
    methodology = result.scalar_one_or_none()
    if methodology is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Methodology not found",
        )
    return methodology


async def list_methodologies(
    db: AsyncSession, skip: int = 0, limit: int = 100
) -> list[Methodology]:
    result = await db.execute(
        select(Methodology)
        .order_by(Methodology.name, Methodology.version, Methodology.id)
        .offset(skip)
        .limit(limit)
    )
    return list(result.scalars().all())


async def update_methodology(
    db: AsyncSession, methodology_id: uuid.UUID, data: MethodologyUpdate
) -> Methodology:
    methodology = await get_methodology(db, methodology_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(methodology, field, value)
    await _flush_or_conflict(db, _DUPLICATE_METHODOLOGY)
    await db.refresh(methodology)
    return methodology


async def delete_methodology(db: AsyncSession, methodology_id: uuid.UUID) -> None:
    """Delete a methodology (cascading to its test cases). BLOCKED at this chokepoint
    if any engagement has bootstrapped from it — deleting would cascade-destroy
    those engagements' coverage items (``coverage_items.test_case_id`` is
    ``ON DELETE CASCADE``). In-use → 409; only unused methodologies are deletable."""
    methodology = await get_methodology(db, methodology_id)
    in_use = await count_engagements_using_methodology(db, methodology_id)
    if in_use > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{in_use} engagement(s) use this methodology; it cannot be deleted."
            ),
        )
    await db.delete(methodology)
    await db.flush()


# --- Test cases ------------------------------------------------------------
async def _validate_chain_targets(
    db: AsyncSession,
    ids: list[uuid.UUID],
    *,
    methodology_id: uuid.UUID,
    source_id: uuid.UUID | None,
) -> list[uuid.UUID]:
    """The same integrity the seeder enforces: every target exists, belongs to
    the source's own methodology, and is not the source itself. Returns the
    de-duplicated target ids in request order."""
    unique = list(dict.fromkeys(ids))
    if not unique:
        return []
    if source_id is not None and source_id in unique:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A test case cannot chain to itself",
        )
    found = dict(
        (
            await db.execute(
                select(TestCase.id, TestCase.methodology_id).where(TestCase.id.in_(unique))
            )
        ).all()
    )
    if len(found) != len(unique):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="One or more chained_test_case_ids do not exist",
        )
    if any(mid != methodology_id for mid in found.values()):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Chained test cases must belong to the same methodology",
        )
    return unique


async def _set_chain_targets(
    db: AsyncSession, source_id: uuid.UUID, targets: list[uuid.UUID]
) -> None:
    """Make the source's outgoing edges exactly ``targets``. Edges that survive
    are left untouched, so their authored rationale is kept. New edges carry no
    rationale, since none was authored for them."""
    current = set(
        (
            await db.scalars(
                select(test_case_chains.c.chained_test_case_id).where(
                    test_case_chains.c.source_test_case_id == source_id
                )
            )
        ).all()
    )
    wanted = set(targets)
    if current - wanted:
        await db.execute(
            delete(test_case_chains).where(
                test_case_chains.c.source_test_case_id == source_id,
                test_case_chains.c.chained_test_case_id.in_(current - wanted),
            )
        )
    new = [t for t in targets if t not in current]
    if new:
        await db.execute(
            insert(test_case_chains),
            [{"source_test_case_id": source_id, "chained_test_case_id": t} for t in new],
        )


async def _load_test_case(db: AsyncSession, test_case_id: uuid.UUID) -> TestCase:
    result = await db.execute(
        select(TestCase)
        .where(TestCase.id == test_case_id)
        .options(
            selectinload(TestCase.chained_test_cases),
            selectinload(TestCase.chain_edges),
        )
    )
    test_case = result.scalar_one_or_none()
    if test_case is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Test case not found",
        )
    return test_case


async def create_test_case(db: AsyncSession, data: TestCaseCreate) -> TestCase:
    # Ensure the parent methodology exists before inserting.
    await get_methodology(db, data.methodology_id)
    targets = await _validate_chain_targets(
        db, data.chained_test_case_ids, methodology_id=data.methodology_id, source_id=None
    )
    payload = data.model_dump(exclude={"chained_test_case_ids"})
    test_case = TestCase(**payload)
    db.add(test_case)
    await _flush_or_conflict(db, _DUPLICATE_EXTERNAL_ID)
    new_id = test_case.id
    await _set_chain_targets(db, new_id, targets)
    db.expire(test_case)
    return await _load_test_case(db, new_id)


async def get_test_case(db: AsyncSession, test_case_id: uuid.UUID) -> TestCase:
    return await _load_test_case(db, test_case_id)


async def list_test_cases(
    db: AsyncSession,
    methodology_id: uuid.UUID | None = None,
    category: str | None = None,
    skip: int = 0,
    limit: int = 200,
) -> list[TestCase]:
    query = select(TestCase).options(
        selectinload(TestCase.chained_test_cases),
        selectinload(TestCase.chain_edges),
    )
    if methodology_id is not None:
        query = query.where(TestCase.methodology_id == methodology_id)
    if category is not None:
        query = query.where(TestCase.category == category)
    # Methodological order: categories then within-category sequence (explicit
    # data), with name as a stable final tiebreaker.
    query = (
        query.order_by(
            TestCase.category_order, TestCase.order_index, TestCase.name, TestCase.id
        )
        .offset(skip)
        .limit(limit)
    )
    result = await db.execute(query)
    return list(result.scalars().all())


async def update_test_case(
    db: AsyncSession, test_case_id: uuid.UUID, data: TestCaseUpdate
) -> TestCase:
    test_case = await _load_test_case(db, test_case_id)
    changes = data.model_dump(exclude_unset=True)
    chained_ids = changes.pop("chained_test_case_ids", None)
    targets = None
    if chained_ids is not None:
        targets = await _validate_chain_targets(
            db, chained_ids, methodology_id=test_case.methodology_id, source_id=test_case.id
        )
    for field, value in changes.items():
        setattr(test_case, field, value)
    await _flush_or_conflict(db, _DUPLICATE_EXTERNAL_ID)
    if targets is not None:
        await _set_chain_targets(db, test_case_id, targets)
    # Reload so the response reflects the edges as written.
    db.expire(test_case)
    return await _load_test_case(db, test_case_id)


async def delete_test_case(db: AsyncSession, test_case_id: uuid.UUID) -> None:
    """Delete a test case. BLOCKED if any engagement holds coverage for it, since
    ``coverage_items.test_case_id`` is ``ON DELETE CASCADE`` and the delete would
    silently destroy live work. Mirrors the methodology delete guard."""
    test_case = await _load_test_case(db, test_case_id)
    in_use = await db.scalar(
        select(func.count(func.distinct(CoverageItem.engagement_id))).where(
            CoverageItem.test_case_id == test_case_id
        )
    )
    if in_use:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{in_use} engagement(s) have coverage for this test case; it cannot be deleted.",
        )
    await db.delete(test_case)
    await db.flush()
