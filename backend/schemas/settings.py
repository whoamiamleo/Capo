"""Schemas for the root-only instance settings surface.

One real setting today (notes-policy enablement). New instance settings are added
as fields here and on the model — not as a speculative dynamic framework.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

from schemas.partial import reject_explicit_nulls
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
    """A partial edit of the mutable instance settings.

    A field left out is left unchanged, so a screen that edits one setting never
    writes back a stale copy of the others (re-sending an old allowlist could
    reopen registration). Each allowlist, when sent, replaces the stored one. It
    may be empty, which closes that path. Every element is strictly validated and
    normalized server-side. An explicit null is refused. Other keys (such as
    ``company`` from a round-tripped read) are ignored. The company has its own
    endpoint.
    """

    notes_policy_enabled: bool | None = None
    allowed_registration_domains: list[str] | None = None
    allowed_registration_emails: list[str] | None = None

    @model_validator(mode="after")
    def _no_nulls(self) -> "InstanceSettingsUpdate":
        reject_explicit_nulls(
            self,
            ("notes_policy_enabled", "allowed_registration_domains", "allowed_registration_emails"),
        )
        return self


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
