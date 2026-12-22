"""Fail-closed production preflight.

Refuses to boot a production instance on insecure or incomplete configuration —
secure-or-not-run. Every failing precondition yields a clear, actionable message
(never a stack trace) and a non-zero exit, so a deployer cannot accidentally
stand up an insecure instance.

Two modes:
  * ``python -m preflight``            — config checks (env only, no DB).
  * ``python -m preflight --require-root`` — verifies a root account exists.

Invoked by the production entrypoint before the server starts. The individual
checks are pure functions so they are unit-testable without a live environment.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import sys
from collections.abc import Mapping

# Known-weak / dev-default values that must never back a production instance.
_WEAK_SECRETS = {
    "",
    "dev",
    "test",
    "capo",
    "secret",
    "changeme",
    "change-me",
    "password",
    "test-secret-key-not-for-production",
}
_MIN_SECRET_LEN = 32
_MIN_DB_PASSWORD_LEN = 16
_DEV_ORIGIN_MARKERS = ("localhost", "127.0.0.1", ":5173", ":3000")


def config_problems(env: Mapping[str, str] | None = None) -> list[str]:
    """Return a list of human-actionable problems with the production config.
    Empty list == safe to boot. Reads raw env (not the app Settings, whose
    defaults would mask an unset SECRET_KEY)."""
    env = os.environ if env is None else env
    problems: list[str] = []

    secret = env.get("SECRET_KEY", "")
    if secret.strip().lower() in _WEAK_SECRETS or len(secret) < _MIN_SECRET_LEN:
        problems.append(
            "SECRET_KEY is missing, weak, or a dev default. Generate a strong key "
            "with `make generate-secrets` (or set SECRET_KEY to 32+ random chars)."
        )

    db_password = env.get("POSTGRES_PASSWORD", "")
    if db_password in ("", "capo") or len(db_password) < _MIN_DB_PASSWORD_LEN:
        problems.append(
            "POSTGRES_PASSWORD is missing, the dev default ('capo'), or too short. "
            "Generate strong database credentials with `make generate-secrets`."
        )

    site_address = env.get("SITE_ADDRESS", "").strip()
    caddy_tls = env.get("CADDY_TLS", "").strip()
    if not site_address or not caddy_tls:
        problems.append(
            "TLS is not configured. Set SITE_ADDRESS (your domain, or for a no-domain "
            "host the exact host name or IP you browse to) and CADDY_TLS "
            "('you@example.com' for a free Let's "
            "Encrypt certificate, or 'internal' for a self-signed one). Capo never "
            "serves plain HTTP in production."
        )

    cors = env.get("BACKEND_CORS_ORIGINS", "").strip()
    if not cors or cors == "[]":
        problems.append(
            "BACKEND_CORS_ORIGINS is unset. Set it to your public HTTPS origin, e.g. "
            'BACKEND_CORS_ORIGINS=["https://capo.example.com"] (required so the '
            "live-updates WebSocket accepts your same-origin front door)."
        )
    elif any(marker in cors for marker in _DEV_ORIGIN_MARKERS):
        problems.append(
            "BACKEND_CORS_ORIGINS contains a development origin (localhost / :5173 / "
            ":3000). Production is same-origin behind Caddy — set it to your public "
            'HTTPS origin only, e.g. ["https://capo.example.com"].'
        )
    elif "http://" in cors:
        problems.append(
            "BACKEND_CORS_ORIGINS contains a plain-http origin. Production is HTTPS "
            "only — use an https:// origin."
        )
    elif not _all_https_origins(cors):
        problems.append(
            "BACKEND_CORS_ORIGINS must be a JSON list of bare https:// origins (scheme, "
            'host and optional port, no path), e.g. ["https://capo.example.com"]. '
            '"null" and scheme-less entries are refused.'
        )

    # Emailed verification and password-reset links (web AND the CLI verify-link /
    # reset-link commands) are all built from FRONTEND_BASE_URL. If it is unset it
    # defaults to http://localhost:5173, so every emailed link points at localhost
    # and does not resolve on the real deployment. Refuse to boot on that rather
    # than silently mailing broken links.
    frontend_base = env.get("FRONTEND_BASE_URL", "").strip()
    if not frontend_base:
        problems.append(
            "FRONTEND_BASE_URL is unset. Set it to your public HTTPS origin, e.g. "
            "FRONTEND_BASE_URL=https://capo.example.com, so verification and "
            "password-reset links point at your deployment rather than localhost. "
            "`make deploy` sets this for you from your domain."
        )
    elif any(marker in frontend_base for marker in _DEV_ORIGIN_MARKERS):
        problems.append(
            "FRONTEND_BASE_URL contains a development origin (localhost / :5173 / "
            ":3000). Emailed links would not resolve on your deployment. Set it to "
            "your public HTTPS origin, e.g. https://capo.example.com."
        )
    elif not frontend_base.startswith("https://"):
        problems.append(
            "FRONTEND_BASE_URL must be an https:// origin (emailed links are HTTPS "
            "only in production), e.g. https://capo.example.com."
        )

    def _truthy(value: str | None) -> bool:
        return (value or "").strip().lower() in ("1", "true", "yes")

    def _falsy(value: str | None) -> bool:
        return (value or "").strip().lower() in ("0", "false", "no", "off")

    # Protections that exist only for development and tests. Production keeps
    # them on, whatever the env says.
    if _falsy(env.get("RATE_LIMIT_ENABLED")):
        problems.append(
            "RATE_LIMIT_ENABLED is off. Rate limits protect sign-in, registration and "
            "password reset from guessing and abuse. Remove the setting to keep them on."
        )
    if _falsy(env.get("WS_ENFORCE_ORIGIN")):
        problems.append(
            "WS_ENFORCE_ORIGIN is off, which lets any website open a live-updates "
            "connection with a signed-in user's cookie. Remove the setting to keep "
            "the check on."
        )

    # Registration is ALWAYS allowlist-restricted — there is no open-registration
    # mode. An EMPTY allowlist is a valid, bootable posture: registration is simply
    # CLOSED (only the CLI-bootstrapped root exists) until root configures an
    # allowlist entry from the Settings screen. So there is no "posture not set"
    # boot failure — we never refuse to boot on an empty allowlist (that would be a
    # chicken-and-egg lockout before root can even log in). NOTE: the explicit-email
    # allowlist is DB-only (root-managed at runtime); only the domain allowlist has
    # an env form, so this env preflight reasons about domains alone.
    allowed_domains = env.get("REGISTRATION_ALLOWED_DOMAINS", "").strip()
    registration_disabled = _truthy(env.get("REGISTRATION_DISABLED"))
    registration_enabled = not registration_disabled and bool(allowed_domains)

    smtp_configured = bool(env.get("SMTP_HOST", "").strip())

    # Fail-closed: if registration is open to a domain allowlist at boot, it needs a
    # way to send verification emails. (Empty allowlist → closed → no SMTP needed.)
    if registration_enabled and not smtp_configured:
        problems.append(
            "Registration is enabled (REGISTRATION_ALLOWED_DOMAINS is set) but SMTP "
            "is not configured — configure SMTP (SMTP_HOST, SMTP_PORT, SMTP_USERNAME, "
            "SMTP_PASSWORD, SMTP_FROM) so verification emails can be sent, or clear "
            "REGISTRATION_ALLOWED_DOMAINS to boot with registration closed."
        )

    if smtp_configured:
        if not env.get("SMTP_FROM", "").strip():
            problems.append(
                "SMTP is configured but SMTP_FROM is unset — set the from-address "
                "(a mailbox on your sending domain, e.g. no-reply@example.com)."
            )
        tls_mode = env.get("SMTP_TLS", "starttls").strip().lower()
        if tls_mode not in ("starttls", "ssl", "none"):
            problems.append(
                "SMTP_TLS must be one of: starttls (port 587), ssl (implicit TLS, "
                "port 465), or none (cleartext, trusted local relay only)."
            )
        elif tls_mode == "none" and not _is_local_relay(env.get("SMTP_HOST", "")):
            problems.append(
                "SMTP_TLS=none sends mail, including password-reset links and the SMTP "
                "password, in cleartext. It is allowed only to a local relay (localhost, "
                "a loopback address, or a single-label host such as a compose service "
                "name). Use starttls or ssl for any other host."
            )

    return problems


_ORIGIN_RE = re.compile(r"^https://[^/\s?#@]+$")


def _all_https_origins(raw: str) -> bool:
    """True when the value is a JSON list of bare https origins."""
    try:
        origins = json.loads(raw)
    except ValueError:
        return False
    if not isinstance(origins, list) or not origins:
        return False
    return all(isinstance(o, str) and _ORIGIN_RE.match(o) for o in origins)


def _is_local_relay(host: str) -> bool:
    """Loopback, or a single-label name (a service on the compose network)."""
    host = host.strip().strip("[]").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return bool(host) and "." not in host


async def _root_exists() -> bool:
    from sqlalchemy import select

    from database import AsyncSessionLocal
    from models.enums import UserRole
    from models.user import User

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(User.id).where(User.role == UserRole.ROOT).limit(1)
        )
        return result.first() is not None


def _fail(problems: list[str]) -> None:
    print(
        "\n✗ Capo refuses to start — insecure or incomplete production "
        "configuration:\n",
        file=sys.stderr,
    )
    for problem in problems:
        print(f"  • {problem}", file=sys.stderr)
    print("\nFix the above, then start again. Nothing was launched.\n", file=sys.stderr)
    raise SystemExit(1)


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if "--require-root" in argv:
        import asyncio

        if not asyncio.run(_root_exists()):
            _fail(
                [
                    "No root account exists yet. Bootstrap it before serving:\n"
                    "      docker compose -f docker-compose.prod.yml run --rm api "
                    "python -m manage create-root <you@example.com>"
                ]
            )
        print("✓ Root account present.")
        return

    problems = config_problems()
    if problems:
        _fail(problems)
    print("✓ Production preflight passed — configuration is secure.")


if __name__ == "__main__":
    main()
