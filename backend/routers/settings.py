"""Root-only instance settings.

The first UI-driven instance configuration surface. Reading and writing the
settings is gated to root at the chokepoint (``require_root``) — the UI hides the
screen from non-root, but the server is the boundary. Today this exposes a single
real setting (notes-policy enablement); more are added as fields, not framework.

Note: whether the notes policy is enforced is *also* surfaced to every user via
``GET /notes-policy`` (so clients know to show the gate). That read is intentional
and unprivileged; this settings surface — which is where the value is *changed* —
is the root-only one.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import get_db
from dependencies import require_root
from models.audit import AuditEventType, AuditOutcome
from models.user import User
from schemas.settings import (
    CompanyUpdate,
    InstanceSettingsRead,
    InstanceSettingsUpdate,
    RegistrationDomainAdd,
    RegistrationEmailAdd,
)
from services import audit, instance_config

router = APIRouter(prefix="/settings", tags=["settings"])

_MAIL_REQUIRED = HTTPException(
    status_code=status.HTTP_409_CONFLICT,
    detail=(
        "Set up SMTP before opening registration. New accounts are activated by an "
        "emailed link, and this instance cannot send email."
    ),
)


def _require_mail_to_open_registration() -> None:
    """Opening registration on a production instance without SMTP would create
    accounts nobody can activate. Closing it is always allowed."""
    if settings.registration_mail_missing():
        raise _MAIL_REQUIRED


async def _current_settings(db: AsyncSession) -> InstanceSettingsRead:
    return InstanceSettingsRead(
        notes_policy_enabled=await instance_config.get_notes_policy_enabled(db),
        allowed_registration_domains=(
            await instance_config.get_allowed_registration_domains(db)
        ),
        allowed_registration_emails=(
            await instance_config.get_allowed_registration_emails(db)
        ),
        company=await instance_config.get_company(db),
    )


@router.get("", response_model=InstanceSettingsRead)
async def read_settings(
    _root: User = Depends(require_root),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> InstanceSettingsRead:
    return await _current_settings(db)


@router.put("", response_model=InstanceSettingsRead)
async def update_settings(
    payload: InstanceSettingsUpdate,
    request: Request,
    root: User = Depends(require_root),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> InstanceSettingsRead:
    # Lock first, so "before" and the edit see the same row.
    await instance_config.lock(db)
    before = await _current_settings(db)
    if payload.notes_policy_enabled is not None:
        await instance_config.set_notes_policy_enabled(db, payload.notes_policy_enabled)
    try:
        # Omitted → leave unchanged. Provided (including empty) → replace.
        if payload.allowed_registration_domains is not None:
            await instance_config.set_allowed_registration_domains(
                db, payload.allowed_registration_domains
            )
        if payload.allowed_registration_emails is not None:
            await instance_config.set_allowed_registration_emails(
                db, payload.allowed_registration_emails
            )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    after = await _current_settings(db)
    opened = set(after.allowed_registration_domains) - set(before.allowed_registration_domains)
    opened |= set(after.allowed_registration_emails) - set(before.allowed_registration_emails)
    if opened:
        _require_mail_to_open_registration()

    # Record only the settings that actually changed (old→new), governance audit.
    changes: dict[str, dict] = {}
    if before.notes_policy_enabled != after.notes_policy_enabled:
        changes["notes_policy_enabled"] = {
            "old": before.notes_policy_enabled,
            "new": after.notes_policy_enabled,
        }
    if before.allowed_registration_domains != after.allowed_registration_domains:
        changes["allowed_registration_domains"] = {
            "old": before.allowed_registration_domains,
            "new": after.allowed_registration_domains,
        }
    if before.allowed_registration_emails != after.allowed_registration_emails:
        changes["allowed_registration_emails"] = {
            "old": before.allowed_registration_emails,
            "new": after.allowed_registration_emails,
        }
    if changes:
        await audit.record_for_user(
            db,
            event_type=AuditEventType.SETTINGS_CHANGED,
            actor=root,
            request=request,
            outcome=AuditOutcome.SUCCESS,
            detail={"changed": changes},
        )
    return after


# --- Instance company name (root-only; live-editable, CLI-consistent) --------
@router.put("/company", response_model=InstanceSettingsRead)
async def update_company(
    payload: CompanyUpdate,
    request: Request,
    root: User = Depends(require_root),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> InstanceSettingsRead:
    """Set the instance-wide company name from the running app. Root-only (enforced
    here at the chokepoint). Writes the SAME instance-config row the host CLI
    `set-company` writes, through the same validating service — one source of
    truth. Malformed (blank / over-long) → 422."""
    before = await instance_config.get_company(db)
    try:
        await instance_config.set_company(db, payload.company)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    after = await instance_config.get_company(db)
    if before != after:
        await audit.record_for_user(
            db,
            event_type=AuditEventType.SETTINGS_CHANGED,
            actor=root,
            request=request,
            outcome=AuditOutcome.SUCCESS,
            detail={"changed": {"company": {"old": before, "new": after}}},
        )
    return await _current_settings(db)


# --- Allowed registration domains: structured add/remove (one at a time) -----
@router.post("/registration-domains", response_model=InstanceSettingsRead)
async def add_registration_domain(
    payload: RegistrationDomainAdd,
    request: Request,
    root: User = Depends(require_root),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> InstanceSettingsRead:
    """Add ONE allowed registration domain, validated + normalized server-side
    with the same logic registration uses. Malformed → 422; duplicate → 409."""
    _require_mail_to_open_registration()
    try:
        added = await instance_config.add_allowed_registration_domain(db, payload.domain)
    except instance_config.AlreadyListed as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    await audit.record_for_user(
        db,
        event_type=AuditEventType.SETTINGS_CHANGED,
        actor=root,
        request=request,
        outcome=AuditOutcome.SUCCESS,
        detail={"added_registration_domain": added},
    )
    return await _current_settings(db)


@router.delete("/registration-domains/{domain}", response_model=InstanceSettingsRead)
async def remove_registration_domain(
    domain: str,
    request: Request,
    root: User = Depends(require_root),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> InstanceSettingsRead:
    """Remove ONE allowed registration domain. Not present → 404. The domain
    allowlist MAY be emptied (no last-entry constraint) — emptying both allowlists
    just closes registration, a valid state."""
    try:
        removed = await instance_config.remove_allowed_registration_domain(db, domain)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    await audit.record_for_user(
        db,
        event_type=AuditEventType.SETTINGS_CHANGED,
        actor=root,
        request=request,
        outcome=AuditOutcome.SUCCESS,
        detail={"removed_registration_domain": removed},
    )
    return await _current_settings(db)


# --- Allowed registration emails: structured add/remove (one at a time) ------
@router.post("/registration-emails", response_model=InstanceSettingsRead)
async def add_registration_email(
    payload: RegistrationEmailAdd,
    request: Request,
    root: User = Depends(require_root),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> InstanceSettingsRead:
    """Add ONE allowed registration email, validated + normalized server-side with
    the same spoof-resistant parse registration uses. Malformed → 422; duplicate →
    409."""
    _require_mail_to_open_registration()
    try:
        added = await instance_config.add_allowed_registration_email(db, payload.email)
    except instance_config.AlreadyListed as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    await audit.record_for_user(
        db,
        event_type=AuditEventType.SETTINGS_CHANGED,
        actor=root,
        request=request,
        outcome=AuditOutcome.SUCCESS,
        detail={"added_registration_email": added},
    )
    return await _current_settings(db)


@router.delete("/registration-emails", response_model=InstanceSettingsRead)
async def remove_registration_email(
    request: Request,
    # A query parameter, not a path segment: an address may legally hold a "/",
    # which a path segment cannot carry.
    email: str = Query(..., min_length=1, max_length=320),
    root: User = Depends(require_root),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> InstanceSettingsRead:
    """Remove ONE allowed registration email. Not present → 404. The email
    allowlist may be emptied (no last-entry constraint, unlike domains)."""
    try:
        removed = await instance_config.remove_allowed_registration_email(db, email)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    await audit.record_for_user(
        db,
        event_type=AuditEventType.SETTINGS_CHANGED,
        actor=root,
        request=request,
        outcome=AuditOutcome.SUCCESS,
        detail={"removed_registration_email": removed},
    )
    return await _current_settings(db)
