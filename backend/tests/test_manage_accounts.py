"""Host-CLI account management (the no-SMTP recovery path).

Two things are being asserted throughout: the commands actually work end to end
against the real API (a printed link is worth nothing if it does not resolve), and
they reuse the application's own machinery rather than a second implementation —
same tokens, same policy, same role invariant.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select

from config import settings
from helpers import set_verified, user_id_for
from models.credential import Credential
from models.email_verification import EmailVerificationToken
from models.enums import UserRole
from models.password_reset import PasswordResetToken
from models.user import User
from security import hash_token

API = settings.API_PREFIX
PW = "correct-horse-battery-staple"
NEW_PW = "an-entirely-different-passphrase"


def _email() -> str:
    return f"{uuid.uuid4().hex}@crew.internal"


def _link_from(capsys) -> str:
    """The URL the command printed, as an operator would copy it."""
    out = capsys.readouterr().out
    for word in out.split():
        if word.startswith("http"):
            return word
    raise AssertionError(f"no link printed:\n{out}")


async def _register_verified(client, email: str, password: str = PW) -> str:
    r = await client.post(
        f"{API}/auth/register", json={"name": "x", "email": email, "password": password}
    )
    assert r.status_code == 201, r.text
    user_id = await user_id_for(email)
    await set_verified(user_id)
    return user_id


# --- reset-link -------------------------------------------------------------
async def test_reset_link_resolves_and_sets_the_password(client, capsys):
    """The printed link is a real reset link: it works through the normal API."""
    import manage

    email = _email()
    await _register_verified(client, email)

    await manage._reset_link_command(email)
    token = _link_from(capsys).split("token=", 1)[1]

    r = await client.post(
        f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PW}
    )
    assert r.status_code == 200, r.text
    assert (
        await client.post(f"{API}/auth/login", json={"email": email, "password": NEW_PW})
    ).status_code == 200


async def test_reset_link_token_is_hashed_and_single_use(client, capsys, db_session):
    import manage

    email = _email()
    user_id = await _register_verified(client, email)
    await manage._reset_link_command(email)
    token = _link_from(capsys).split("token=", 1)[1]

    # Same guarantee as the emailed flow: only the hash is stored.
    row = (
        await db_session.execute(
            select(PasswordResetToken).where(
                PasswordResetToken.user_id == uuid.UUID(user_id)
            )
        )
    ).scalar_one()
    assert row.token_hash == hash_token(token) != token

    first = await client.post(
        f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": NEW_PW}
    )
    assert first.status_code == 200
    second = await client.post(
        f"{API}/auth/password-reset/confirm",
        json={"token": token, "new_password": "a-third-good-passphrase"},
    )
    assert second.status_code == 400  # single use, exactly as the email flow


async def test_reset_link_reissue_invalidates_the_previous(client, capsys):
    import manage

    email = _email()
    await _register_verified(client, email)
    await manage._reset_link_command(email)
    old = _link_from(capsys).split("token=", 1)[1]
    await manage._reset_link_command(email)
    _link_from(capsys)  # the replacement

    r = await client.post(
        f"{API}/auth/password-reset/confirm", json={"token": old, "new_password": NEW_PW}
    )
    assert r.status_code == 400


async def test_reset_link_warns_when_the_account_cannot_sign_in_anyway(client, capsys):
    """Honest about the outcome: a new password does not help an unverified account."""
    import manage

    email = _email()
    await client.post(
        f"{API}/auth/register", json={"name": "x", "email": email, "password": PW}
    )  # not verified
    await manage._reset_link_command(email)
    captured = capsys.readouterr()
    assert "http" in captured.out  # the link is still issued
    assert "not verified" in captured.err
    assert "verify-link" in captured.err  # points at the fix


async def test_reset_link_unknown_email_is_a_clear_error(client):
    import manage
    import pytest

    with pytest.raises(ValueError, match="No account found"):
        await manage._reset_link_command(_email())


# --- verify-link ------------------------------------------------------------
async def test_verify_link_verifies_the_account(client, capsys, db_session):
    import manage

    email = _email()
    await client.post(
        f"{API}/auth/register", json={"name": "x", "email": email, "password": PW}
    )
    user_id = uuid.UUID(await user_id_for(email))
    # Unverified accounts cannot sign in.
    assert (
        await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    ).status_code == 401

    await manage._verify_link_command(email)
    token = _link_from(capsys).split("token=", 1)[1]

    assert (
        await client.post(f"{API}/auth/verify-email", json={"token": token, "password": PW})
    ).status_code == 200
    db_session.expire_all()
    assert (await db_session.get(User, user_id)).is_verified is True
    assert (
        await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    ).status_code == 200


async def test_verify_link_token_is_hashed(client, capsys, db_session):
    import manage

    email = _email()
    await client.post(
        f"{API}/auth/register", json={"name": "x", "email": email, "password": PW}
    )
    await manage._verify_link_command(email)
    token = _link_from(capsys).split("token=", 1)[1]

    row = (
        await db_session.execute(
            select(EmailVerificationToken).where(
                EmailVerificationToken.user_id == uuid.UUID(await user_id_for(email))
            )
        )
    ).scalar_one()
    assert row.token_hash == hash_token(token) != token


async def test_verify_link_is_a_no_op_for_a_verified_account(client, capsys):
    import manage

    email = _email()
    await _register_verified(client, email)
    await manage._verify_link_command(email)
    out = capsys.readouterr().out
    assert "already verified" in out
    assert "http" not in out  # no pointless token minted


# --- set-password -----------------------------------------------------------
async def test_set_password_sets_it_and_evicts_sessions(client, make_user, db_session):
    import manage

    user = await make_user()
    assert (await user.client.get(f"{API}/auth/me")).status_code == 200
    before = (await db_session.get(User, uuid.UUID(user.id))).token_version

    await manage._set_password_command(user.email, NEW_PW)

    # Same contract as a reset: existing sessions die.
    assert (await user.client.get(f"{API}/auth/me")).status_code == 401
    db_session.expire_all()
    assert (await db_session.get(User, uuid.UUID(user.id))).token_version == before + 1

    assert (
        await client.post(f"{API}/auth/login", json={"email": user.email, "password": user.password})
    ).status_code == 401
    assert (
        await client.post(f"{API}/auth/login", json={"email": user.email, "password": NEW_PW})
    ).status_code == 200


async def test_set_password_enforces_the_shared_policy(client, make_user, db_session):
    """THE policy, not a CLI copy of it — this is what drifted before."""
    import manage
    import pytest

    user = await make_user()
    for bad in ("short", "password123456"):
        with pytest.raises(ValueError):
            await manage._set_password_command(user.email, bad)

    # Nothing was written by a rejected attempt.
    db_session.expire_all()
    assert (
        await client.post(
            f"{API}/auth/login", json={"email": user.email, "password": user.password}
        )
    ).status_code == 200


async def test_set_password_unknown_email_is_a_clear_error():
    import manage
    import pytest

    with pytest.raises(ValueError, match="No account found"):
        await manage._set_password_command(_email(), NEW_PW)


# --- create-user ------------------------------------------------------------
async def test_create_user_makes_a_working_account(client, capsys, db_session):
    """One command, and the account can sign in — no email round-trip."""
    import manage

    email = _email()
    await manage._create_user_command(email, PW, None)
    assert "can sign in now" in capsys.readouterr().out

    r = await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    assert r.json()["role"] == "consultant"


async def test_create_user_is_pre_verified(db_session, capsys):
    import manage

    email = _email()
    await manage._create_user_command(email, PW, None)
    capsys.readouterr()

    cred = (
        await db_session.execute(
            select(Credential).where(Credential.identifier == email)
        )
    ).scalar_one()
    user = await db_session.get(User, cred.user_id)
    assert user.is_verified is True


async def test_create_user_mints_consultants_only(db_session, capsys):
    """No privilege escalation through the CLI: there is no role argument, and the
    role is not taken from anywhere. create-root is the only path to root."""
    import inspect

    import manage

    email = _email()
    await manage._create_user_command(email, PW, None)
    capsys.readouterr()

    cred = (
        await db_session.execute(
            select(Credential).where(Credential.identifier == email)
        )
    ).scalar_one()
    assert (await db_session.get(User, cred.user_id)).role == UserRole.CONSULTANT
    # Statically: nothing in the signature could ask for another role.
    assert "role" not in inspect.signature(manage.create_user).parameters


async def test_create_user_rejects_a_duplicate_email(capsys):
    import manage
    import pytest

    email = _email()
    await manage._create_user_command(email, PW, None)
    capsys.readouterr()

    with pytest.raises(ValueError, match="already exists"):
        await manage._create_user_command(email, NEW_PW, None)


async def test_create_user_enforces_the_shared_policy(capsys):
    import manage
    import pytest

    for bad in ("short", "password123456"):
        with pytest.raises(ValueError):
            await manage._create_user_command(_email(), bad, None)


async def test_create_user_bypasses_the_registration_allowlist_deliberately(client, capsys):
    """Root provisioning its own users is not asking the allowlist for permission.
    Self-service registration for the same address would be refused."""
    import manage

    email = f"{uuid.uuid4().hex}@not-on-the-allowlist.example.com"

    denied = await client.post(
        f"{API}/auth/register", json={"name": "x", "email": email, "password": PW}
    )
    assert denied.status_code == 403  # the allowlist holds on the network path

    await manage._create_user_command(email, PW, None)
    capsys.readouterr()
    assert (
        await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    ).status_code == 200


async def test_create_user_names_from_the_email_or_the_flag(db_session, capsys):
    import manage

    email = _email()
    await manage._create_user_command(email, PW, "Given Name")
    capsys.readouterr()
    cred = (
        await db_session.execute(select(Credential).where(Credential.identifier == email))
    ).scalar_one()
    assert (await db_session.get(User, cred.user_id)).name == "Given Name"


# --- The CLI is not an API --------------------------------------------------
async def test_none_of_this_is_reachable_over_the_network(client, make_user):
    """The authorisation boundary for these commands is shell access to the box.
    There is no endpoint, for root or anyone else."""
    root = await make_user(role="admin")
    for path in (
        "/manage/create-user",
        "/manage/set-password",
        "/manage/reset-link",
        "/manage/verify-link",
        "/auth/create-user",
        "/auth/set-password",
        "/users/set-password",
    ):
        r = await root.client.post(f"{API}{path}", json={"email": "x@crew.internal"})
        # 404 = no such path. 405 = a path pattern matched (e.g. /users/{user_id})
        # but there is no POST handler behind it. Neither is an exposed command;
        # anything else would mean one of these grew an endpoint.
        assert r.status_code in (404, 405), f"{path} is exposed: {r.status_code}"


async def test_no_route_mentions_the_cli_commands():
    """Static: no router ever grew one of these.

    Read from the OpenAPI schema, NOT `app.routes`. This FastAPI wraps every
    included router in an opaque `_IncludedRouter` with no `.path`, so scanning
    app.routes for path strings sees only /docs, /healthz and friends — zero API
    routes. The earlier version of this test did exactly that and so asserted
    against an empty set: it would have passed while /auth/create-user was live.
    The assertion below is anchored on a real endpoint to keep it honest.
    """
    from main import app

    paths = set(app.openapi()["paths"])
    # If this fails, the enumeration is broken again and the rest proves nothing.
    assert any("auth/login" in p for p in paths), "route enumeration is not seeing the API"

    for word in ("set-password", "create-user", "reset-link", "verify-link", "create-root"):
        offenders = [p for p in paths if word in p]
        assert not offenders, f"{word} is routed: {offenders}"


# --- The policy is shared, not copied ---------------------------------------
def test_manage_carries_no_copy_of_the_password_rule():
    """The rule lived here too and drifted. It must resolve to the API's rule.

    Parsed, not grepped. The earlier version matched source TEXT, which is wrong in
    both directions: a comment mentioning is_common_password would fail it, and
    `assert "validate_new_password" in body` was satisfied by any mention at all.

    What this proves is that the FORK has not come back — no second length rule
    declared here, no direct denylist call, the shared validator imported and
    actually invoked. It does NOT prove every command enforces the policy; that is
    the job of the behavioural tests (test_set_password_enforces_the_shared_policy,
    test_create_user_enforces_the_shared_policy, and
    test_role_provisioning::test_create_root_rejects_weak_password), which fail if
    any single path stops validating.
    """
    import ast
    import pathlib

    tree = ast.parse((pathlib.Path(__file__).resolve().parent.parent / "manage.py").read_text())

    assigned = {
        t.id
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        for t in n.targets
        if isinstance(t, ast.Name)
    }
    assert "MIN_PASSWORD_LENGTH" not in assigned, "manage.py declares its own length rule"

    called = {
        n.func.id if isinstance(n.func, ast.Name) else n.func.attr
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, (ast.Name, ast.Attribute))
    }
    assert "is_common_password" not in called, "manage.py calls the denylist directly"
    # Actually CALLED, not merely mentioned: this is the whole point of the test.
    assert "validate_new_password" in called, "manage.py never applies the shared policy"

    imported = {
        n.module
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom) and n.module
    }
    assert "schemas.auth" in imported


def test_manage_hand_rolls_no_crypto():
    """Tokens and hashes come from the shared primitives, not from here.

    Asserted against the module's IMPORTS rather than its text: the docstring
    mentions argon2id when explaining what create-root writes, and a guard that
    cannot tell prose from code is a guard that fires on its own comments."""
    import ast
    import pathlib

    tree = ast.parse((pathlib.Path(__file__).resolve().parent.parent / "manage.py").read_text())
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)

    for crypto in ("hashlib", "secrets"):
        assert crypto not in imported, f"manage.py rolls its own {crypto}"
    assert not any(m.startswith("argon2") for m in imported), "manage.py hashes directly"
    # It reaches for the shared ones instead.
    assert "security" in imported
