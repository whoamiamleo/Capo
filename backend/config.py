"""Application configuration.

Settings are loaded from environment variables (or a local ``.env`` file) via
pydantic-settings, giving us typed, validated config with sensible defaults for
local Docker development.
"""

import logging
import secrets
from functools import lru_cache

from pydantic import computed_field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

logger = logging.getLogger("capo.config")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # --- Application -------------------------------------------------------
    PROJECT_NAME: str = "Capo"
    PROJECT_DESCRIPTION: str = (
        "Pentesting methodology coverage tool by MAFIAsec. "
        "Every crew needs a Capo."
    )
    VERSION: str = "0.1.0"
    API_PREFIX: str = "/api/v1"
    TESTING: bool = False

    # Comma-separated list of allowed CORS origins (React frontend, etc.).
    BACKEND_CORS_ORIGINS: list[str] = ["http://localhost:3000", "http://localhost:5173"]

    # --- Authentication ----------------------------------------------------
    # HMAC signing key for JWTs. MUST be set in production: if left empty an
    # ephemeral key is generated at startup, which invalidates all tokens on
    # restart and differs across replicas. See SECURITY.md.
    SECRET_KEY: str = ""
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    # --- Registration allowlist & email verification ----------------------
    # Deployer-set fallback allowlist (comma-separated) used only while the
    # instance-config value is unset — lets a self-hoster seed their own domains
    # via env without touching code. There is NO built-in default domain: an
    # unset value means the effective allowlist is EMPTY and self-registration is
    # simply CLOSED until root adds a domain/address from Settings. EXACT
    # (case-insensitive, IDNA-normalized) domain match — no subdomains unless
    # explicitly listed.
    REGISTRATION_ALLOWED_DOMAINS: str = ""
    # DELIBERATE opt-out: disable self-service registration entirely (root-only /
    # single-admin instance, bootstrapped via create-root). Takes precedence over
    # the allowlist / open flags. Lets a deployer run with NO SMTP configured.
    REGISTRATION_DISABLED: bool = False
    # When true (set by the production stack), refuse to serve on insecure config
    # (a defense-in-depth backstop to the entrypoint preflight). Off in dev/tests.
    ENFORCE_SECURE_CONFIG: bool = False
    # Verification link lifetime (single active token per user; single-use).
    EMAIL_VERIFICATION_EXPIRE_HOURS: int = 24
    # Password-reset link lifetime. Deliberately far shorter than verification's:
    # this token is a bearer credential for full account takeover, so it is worth
    # less time sitting in an inbox than a "confirm your address" link. Same
    # machinery otherwise (single active token per user, hashed, single-use).
    PASSWORD_RESET_EXPIRE_HOURS: int = 1
    # Base URL the emailed links point at (the SPA's /verify and /reset-password).
    FRONTEND_BASE_URL: str = "http://localhost:5173"

    # --- Outbound email (SMTP) ---------------------------------------------
    # Provider-agnostic SMTP (works with SES / Postmark / SendGrid / Gmail /
    # self-hosted — no vendor SDK). Leave SMTP_HOST empty for the DEV FALLBACK,
    # which logs the verification link instead of sending. Credentials are secrets
    # and live in the environment (like SECRET_KEY / DB creds), never the database.
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""
    # Transport security for the SMTP connection: "starttls" (upgrade on the
    # submission port, typical 587), "ssl" (implicit TLS, typical 465), or "none"
    # (cleartext — only for a trusted local relay).
    SMTP_TLS: str = "starttls"

    def smtp_configured(self) -> bool:
        """True when a real SMTP transport is configured (vs the dev fallback)."""
        return bool(self.SMTP_HOST)

    def mail_dev_fallback(self) -> bool:
        """True when, lacking SMTP, links may be logged and kept in process for
        development and tests. Never in production: there a link in the logs is a
        credential anyone who can read them could use."""
        return not self.smtp_configured() and not self.ENFORCE_SECURE_CONFIG

    def registration_mail_missing(self) -> bool:
        """True on a production instance that cannot deliver verification mail,
        where self-registration must stay closed whatever the allowlists say."""
        return self.ENFORCE_SECURE_CONFIG and not self.smtp_configured()

    # Session cookie carrying the JWT.
    COOKIE_NAME: str = "capo_access"
    COOKIE_SECURE: bool = True  # only sent over HTTPS; disable for local http dev
    COOKIE_SAMESITE: str = "lax"  # lax|strict|none — CSRF mitigation
    COOKIE_DOMAIN: str | None = None

    # --- Rate limiting (in-memory; see SECURITY.md for multi-replica note) --
    RATE_LIMIT_ENABLED: bool = True
    # General per-client API limit for state-changing requests (writes).
    RATE_LIMIT_GENERAL_MAX: int = 120
    RATE_LIMIT_GENERAL_WINDOW_SECONDS: int = 60
    # Separate, more generous ceiling for safe reads (GET/HEAD/OPTIONS): a live
    # board legitimately refetches in bursts (WS-driven), and reads fan out with
    # team size on a shared board, so reads must not share the write budget and
    # 429 the UI into a frozen/stale state. 2000/min per-IP covers ~15-25 active
    # users behind one office/VPN/NAT egress while still bounding runaway/DoS.
    # Authenticated reads are keyed per user; unauthenticated reads per IP.
    RATE_LIMIT_READ_MAX: int = 2000
    # Stricter limit for auth endpoints (login/register brute-force targets).
    RATE_LIMIT_AUTH_MAX: int = 10
    RATE_LIMIT_AUTH_WINDOW_SECONDS: int = 60
    # Registration & resend-verification are the front door: tight limits, applied
    # per-IP AND per-email, to blunt mass-registration and allowlist probing.
    RATE_LIMIT_REGISTER_MAX: int = 5
    RATE_LIMIT_REGISTER_WINDOW_SECONDS: int = 3600
    # Failed sign-ins per ACCOUNT, whatever IP they come from, so spreading a
    # password-guessing run over many addresses does not multiply its budget.
    # Only failures count, so a user signing in normally is never limited.
    RATE_LIMIT_LOGIN_FAILURES_MAX: int = 10
    RATE_LIMIT_LOGIN_FAILURES_WINDOW_SECONDS: int = 900

    # --- Limits / hardening ------------------------------------------------
    # Reject request bodies larger than this (bytes) to bound memory use.
    MAX_REQUEST_BODY_BYTES: int = 2 * 1024 * 1024  # 2 MiB
    # Default upper bound for list pagination.
    MAX_PAGE_LIMIT: int = 500
    # Cap concurrent WebSocket subscribers per engagement.
    WS_MAX_CONNECTIONS_PER_ENGAGEMENT: int = 100
    # When true, validate the WebSocket Origin header against BACKEND_CORS_ORIGINS
    # (mitigates cross-site WebSocket hijacking). Origin-less clients (native
    # tooling) are always allowed.
    WS_ENFORCE_ORIGIN: bool = True
    # Cadence for re-validating an OPEN WebSocket's authorization. Handshake authz
    # (origin + JWT + membership) is not enough on its own: a mid-session revocation
    # (logout / password change → token_version, or membership / role change) must
    # also take effect on an already-open socket. token_version is enforced
    # immediately on every broadcast (a revoked session receives nothing further);
    # this interval is the bounded cadence for the heavier membership re-check and
    # for closing an idle revoked socket no broadcast would otherwise reach. It is
    # the worst-case residual window for membership-based revocation.
    WS_REVALIDATE_INTERVAL_SECONDS: int = 30
    # A client that cannot take a broadcast within this many seconds is dropped
    # (it reconnects and refetches), so one stalled socket never delays the
    # request that triggered the broadcast or the rest of the room.
    WS_SEND_TIMEOUT_SECONDS: float = 5.0
    # Sockets one user may hold open on one engagement. Several tabs are normal;
    # a hundred from one account is someone filling the room to lock others out.
    WS_MAX_CONNECTIONS_PER_USER: int = 5
    # Socket handshakes per IP per minute. Each one costs a token check and two
    # queries, and none of them pass through the HTTP rate limiter.
    RATE_LIMIT_WS_HANDSHAKE_MAX: int = 60

    # --- Database ----------------------------------------------------------
    POSTGRES_HOST: str = "db"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "capo"
    POSTGRES_PASSWORD: str = "capo"
    POSTGRES_DB: str = "capo"

    # Connection pool tuning.
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_ECHO: bool = False

    @model_validator(mode="after")
    def _ensure_secret_key(self) -> "Settings":
        if not self.SECRET_KEY:
            # Generate an ephemeral key so the app still boots zero-config, but
            # make the operational cost loud.
            object.__setattr__(self, "SECRET_KEY", secrets.token_urlsafe(48))
            logger.warning(
                "SECRET_KEY is not set; generated an ephemeral key. Tokens will "
                "be invalidated on restart and will not work across replicas. "
                "Set SECRET_KEY for production (see SECURITY.md)."
            )
        return self

    @computed_field  # type: ignore[prop-decorator]
    @property
    def DATABASE_URL(self) -> str:
        """Async SQLAlchemy/asyncpg DSN used by the application and Alembic.

        Built with URL.create, which escapes the user name and password, so a
        password holding "@", "/", ":", "#", "?" or "%" reaches Postgres intact.
        """
        return URL.create(
            "postgresql+asyncpg",
            username=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD,
            host=self.POSTGRES_HOST,
            port=self.POSTGRES_PORT,
            database=self.POSTGRES_DB,
        ).render_as_string(hide_password=False)


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance (single source of truth)."""
    return Settings()


settings = get_settings()
