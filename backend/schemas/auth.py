"""Schemas for authentication endpoints."""

from __future__ import annotations

from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    TypeAdapter,
    ValidationError,
)

from schemas.text import DisplayName
from schemas.user import UserRead


def _reject_common_password(value: str) -> str:
    # Local import avoids pulling the services layer at schema import time.
    from services.password_policy import is_common_password

    if not value.strip() or len(set(value)) == 1:
        raise ValueError("password cannot be blank or one repeated character")
    if is_common_password(value):
        raise ValueError("password is too common — choose a stronger one")
    return value


# THE password rule, in one place. Every path that sets a password — registration,
# reset, change — annotates with this, so the policy cannot hold on one route and
# quietly not on another. 12-char minimum (length only, no character-class rules,
# per NIST SP 800-63B) plus the common/breached denylist.
NewPassword = Annotated[
    str,
    Field(min_length=12, max_length=128),
    AfterValidator(_reject_common_password),
]

_new_password = TypeAdapter(NewPassword)


def validate_new_password(value: str) -> str:
    """Apply THE password policy outside a request body, raising ``ValueError``.

    The host CLI sets passwords too, and it used to carry its own copy of the rule
    — a `MIN_PASSWORD_LENGTH = 12` and its own denylist call, which is exactly how
    the policy drifts into two policies that disagree. This validates against the
    same annotated type the API uses, so there is one rule and one place to change
    it.
    """
    try:
        return _new_password.validate_python(value)
    except ValidationError as exc:
        # Surface the first failure in the CLI's voice rather than pydantic's dump.
        raise ValueError(exc.errors()[0]["msg"].removeprefix("Value error, ")) from exc


class RegisterRequest(BaseModel):
    # Role is intentionally absent and unaccepted: a user's role is never
    # client-settable. Registration ALWAYS mints a consultant (see
    # services.auth.register_local_user); any role above consultant is assigned
    # only by an admin via the admin-only role-management endpoint. `extra=forbid`
    # makes a smuggled `role` (or any unknown field) a loud 422 rather than a
    # silently-ignored escalation attempt.
    model_config = ConfigDict(extra="forbid")

    name: DisplayName = Field(..., min_length=1, max_length=255)
    email: EmailStr = Field(..., max_length=320)
    password: NewPassword


class LoginRequest(BaseModel):
    email: EmailStr = Field(..., max_length=320)
    password: str = Field(..., min_length=1, max_length=128)


class ResendVerificationRequest(BaseModel):
    """Request a fresh verification email. The response is always generic — see the
    router — so this never reveals whether the address has an account."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(..., max_length=320)


class VerifyEmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(..., min_length=1, max_length=512)
    # The password chosen at registration. A link alone proves only that someone
    # can read the inbox; requiring the password too means an attacker who
    # registers someone else's address cannot have the owner activate it.
    password: str = Field(..., min_length=1, max_length=128)


class PasswordResetRequest(BaseModel):
    """Ask for a reset link. The response is always generic — see the router — so
    this never reveals whether the address has an account."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(..., max_length=320)


class PasswordResetConfirmRequest(BaseModel):
    """Set a new password using an emailed token. The token is the ONLY authority
    here: there is no user id or email in this body to point at someone else."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(..., min_length=1, max_length=512)
    new_password: NewPassword


class ChangePasswordRequest(BaseModel):
    """Change your own password while signed in. `current_password` is validated
    against the stored hash, not by length or policy — it is a proof, not a new
    secret, and rejecting a wrongly-shaped one here would leak that it is wrong."""

    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: NewPassword


class MessageResponse(BaseModel):
    detail: str


class MeResponse(UserRead):
    """The authenticated principal."""
