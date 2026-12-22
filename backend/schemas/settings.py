"""Schemas for the root-only instance settings surface.

One real setting today (notes-policy enablement). New instance settings are added
as fields here and on the model — not as a speculative dynamic framework.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from schemas.text import DisplayName


class InstanceSettingsRead(BaseModel):
    """Instance-wide, root-managed settings."""

    notes_policy_enabled: bool
    allowed_registration_domains: list[str]
    # Explicit-email allowlist (may be empty). Registration is permitted when an
    # email matches an allowed domain OR is one of these exact addresses.
    allowed_registration_emails: list[str]
    # Instance-wide company name (single-tenant). Null until set — via the host CLI
    # (`manage create-root` / `set-company`) or this root-only Settings surface.
    company: str | None = None


class InstanceSettingsUpdate(BaseModel):
    """Full replacement of the mutable instance settings."""

    notes_policy_enabled: bool
    # The domain allowlist. MAY be empty — an empty list closes the domain path
    # (registration is then closed unless an address is on the email allowlist).
    # Every element is strictly validated / normalized server-side; a malformed
    # element is rejected (never persisted), so "close it" means an explicitly
    # empty list, not garbage. Required in the payload (this PUT is a full replace,
    # so a caller cannot omit it and silently wipe the allowlist).
    allowed_registration_domains: list[str]
    # Optional: omitted → leave the email allowlist unchanged (non-destructive, so
    # a notes-policy/domains PUT never silently wipes it). May be empty (unlike
    # domains). Each element strictly validated/normalized server-side.
    allowed_registration_emails: list[str] | None = None


class CompanyUpdate(BaseModel):
    """Set the instance-wide company name (root-only). The service strips + enforces
    non-empty / max-length authoritatively; these bounds reject the obvious cases
    early with a field-level error."""

    company: DisplayName = Field(..., min_length=1, max_length=255)


class RegistrationDomainAdd(BaseModel):
    """Add ONE allowed registration domain (structured, one at a time — no blob)."""

    domain: str = Field(..., min_length=1, max_length=253)


class RegistrationEmailAdd(BaseModel):
    """Add ONE allowed registration email address (structured, one at a time)."""

    email: str = Field(..., min_length=3, max_length=320)
