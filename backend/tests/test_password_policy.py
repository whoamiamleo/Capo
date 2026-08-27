"""Password policy: 12-char floor + common/breached denylist (no complexity rules).

The denylist is enforced server-side in the SAME places as the length floor —
the RegisterRequest schema and create-root — and is offline/bundled."""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from config import settings
from schemas.auth import RegisterRequest
from services.password_policy import is_common_password

API = settings.API_PREFIX
STRONG = "correct-horse-battery-staple"  # 12+, not on the denylist


def _reg(**over):
    body = {"name": "x", "email": f"{uuid.uuid4().hex}@crew.internal", "password": STRONG}
    body.update(over)
    return body


# --- The denylist primitive ------------------------------------------------
def test_denylist_matches_case_insensitively():
    assert is_common_password("password1234")
    assert is_common_password("PASSWORD1234")  # case-insensitive
    assert is_common_password("  Password1234  ")  # trimmed
    assert not is_common_password(STRONG)


# --- Schema validator (registration) ---------------------------------------
def test_schema_rejects_common_password():
    with pytest.raises(ValidationError, match="too common"):
        RegisterRequest(**_reg(password="password1234"))


def test_schema_still_enforces_12_char_floor():
    with pytest.raises(ValidationError):
        RegisterRequest(**_reg(password="short"))  # < 12 chars


def test_schema_accepts_strong_password():
    assert RegisterRequest(**_reg(password=STRONG)).password == STRONG


# --- Registration endpoint (server-side) -----------------------------------
async def test_registration_endpoint_rejects_common_password(client):
    r = await client.post(f"{API}/auth/register", json=_reg(password="password1234"))
    assert r.status_code == 422


async def test_registration_endpoint_accepts_strong_password(client):
    r = await client.post(f"{API}/auth/register", json=_reg(password="a-fresh-unguessable-passphrase-42"))
    assert r.status_code == 201


# --- create-root path -------------------------------------------------------
async def test_create_root_rejects_common_password(db_session, root_env):
    from manage import create_root

    with pytest.raises(ValueError, match="too common"):
        await create_root(db_session, "root@crew.internal", "password1234")


async def test_create_root_accepts_strong_password(db_session, root_env):
    from manage import create_root

    user, created = await create_root(db_session, "root@crew.internal", STRONG)
    await db_session.commit()
    assert created is True and user.role.value == "root"
