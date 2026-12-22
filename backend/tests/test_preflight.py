"""Fail-closed production preflight — each insecure/incomplete precondition must
be refused with a clear, actionable message; a fully-configured env must pass."""

from __future__ import annotations

import preflight

# A minimal, fully-valid production environment: registration enabled (restricted)
# AND SMTP configured, so verification emails can be sent.
GOOD = {
    "SECRET_KEY": "a" * 48,
    "POSTGRES_PASSWORD": "b" * 24,
    "SITE_ADDRESS": "capo.example.com",
    "CADDY_TLS": "ops@example.com",
    "BACKEND_CORS_ORIGINS": '["https://capo.example.com"]',
    "FRONTEND_BASE_URL": "https://capo.example.com",
    "REGISTRATION_ALLOWED_DOMAINS": "example.com",
    "SMTP_HOST": "smtp.example.com",
    "SMTP_FROM": "no-reply@example.com",
    "SMTP_TLS": "starttls",
}


def _problems(**overrides):
    env = {**GOOD, **overrides}
    # An override of None removes the key (simulate "unset").
    env = {k: v for k, v in env.items() if v is not None}
    return preflight.config_problems(env)


def test_good_config_passes():
    assert preflight.config_problems(GOOD) == []


def test_missing_secret_rejected():
    assert any("SECRET_KEY" in p for p in _problems(SECRET_KEY=None))


def test_weak_secret_rejected():
    assert any("SECRET_KEY" in p for p in _problems(SECRET_KEY="dev"))
    assert any("SECRET_KEY" in p for p in _problems(SECRET_KEY="short"))
    assert any("SECRET_KEY" in p for p in _problems(SECRET_KEY="capo"))


def test_default_db_password_rejected():
    assert any("POSTGRES_PASSWORD" in p for p in _problems(POSTGRES_PASSWORD="capo"))
    assert any("POSTGRES_PASSWORD" in p for p in _problems(POSTGRES_PASSWORD=None))
    assert any("POSTGRES_PASSWORD" in p for p in _problems(POSTGRES_PASSWORD="short"))


def test_missing_tls_choice_rejected():
    assert any("TLS" in p for p in _problems(SITE_ADDRESS=None))
    assert any("TLS" in p for p in _problems(CADDY_TLS=None))
    # A no-domain self-signed choice is valid and must NOT be flagged.
    assert not any("TLS" in p for p in _problems(SITE_ADDRESS=":443", CADDY_TLS="internal"))


def test_dev_cors_origin_rejected():
    for origin in (
        '["http://localhost:5173"]',
        '["http://127.0.0.1:3000"]',
        '["https://capo.example.com","http://localhost:5173"]',
    ):
        assert any("BACKEND_CORS_ORIGINS" in p for p in _problems(BACKEND_CORS_ORIGINS=origin))


def test_plain_http_origin_rejected():
    assert any(
        "BACKEND_CORS_ORIGINS" in p
        for p in _problems(BACKEND_CORS_ORIGINS='["http://capo.example.com"]')
    )


def test_unset_cors_rejected():
    assert any("BACKEND_CORS_ORIGINS" in p for p in _problems(BACKEND_CORS_ORIGINS=None))
    assert any("BACKEND_CORS_ORIGINS" in p for p in _problems(BACKEND_CORS_ORIGINS="[]"))


# --- FRONTEND_BASE_URL (emailed verification / reset link base) --------------
# Regression for the real-deployment breakage: FRONTEND_BASE_URL was never set by
# the deploy flow, so it stayed at its http://localhost:5173 default and every
# emailed link (web AND CLI) pointed at localhost. The preflight now refuses to boot
# on that so a real deployment can never silently mail unresolvable links.
def test_unset_frontend_base_url_rejected():
    assert any("FRONTEND_BASE_URL" in p for p in _problems(FRONTEND_BASE_URL=None))


def test_localhost_frontend_base_url_rejected():
    for value in (
        "http://localhost:5173",
        "https://localhost",
        "http://127.0.0.1:5173",
    ):
        assert any(
            "FRONTEND_BASE_URL" in p for p in _problems(FRONTEND_BASE_URL=value)
        ), value


def test_plain_http_frontend_base_url_rejected():
    assert any(
        "FRONTEND_BASE_URL" in p
        for p in _problems(FRONTEND_BASE_URL="http://capo.example.com")
    )


def test_empty_allowlist_boots_registration_closed():
    # An empty allowlist is a VALID, bootable posture: registration is simply
    # CLOSED until root configures it. No "posture not set" failure, and — being
    # closed — it requires no SMTP.
    assert _problems(REGISTRATION_ALLOWED_DOMAINS=None) == []
    assert (
        _problems(
            REGISTRATION_ALLOWED_DOMAINS=None,
            SMTP_HOST=None,
            SMTP_FROM=None,
            SMTP_TLS=None,
        )
        == []
    )


def test_registration_open_env_is_ignored():
    # Open registration no longer exists — a stray REGISTRATION_OPEN in the env is
    # inert and must never enable registration (still closed → no SMTP needed).
    assert (
        _problems(
            REGISTRATION_ALLOWED_DOMAINS=None,
            REGISTRATION_OPEN="true",
            SMTP_HOST=None,
            SMTP_FROM=None,
            SMTP_TLS=None,
        )
        == []
    )


# --- Registration ↔ SMTP fail-closed matrix --------------------------------
def test_registration_enabled_without_smtp_refused():
    problems = _problems(SMTP_HOST=None, SMTP_FROM=None)
    assert any("SMTP is not configured" in p for p in problems)


def test_root_only_mode_without_smtp_allowed():
    # Deliberate opt-out: registration disabled → no SMTP required.
    problems = _problems(
        REGISTRATION_ALLOWED_DOMAINS=None,
        REGISTRATION_DISABLED="true",
        SMTP_HOST=None,
        SMTP_FROM=None,
        SMTP_TLS=None,
    )
    assert problems == []


def test_registration_plus_smtp_passes():
    assert preflight.config_problems(GOOD) == []


def test_smtp_configured_requires_from():
    assert any("SMTP_FROM" in p for p in _problems(SMTP_FROM=None))


def test_smtp_invalid_tls_mode_rejected():
    assert any("SMTP_TLS" in p for p in _problems(SMTP_TLS="bogus"))
    # Valid modes accepted.
    assert preflight.config_problems({**GOOD, "SMTP_TLS": "ssl"}) == []
    # Cleartext only to a local relay (see the test further down).
    assert preflight.config_problems({**GOOD, "SMTP_TLS": "none", "SMTP_HOST": "localhost"}) == []


def test_all_missing_reports_everything():
    problems = preflight.config_problems({})
    joined = " ".join(problems)
    # An empty env has no domains → registration is CLOSED (a valid posture), so no
    # registration/SMTP problem is raised; the other insecure-config checks still fire.
    for token in ("SECRET_KEY", "POSTGRES_PASSWORD", "TLS", "BACKEND_CORS_ORIGINS"):
        assert token in joined
    assert "Registration" not in joined


async def test_root_existence_detection(make_user, root_env):
    # root_env clears all roots first.
    assert await preflight._root_exists() is False
    await make_user(role="root")
    assert await preflight._root_exists() is True


# --- Switched-off protections ------------------------------------------------
def test_switching_off_rate_limits_or_the_socket_origin_check_is_refused():
    assert any("RATE_LIMIT_ENABLED" in p for p in _problems(RATE_LIMIT_ENABLED="false"))
    assert any("WS_ENFORCE_ORIGIN" in p for p in _problems(WS_ENFORCE_ORIGIN="0"))
    assert preflight.config_problems({**GOOD, "RATE_LIMIT_ENABLED": "true"}) == []


def test_cleartext_smtp_is_refused_except_to_a_local_relay():
    assert any("SMTP_TLS" in p for p in _problems(SMTP_TLS="none"))
    for local in ("localhost", "127.0.0.1", "::1", "mailrelay"):
        assert not any("SMTP_TLS" in p for p in _problems(SMTP_TLS="none", SMTP_HOST=local)), local


def test_every_cors_origin_must_be_a_bare_https_origin():
    for bad in (
        '["null"]',
        '["https://capo.example.com", "null"]',
        '["capo.example.com"]',
        '["https://capo.example.com/app"]',
        '["ftp://capo.example.com"]',
        "not json",
    ):
        assert any("BACKEND_CORS_ORIGINS" in p for p in _problems(BACKEND_CORS_ORIGINS=bad)), bad
    assert not any(
        "BACKEND_CORS_ORIGINS" in p
        for p in _problems(BACKEND_CORS_ORIGINS='["https://capo.example.com", "https://203.0.113.10:8443"]')
    )
