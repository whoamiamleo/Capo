"""Host-only management commands.

Run on the host/container shell by whoever controls the deployment — never
reachable over the network. There is no API surface for any of this: the CLI IS
the authorisation boundary, and it is shell access to the box.

``create-root`` is the sole way the single root account comes into existence:

    python -m manage create-root <email>

It prompts for a password (entered twice), then — if no root exists — writes one
account with the ``root`` role and a local argon2id credential. If a root already
exists it NEVER creates a second: it resets that root's password instead (and
only for the root's own email; root identity is immutable). There is no email
special-casing anywhere in the application, and no network/registration path can
mint root or admin. After bootstrap, root assigns admins, and admins/root assign
lead/consultant, through the role-management endpoint.

The account-management commands exist so a self-hosted instance with NO SMTP is
still fully operable — otherwise a user who cannot receive mail is unrecoverable:

    python -m manage reset-link <email>      # mint + print a password-reset link
    python -m manage verify-link <email>     # mint + print a verification link
    python -m manage set-password <email>    # set a password directly
    python -m manage create-user <email>     # create a working consultant account

They mint REAL tokens through the same machinery the email flows use — hashed at
rest, single-use, expiring — and simply print the link instead of mailing it. The
delivery channel changes; the token does not. Handing a link to someone out of
band is the operator's business, exactly as it is when they read it out of a mail
server's log.

Everything here reuses the application's own code: the shared password policy
(``schemas.auth.validate_new_password``), the shared token primitives, and the
same role invariant registration uses. This module previously carried its OWN copy
of the password rule, which is how a policy becomes two policies that disagree.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import AsyncSessionLocal
from models.credential import Credential
from models.enums import CredentialType, UserRole
from models.user import User
from schemas.auth import validate_new_password
from security import hash_password
from services import sessions
from services.auth import _normalise_identifier


async def create_root(
    db: AsyncSession, email: str, password: str
) -> tuple[User, bool]:
    """Create the single root, or reset the existing root's password.

    Returns ``(user, created)``. The "exactly one root, forever" invariant lives
    here: this is the ONLY path that can mint root, and it can never mint a
    second. If a root already exists, this resets its password and refuses any
    other email (root identity is immutable). Raises ``ValueError`` on a too-short
    password or a mismatched email when a root already exists.
    """
    validate_new_password(password)  # THE policy — the same one the API applies
    identifier = _normalise_identifier(email)

    existing_root = (
        await db.execute(select(User).where(User.role == UserRole.ROOT))
    ).scalars().first()

    if existing_root is not None:
        # A root already exists — never create a second. Reset its password only,
        # and only for the root's own email (its identity is immutable).
        root_cred = (
            await db.execute(
                select(Credential).where(
                    Credential.type == CredentialType.LOCAL,
                    Credential.user_id == existing_root.id,
                )
            )
        ).scalars().first()
        root_email = root_cred.identifier if root_cred else None
        if root_email is not None and identifier != root_email:
            raise ValueError(
                f"A root already exists ({root_email}). Re-run with that email to "
                "reset its password; a second root cannot be created."
            )
        if root_cred is None:
            db.add(
                Credential(
                    user_id=existing_root.id,
                    type=CredentialType.LOCAL,
                    identifier=identifier,
                    secret=hash_password(password),
                )
            )
        else:
            root_cred.secret = hash_password(password)
        # Recovery after a compromise is the reason this path exists, so it ends
        # every root session and any reset link the way a password reset does.
        await sessions.password_changed(db, existing_root)
        await db.flush()
        return existing_root, False

    # No root yet — establish the single root. If the email already belongs to an
    # account, promote it; otherwise create a fresh one.
    credential = (
        await db.execute(
            select(Credential).where(
                Credential.type == CredentialType.LOCAL,
                func.lower(Credential.identifier) == identifier,
            )
        )
    ).scalar_one_or_none()

    if credential is not None:
        user = await db.get(User, credential.user_id)
        user.role = UserRole.ROOT
        # Root is provisioned out-of-band by the host operator and must be
        # immediately usable — no email-verification round-trip.
        user.is_verified = True
        credential.secret = hash_password(password)
        # Sessions and links from before the promotion belong to the old password.
        await sessions.password_changed(db, user)
    else:
        user = User(
            name=identifier.split("@", 1)[0] or "root",
            role=UserRole.ROOT,
            is_verified=True,
        )
        db.add(user)
        await db.flush()
        db.add(
            Credential(
                user_id=user.id,
                type=CredentialType.LOCAL,
                identifier=identifier,
                secret=hash_password(password),
            )
        )
    await db.flush()
    return user, True


def _prompt_password(label: str = "New root password") -> str:
    """Prompt for a password twice (no echo), enforcing THE shared policy."""
    for _ in range(3):
        pw = getpass.getpass(f"{label}: ")
        try:
            validate_new_password(pw)
        except ValueError as exc:
            print(f"{exc}.", file=sys.stderr)
            continue
        if pw != getpass.getpass("Confirm password: "):
            print("Passwords did not match.", file=sys.stderr)
            continue
        return pw
    print("Too many failed attempts.", file=sys.stderr)
    raise SystemExit(1)


def _resolve_password(inline: str | None, label: str) -> str:
    """A password from ``--password`` if given, else prompted.

    Inline is offered because provisioning is often scripted, but it is not the
    default: an argument is visible in shell history and in `ps` to every user on
    the box, which is a poor place for a credential. Either way the value goes
    through the same policy.
    """
    if inline is None:
        return _prompt_password(label)
    validate_new_password(inline)
    return inline


def _prompt_required(prompt: str) -> str:
    value = input(prompt).strip()
    while not value:
        value = input(prompt).strip()
    return value


async def _create_root_command(email: str, company: str | None) -> None:
    from services import instance_config

    password = _prompt_password()
    async with AsyncSessionLocal() as db:
        # Company is instance-wide. Require it on a fresh install (none set yet);
        # otherwise leave the existing value unless one was passed explicitly.
        existing = await instance_config.get_company(db)
        chosen = company or existing or _prompt_required("Company name: ")
        await instance_config.set_company(db, chosen)
        chosen = await instance_config.get_company(db)
        user, created = await create_root(db, email, password)
        await db.commit()
    verb = "Created root" if created else "Reset password for existing root"
    identifier = _normalise_identifier(email)
    # Governance audit: root provisioning via the host CLI (no request context).
    from models.audit import AuditEventType, AuditOutcome
    from services import audit

    await _audit_cli_company_change(existing, chosen)
    await audit.record(
        event_type=AuditEventType.CREATE_ROOT,
        target_id=user.id,
        target_email=identifier,
        target_name=user.name,
        outcome=AuditOutcome.SUCCESS,
        detail={"created": created, "via": "host_cli"},
    )
    print(f"{verb}: {identifier} (id={user.id})")
    print(f"Instance company: {chosen}")


async def _audit_cli_company_change(before: str | None, after: str | None) -> None:
    """Record a company change made from the host CLI, shaped like the record the
    Settings screen writes. No change, no record."""
    if before == after:
        return
    from models.audit import AuditEventType, AuditOutcome
    from services import audit

    await audit.record(
        event_type=AuditEventType.SETTINGS_CHANGED,
        outcome=AuditOutcome.SUCCESS,
        detail={"changed": {"company": {"old": before, "new": after}}, "via": "host_cli"},
    )


async def _set_company_command(company: str) -> None:
    from services import instance_config

    async with AsyncSessionLocal() as db:
        before = await instance_config.get_company(db)
        await instance_config.set_company(db, company)
        after = await instance_config.get_company(db)
        await db.commit()
    await _audit_cli_company_change(before, after)
    print(f"Instance company set to: {after}")




# --- Account management (no-SMTP recovery) ----------------------------------
async def _find_user_by_email(db: AsyncSession, email: str) -> tuple[User, str]:
    """Resolve a local account by email, or raise ValueError with a clear message."""
    identifier = _normalise_identifier(email)
    credential = (
        await db.execute(
            select(Credential).where(
                Credential.type == CredentialType.LOCAL,
                func.lower(Credential.identifier) == identifier,
            )
        )
    ).scalar_one_or_none()
    if credential is None:
        raise ValueError(f"No account found for {email}")
    user = await db.get(User, credential.user_id)
    if user is None:  # pragma: no cover - orphan credential
        raise ValueError(f"No account found for {email}")
    return user, credential.identifier


async def _reset_link_command(email: str) -> None:
    """Mint a real reset token and print its link, for delivery out of band."""
    from models.audit import AuditEventType, AuditOutcome
    from services import audit, mailer
    from services import password_reset

    async with AsyncSessionLocal() as db:
        user, identifier = await _find_user_by_email(db, email)
        raw_token = await password_reset.issue_token(db, user)
        await db.commit()
        unverified = not user.is_verified
        user_id, user_name = user.id, user.name

    await audit.record(
        event_type=AuditEventType.PASSWORD_RESET_REQUESTED,
        target_id=user_id,
        target_email=identifier,
        target_name=user_name,
        outcome=AuditOutcome.SUCCESS,
        detail={"via": "host_cli"},
    )
    print(f"Password reset link for {identifier} (expires in "
          f"{settings.PASSWORD_RESET_EXPIRE_HOURS}h, single use):\n")
    print(f"  {mailer.build_password_reset_link(raw_token)}\n")
    if unverified:
        # Honest about the outcome: a new password does not help an account that
        # cannot sign in yet.
        print("Note: this account is not verified, so it cannot sign in even with a "
              "new password. Issue a verification link first:", file=sys.stderr)
        print(f"  python -m manage verify-link {identifier}", file=sys.stderr)


async def _verify_link_command(email: str) -> None:
    """Mint a real verification token and print its link, for delivery out of band."""
    from models.audit import AuditEventType, AuditOutcome
    from services import audit, mailer, verification

    async with AsyncSessionLocal() as db:
        user, identifier = await _find_user_by_email(db, email)
        if user.is_verified:
            print(f"{identifier} is already verified; nothing to do.")
            return
        raw_token = await verification.issue_token(db, user)
        await db.commit()
        user_id, user_name = user.id, user.name

    await audit.record(
        event_type=AuditEventType.VERIFICATION_LINK_ISSUED,
        target_id=user_id,
        target_email=identifier,
        target_name=user_name,
        outcome=AuditOutcome.SUCCESS,
        detail={"via": "host_cli"},
    )
    print(f"Verification link for {identifier} (expires in "
          f"{settings.EMAIL_VERIFICATION_EXPIRE_HOURS}h, single use):\n")
    print(f"  {mailer.build_verification_link(raw_token)}\n")


async def _set_password_command(email: str, inline: str | None) -> None:
    """Set a user's password directly. Same effect as a completed reset."""
    from models.audit import AuditEventType, AuditOutcome
    from services import audit

    password = _resolve_password(inline, f"New password for {email}")
    async with AsyncSessionLocal() as db:
        user, identifier = await _find_user_by_email(db, email)
        credential = (
            await db.execute(
                select(Credential).where(
                    Credential.user_id == user.id,
                    Credential.type == CredentialType.LOCAL,
                )
            )
        ).scalar_one_or_none()
        if credential is None:  # pragma: no cover - defensive
            raise ValueError(f"{identifier} has no local password to set")
        credential.secret = hash_password(password)
        # Same as a reset: whoever was signed in is signed out, and any reset
        # link still in an inbox stops working.
        await sessions.password_changed(db, user)
        await db.commit()
        user_id, user_name = user.id, user.name

    await audit.record(
        event_type=AuditEventType.PASSWORD_RESET,
        target_id=user_id,
        target_email=identifier,
        target_name=user_name,
        outcome=AuditOutcome.SUCCESS,
        detail={"via": "host_cli"},
    )
    print(f"Password set for {identifier}. All existing sessions were signed out.")


async def create_user(
    db: AsyncSession, email: str, password: str, name: str | None = None
) -> User:
    """Create a pre-verified CONSULTANT with a local password. Raises ValueError on
    a duplicate email.

    Two deliberate departures from self-service registration, both because root is
    standing behind the account: the registration allowlist does not apply (the
    operator is not asking permission to add their own user), and the account is
    created VERIFIED — the verification round-trip exists to prove control of an
    address, which is moot when the operator provisioned it and may be impossible
    with no SMTP.

    What does NOT change is the role. This mints a consultant, exactly like
    registration, and there is no argument to make it anything else: create-root is
    the only path to root, and elevation is the admin-only endpoint's job. A CLI
    that could mint an admin would be a second privilege path to maintain.
    """
    validate_new_password(password)
    identifier = _normalise_identifier(email)

    existing = (
        await db.execute(
            select(Credential).where(
                Credential.type == CredentialType.LOCAL,
                func.lower(Credential.identifier) == identifier,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ValueError(f"An account with that email already exists: {identifier}")

    user = User(
        name=name or identifier.split("@", 1)[0] or identifier,
        role=UserRole.CONSULTANT,
        is_verified=True,
    )
    db.add(user)
    await db.flush()
    db.add(
        Credential(
            user_id=user.id,
            type=CredentialType.LOCAL,
            identifier=identifier,
            secret=hash_password(password),
        )
    )
    await db.flush()
    return user


async def _create_user_command(email: str, inline: str | None, name: str | None) -> None:
    from models.audit import AuditEventType, AuditOutcome
    from services import audit

    password = _resolve_password(inline, f"Password for {email}")
    async with AsyncSessionLocal() as db:
        user = await create_user(db, email, password, name)
        await db.commit()
        user_id, user_name = user.id, user.name

    await audit.record(
        event_type=AuditEventType.USER_CREATED,
        target_id=user_id,
        target_email=_normalise_identifier(email),
        target_name=user_name,
        outcome=AuditOutcome.SUCCESS,
        detail={"via": "host_cli", "role": UserRole.CONSULTANT.value},
    )
    print(f"Created consultant {_normalise_identifier(email)} (id={user_id}). "
          "The account is verified and can sign in now.")



def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="manage", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser(
        "create-root",
        help="Create the single root account, or reset the existing root's password.",
    )
    create.add_argument("email", help="Email/login identifier for the root.")
    create.add_argument(
        "--company",
        default=None,
        help="Instance company name (prompted on a fresh install if omitted).",
    )

    set_company = sub.add_parser(
        "set-company", help="Set the instance-wide company name."
    )
    set_company.add_argument("company", help="The company name.")

    reset_link = sub.add_parser(
        "reset-link",
        help="Mint and print a password-reset link for a user (no email needed).",
    )
    reset_link.add_argument("email", help="The user's email/login identifier.")

    verify_link = sub.add_parser(
        "verify-link",
        help="Mint and print an email-verification link for a user (no email needed).",
    )
    verify_link.add_argument("email", help="The user's email/login identifier.")

    set_password = sub.add_parser(
        "set-password",
        help="Set a user's password directly (signs out their existing sessions).",
    )
    set_password.add_argument("email", help="The user's email/login identifier.")
    set_password.add_argument(
        "--password",
        default=None,
        help="The new password. Omit to be prompted (safer: an argument is visible "
        "in shell history and to `ps`).",
    )

    create_user_p = sub.add_parser(
        "create-user",
        help="Create a pre-verified consultant account that can sign in immediately.",
    )
    create_user_p.add_argument("email", help="The new user's email/login identifier.")
    create_user_p.add_argument(
        "--password",
        default=None,
        help="The password. Omit to be prompted (safer: an argument is visible in "
        "shell history and to `ps`).",
    )
    create_user_p.add_argument(
        "--name", default=None, help="Display name (defaults to the email's local part)."
    )

    args = parser.parse_args(argv)
    try:
        if args.command == "create-root":
            asyncio.run(_create_root_command(args.email, args.company))
        elif args.command == "set-company":
            asyncio.run(_set_company_command(args.company))
        elif args.command == "reset-link":
            asyncio.run(_reset_link_command(args.email))
        elif args.command == "verify-link":
            asyncio.run(_verify_link_command(args.email))
        elif args.command == "set-password":
            asyncio.run(_set_password_command(args.email, args.password))
        elif args.command == "create-user":
            asyncio.run(_create_user_command(args.email, args.password, args.name))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main(sys.argv[1:])
