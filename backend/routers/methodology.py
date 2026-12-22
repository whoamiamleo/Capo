"""Methodology and test-case endpoints.

The methodology/test-case catalogue is INSTANCE-WIDE shared state (every engagement
bootstraps its coverage from it), so it belongs to the top instance authority.
READS are open to any authenticated user (the bootstrap dropdown and catalogue
views need them); every MUTATION (create/update/delete on methodologies and test
cases, including chain-edge wiring), the JSON import, and the management usage list
are gated to ROOT (``require_root``) at the chokepoint and audited — uniformly, and
consistent with how instance settings, the registration allowlist, and the audit
log are gated.
"""

from __future__ import annotations

import json
import uuid

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import get_db
from dependencies import get_current_user, require_root
from models.audit import AuditEventType, AuditOutcome
from models.user import User
from schemas.paging import MAX_OFFSET
from schemas.methodology import (
    MethodologyCreate,
    MethodologyImportResult,
    MethodologyRead,
    MethodologyReadWithTestCases,
    MethodologyUpdate,
    MethodologyUsage,
)
from schemas.seed import MethodologySeed
from schemas.test_case import TestCaseCreate, TestCaseRead, TestCaseUpdate
from seeder import lock_catalogue, seed_methodology
from services import audit
from services import methodology as svc

# Cap uploaded methodology files (defense-in-depth on top of the global body-size
# limit); a real methodology is well under this.
_MAX_IMPORT_BYTES = 1 * 1024 * 1024  # 1 MiB


def _seed_error_message(exc: ValidationError) -> str:
    """A compact, human-readable summary of seed-validation failures for a 422."""
    parts: list[str] = []
    for err in exc.errors()[:6]:
        loc = ".".join(str(x) for x in err["loc"])
        parts.append(f"{loc}: {err['msg']}" if loc else err["msg"])
    return "Invalid methodology file — " + "; ".join(parts)

router = APIRouter(tags=["methodology"])


async def _audit_catalogue(
    db: AsyncSession,
    actor: User,
    request: Request,
    *,
    action: str,
    resource: str,
    detail: dict,
) -> None:
    """Record a privileged catalogue mutation to the security audit log."""
    await audit.record_for_user(
        db,
        event_type=AuditEventType.CATALOGUE_CHANGED,
        actor=actor,
        request=request,
        outcome=AuditOutcome.SUCCESS,
        detail={"action": action, "resource": resource, **detail},
    )


# Shared catalogue: reads require authentication only; writes are gated per-route
# to root (see module docstring).
# --- Methodologies ---------------------------------------------------------
methodologies = APIRouter(
    prefix="/methodologies", dependencies=[Depends(get_current_user)]
)


@methodologies.post(
    "", response_model=MethodologyRead, status_code=status.HTTP_201_CREATED
)
async def create_methodology(
    data: MethodologyCreate,
    request: Request,
    actor: User = Depends(require_root),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    methodology = await svc.create_methodology(db, data)
    await _audit_catalogue(
        db, actor, request,
        action="create", resource="methodology",
        detail={
            "id": str(methodology.id),
            "name": methodology.name,
            "version": methodology.version,
        },
    )
    return methodology


@methodologies.post("/import", response_model=MethodologyImportResult)
async def import_methodology(
    request: Request,
    file: UploadFile = File(...),
    confirm: bool = Form(False),
    root: User = Depends(require_root),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MethodologyImportResult:
    """Import a methodology from an uploaded JSON file — ROOT ONLY.

    Importing writes the instance-wide catalogue, so it is gated to root (like
    instance settings / the audit log), not merely instance-admin. The file is
    validated by the SAME ``MethodologySeed`` schema and loaded by the SAME
    ``seed_methodology`` upsert the CLI seeder uses — one code path, no divergent
    import logic. Idempotent + version-aware: re-importing a (name, version)
    UPDATES it (retaining coverage), a new version creates alongside.

    Safety: if the (name, version) already exists AND live engagements have
    bootstrapped from it, the import is refused with 409 + an in-use preview unless
    ``confirm=true`` is sent — so a root user cannot silently clobber a live
    methodology. New or unused methodologies import without friction.
    """
    raw = await file.read()
    if len(raw) > _MAX_IMPORT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Methodology file is too large.",
        )
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        # ValueError covers malformed JSON, bad UTF-8 and integers too long to
        # parse. RecursionError is nesting deeper than the parser allows.
        reason = "it is nested too deeply" if isinstance(exc, RecursionError) else str(exc)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Uploaded file is not valid JSON: {reason}",
        ) from exc

    try:
        seed = MethodologySeed.model_validate(data)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=_seed_error_message(exc),
        ) from exc

    # Serialize with any other catalogue load before deciding create or update.
    await lock_catalogue(db)
    existing = await svc.get_methodology_by_name_version(db, seed.name, seed.version)
    in_use = (
        await svc.count_engagements_using_methodology(db, existing.id) if existing else 0
    )

    # Two-step confirm: never silently clobber a live methodology.
    if existing is not None and in_use > 0 and not confirm:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "requires_confirmation": True,
                "name": seed.name,
                "version": seed.version,
                "in_use_engagements": in_use,
                "message": (
                    f"'{seed.name}' v{seed.version} is already used by {in_use} "
                    f"engagement(s). Existing coverage is retained, but its test "
                    f"cases may change. Re-submit with confirm to proceed."
                ),
            },
        )

    result = await seed_methodology(db, seed)  # validated + upserted (flush; get_db commits)
    status_str = "updated" if existing is not None else "created"

    await _audit_catalogue(
        db, root, request,
        action="import", resource="methodology",
        detail={
            "name": seed.name,
            "version": seed.version,
            "result": status_str,
            "inserted": result.inserted,
            "updated": result.updated,
            "chains": result.chains,
            "in_use_engagements": in_use,
        },
    )
    return MethodologyImportResult(
        status=status_str,
        name=seed.name,
        version=seed.version,
        cases=result.inserted + result.updated,
        inserted=result.inserted,
        updated=result.updated,
        chains=result.chains,
        retained=len(result.retained),
        in_use_engagements=in_use,
    )


@methodologies.get("", response_model=list[MethodologyRead])
async def list_methodologies(
    skip: int = Query(0, ge=0, le=MAX_OFFSET),
    limit: int = Query(100, ge=1, le=settings.MAX_PAGE_LIMIT),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    return await svc.list_methodologies(db, skip=skip, limit=limit)


# Declared BEFORE /{methodology_id} so the literal "usage" isn't parsed as a UUID.
@methodologies.get("/usage", response_model=list[MethodologyUsage])
async def list_methodologies_usage(
    _root: User = Depends(require_root),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Every methodology with its test-case count and engagement-usage count, for
    the root management view. ROOT only (consistent with the rest of the catalogue
    mutating surface); a usage count >0 means the methodology cannot be deleted."""
    return await svc.list_methodologies_with_usage(db)


@methodologies.get("/{methodology_id}", response_model=MethodologyReadWithTestCases)
async def get_methodology(
    methodology_id: uuid.UUID, db: AsyncSession = Depends(get_db, scope="function")
):
    return await svc.get_methodology_with_test_cases(db, methodology_id)


@methodologies.patch("/{methodology_id}", response_model=MethodologyRead)
async def update_methodology(
    methodology_id: uuid.UUID,
    data: MethodologyUpdate,
    request: Request,
    actor: User = Depends(require_root),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    methodology = await svc.update_methodology(db, methodology_id, data)
    await _audit_catalogue(
        db, actor, request,
        action="update", resource="methodology",
        detail={
            "id": str(methodology_id),
            "changes": data.model_dump(mode="json", exclude_unset=True),
        },
    )
    return methodology


@methodologies.delete(
    "/{methodology_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_methodology(
    methodology_id: uuid.UUID,
    request: Request,
    actor: User = Depends(require_root),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    # Load first so the audit record captures the (about-to-vanish) identity.
    methodology = await svc.get_methodology(db, methodology_id)
    detail = {
        "id": str(methodology.id),
        "name": methodology.name,
        "version": methodology.version,
    }
    await svc.delete_methodology(db, methodology_id)
    await _audit_catalogue(
        db, actor, request, action="delete", resource="methodology", detail=detail
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Test cases ------------------------------------------------------------
test_cases = APIRouter(prefix="/test-cases", dependencies=[Depends(get_current_user)])


@test_cases.post("", response_model=TestCaseRead, status_code=status.HTTP_201_CREATED)
async def create_test_case(
    data: TestCaseCreate,
    request: Request,
    actor: User = Depends(require_root),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    test_case = await svc.create_test_case(db, data)
    await _audit_catalogue(
        db, actor, request,
        action="create", resource="test_case",
        detail={
            "id": str(test_case.id),
            "methodology_id": str(data.methodology_id),
            "name": test_case.name,
            "chained_test_case_ids": [str(i) for i in data.chained_test_case_ids],
        },
    )
    return test_case


@test_cases.get("", response_model=list[TestCaseRead])
async def list_test_cases(
    methodology_id: uuid.UUID | None = None,
    category: str | None = Query(default=None, max_length=255),
    skip: int = Query(0, ge=0, le=MAX_OFFSET),
    limit: int = Query(200, ge=1, le=settings.MAX_PAGE_LIMIT),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    return await svc.list_test_cases(
        db,
        methodology_id=methodology_id,
        category=category,
        skip=skip,
        limit=limit,
    )


@test_cases.get("/{test_case_id}", response_model=TestCaseRead)
async def get_test_case(
    test_case_id: uuid.UUID, db: AsyncSession = Depends(get_db, scope="function")
):
    return await svc.get_test_case(db, test_case_id)


@test_cases.patch("/{test_case_id}", response_model=TestCaseRead)
async def update_test_case(
    test_case_id: uuid.UUID,
    data: TestCaseUpdate,
    request: Request,
    actor: User = Depends(require_root),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    test_case = await svc.update_test_case(db, test_case_id, data)
    await _audit_catalogue(
        db, actor, request,
        action="update", resource="test_case",
        detail={
            "id": str(test_case_id),
            "changes": data.model_dump(mode="json", exclude_unset=True),
        },
    )
    return test_case


@test_cases.delete("/{test_case_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_test_case(
    test_case_id: uuid.UUID,
    request: Request,
    actor: User = Depends(require_root),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    # Load first so the audit record captures the (about-to-vanish) identity.
    test_case = await svc.get_test_case(db, test_case_id)
    detail = {
        "id": str(test_case.id),
        "methodology_id": str(test_case.methodology_id),
        "name": test_case.name,
    }
    await svc.delete_test_case(db, test_case_id)
    await _audit_catalogue(
        db, actor, request, action="delete", resource="test_case", detail=detail
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


router.include_router(methodologies)
router.include_router(test_cases)
