"""Instance-level configuration access (single-tenant company name)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models.instance_config import SINGLETON_ID, InstanceConfig
from services.registration import (
    normalize_domain,
    normalize_domain_strict,
    normalize_domains,
    normalize_domains_strict,
    normalize_email,
    normalize_email_strict,
    normalize_emails,
    normalize_emails_strict,
)


class AlreadyListed(ValueError):
    """The value is already in the allowlist (a conflict, not malformed input)."""


async def _locked_row(db: AsyncSession) -> InstanceConfig:
    """The singleton row, created if missing, locked FOR UPDATE until the
    transaction ends. Every write goes through it, so two writers on a fresh
    instance cannot both insert the row, and two read-modify-write edits of an
    allowlist cannot overwrite each other."""
    await db.execute(
        pg_insert(InstanceConfig).values(id=SINGLETON_ID).on_conflict_do_nothing(index_elements=["id"])
    )
    return (
        await db.execute(
            select(InstanceConfig)
            .where(InstanceConfig.id == SINGLETON_ID)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def lock(db: AsyncSession) -> None:
    """Hold the settings row until the transaction ends (see ``_locked_row``)."""
    await _locked_row(db)


async def get_company(db: AsyncSession) -> str | None:
    """The configured company, or None if it has never been set.

    Read-only and create-free: a missing row simply means "unset", so the read
    path never crashes on a fresh instance.
    """
    row = await db.get(InstanceConfig, SINGLETON_ID)
    return row.company if row else None


COMPANY_MAX_LENGTH = 255


async def set_company(db: AsyncSession, company: str) -> InstanceConfig:
    """Create or update the singleton config row's company.

    This is the SINGLE validation gate shared by both the host CLI
    (``manage create-root`` / ``set-company``) and the root Settings endpoint, so
    the two paths stay consistent. The name is stripped, must be non-empty, and at
    most 255 chars (the column width); a violation raises ``ValueError`` with a
    clear message — a blank or over-long name can never be persisted by any path."""
    cleaned = company.strip()
    if not cleaned:
        raise ValueError("Company name must not be empty.")
    if len(cleaned) > COMPANY_MAX_LENGTH:
        raise ValueError(
            f"Company name must be at most {COMPANY_MAX_LENGTH} characters."
        )
    row = await _locked_row(db)
    row.company = cleaned
    await db.flush()
    return row


async def get_notes_policy_enabled(db: AsyncSession) -> bool:
    """Whether the notes-usage policy is enforced.

    Read-only and create-free: a missing row means a fresh instance, which
    defaults to enabled (locked down) — never crashes on first read.
    """
    row = await db.get(InstanceConfig, SINGLETON_ID)
    return row.notes_policy_enabled if row else True


async def set_notes_policy_enabled(db: AsyncSession, enabled: bool) -> InstanceConfig:
    """Create or update the singleton config row's notes-policy enablement."""
    row = await _locked_row(db)
    row.notes_policy_enabled = enabled
    await db.flush()
    return row


async def get_allowed_registration_domains(db: AsyncSession) -> list[str]:
    """The normalized registration-domain allowlist (may be EMPTY = registration
    closed). Always returns normalized (IDNA/lowercase) domains.

    Resolution order:
      1. The DB value if root has ever configured it — AUTHORITATIVE even when
         empty (root explicitly emptying the list means "close registration").
      2. Otherwise the deployer's env fallback (``REGISTRATION_ALLOWED_DOMAINS``),
         which may itself be empty.
      3. Otherwise empty. There is NO built-in default domain: a fresh, unconfigured
         instance starts with an empty allowlist (registration closed), never a
         pre-populated real domain."""
    row = await db.get(InstanceConfig, SINGLETON_ID)
    stored = row.allowed_registration_domains if row else None
    if stored is not None:
        # Root has configured the allowlist (possibly to empty = closed).
        return normalize_domains(stored)
    # Never configured in-DB → deployer env fallback (may be empty). No default.
    env = settings.REGISTRATION_ALLOWED_DOMAINS.strip()
    if env:
        return normalize_domains(env.split(","))
    return []


async def set_allowed_registration_domains(
    db: AsyncSession, domains: list[str]
) -> InstanceConfig:
    """Create or update the singleton config row's registration allowlist.

    Every element is STRICTLY normalized (IDNA/lowercase, de-duped) and a malformed
    element RAISES ``ValueError``, so a bad domain can never be persisted (whether
    via the granular add/remove path or a raw list PUT). An empty list is allowed
    and closes domain-based registration."""
    normalized = normalize_domains_strict(domains)
    row = await _locked_row(db)
    row.allowed_registration_domains = normalized
    await db.flush()
    return row


async def add_allowed_registration_domain(
    db: AsyncSession, domain: str
) -> str:
    """Add ONE domain to the allowlist (validated + normalized individually).

    Raises ``ValueError`` on a malformed domain and ``AlreadyListed`` on a
    duplicate. Materializes the current *effective* list (DB → env) into the DB so
    the first edit makes the allowlist explicit. Returns the normalized domain."""
    normalized = normalize_domain_strict(domain)  # raises on malformed
    await _locked_row(db)  # held until commit: no lost update
    current = await get_allowed_registration_domains(db)
    if normalized in current:
        raise AlreadyListed(f"'{normalized}' is already in the allowlist")
    await set_allowed_registration_domains(db, [*current, normalized])
    return normalized


async def remove_allowed_registration_domain(
    db: AsyncSession, domain: str
) -> str:
    """Remove ONE domain from the allowlist. Raises ``ValueError`` if it is not
    present. The allowlist MAY become empty — emptying both allowlists simply
    closes registration (a valid state), so there is no last-entry constraint.
    Returns the normalized domain removed."""
    target = normalize_domain(domain) or domain.strip().lower()
    await _locked_row(db)  # held until commit: no lost update
    current = await get_allowed_registration_domains(db)
    if target not in current:
        raise ValueError(f"'{target}' is not in the allowlist")
    remaining = [d for d in current if d != target]
    await set_allowed_registration_domains(db, remaining)
    return target


# --- Explicit-email allowlist ---------------------------------------------
async def get_allowed_registration_emails(db: AsyncSession) -> list[str]:
    """The normalized explicit-email allowlist (may be empty).

    Unlike domains there is NO env/default fallback: an unset value means "no
    addresses individually allowed" — registration is then governed by the domain
    allowlist alone (and is closed if that is empty too)."""
    row = await db.get(InstanceConfig, SINGLETON_ID)
    stored = row.allowed_registration_emails if row else None
    return normalize_emails(stored) if stored else []


async def set_allowed_registration_emails(
    db: AsyncSession, emails: list[str]
) -> InstanceConfig:
    """Create or update the singleton config row's email allowlist.

    Every element is STRICTLY normalized (IDNA/lowercase, de-duped) and a malformed
    element RAISES ``ValueError`` — a bad address can never be persisted. An EMPTY
    list is allowed (the email allowlist may legitimately be empty)."""
    normalized = normalize_emails_strict(emails)
    row = await _locked_row(db)
    row.allowed_registration_emails = normalized
    await db.flush()
    return row


async def add_allowed_registration_email(db: AsyncSession, email: str) -> str:
    """Add ONE address to the allowlist (validated + normalized individually).

    Raises ``ValueError`` on a malformed address and ``AlreadyListed`` on a
    duplicate. Returns the normalized address."""
    normalized = normalize_email_strict(email)  # raises on malformed
    await _locked_row(db)  # held until commit: no lost update
    current = await get_allowed_registration_emails(db)
    if normalized in current:
        raise AlreadyListed(f"'{normalized}' is already in the allowlist")
    await set_allowed_registration_emails(db, [*current, normalized])
    return normalized


async def remove_allowed_registration_email(db: AsyncSession, email: str) -> str:
    """Remove ONE address from the allowlist. Raises ``ValueError`` if it is not
    present. No last-entry constraint — the email allowlist may become empty.
    Returns the normalized address removed."""
    target = normalize_email(email) or email.strip().lower()
    await _locked_row(db)  # held until commit: no lost update
    current = await get_allowed_registration_emails(db)
    if target not in current:
        raise ValueError(f"'{target}' is not in the allowlist")
    remaining = [e for e in current if e != target]
    await set_allowed_registration_emails(db, remaining)
    return target
