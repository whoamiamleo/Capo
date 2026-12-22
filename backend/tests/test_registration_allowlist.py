"""Registration domain allowlist — the front-door boundary.

Adversarial coverage: exact-match enforcement, and rejection of every spoofing /
malformed shape (multiple @, domain-in-localpart, trailing dot, whitespace,
subdomain, unicode/homoglyph). Enforcement is server-side; the allowlist config
is root-only.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from config import settings
from models.credential import Credential

API = settings.API_PREFIX
PW = "correct-horse-battery-staple"


def _local(name: str, domain: str = "crew.internal") -> str:
    return f"{name}-{uuid.uuid4().hex[:8]}@{domain}"


async def _register(client, email: str):
    return await client.post(
        f"{API}/auth/register", json={"name": "x", "email": email, "password": PW}
    )


# --- Positive: allowed domain ---------------------------------------------
async def test_allowed_domain_registers_as_unverified_consultant(client, reset_instance_config):
    email = _local("alice")
    r = await _register(client, email)
    assert r.status_code == 201, r.text
    # The body names no account (non-enumeration), so the invariants are asserted
    # on the account itself rather than on what registration echoed back.
    from helpers import user_id_for
    from database import AsyncSessionLocal
    from models.user import User
    import uuid as _uuid

    async with AsyncSessionLocal() as session:
        created = await session.get(User, _uuid.UUID(await user_id_for(email)))
    assert created is not None
    assert created.role.value == "consultant"  # role invariant intact
    assert created.is_verified is False  # disabled until verified


async def test_domain_match_is_case_insensitive(client, reset_instance_config):
    r = await _register(client, _local("bob", "CREW.INTERNAL"))
    assert r.status_code == 201, r.text


async def test_surrounding_whitespace_is_trimmed_to_the_true_address(
    client, reset_instance_config
):
    """Pure surrounding whitespace around an ALLOWED address is benign — it
    normalizes to that exact account (not a spoof), so it is accepted."""
    r = await client.post(
        f"{API}/auth/register",
        json={"name": "x", "email": "  spacey@crew.internal  ", "password": PW},
    )
    assert r.status_code == 201, r.text


# --- Rejections: disallowed + every spoof shape ---------------------------
# Each must NOT create an account (status != 201). Grouped by attack.
REJECTED = [
    ("plain disallowed domain", "mallory@evil.example"),
    ("subdomain is not the root domain", "bob@mail.crew.internal"),
    ("domain-in-localpart trick", "bob@crew.internal.evil.example"),
    ("multiple @", "bob@crew.internal@evil.example"),
    ("quoted-local @ smuggle", '"bob@crew.internal"@evil.example'),
    ("trailing dot", "bob@crew.internal."),
    # Whitespace must not SMUGGLE a domain: surrounding whitespace is trimmed to
    # the true address, so a disallowed domain with padding is still disallowed,
    # and internal/newline whitespace is malformed.
    ("trailing-space disallowed domain", "bob@evil.example "),
    ("space in local part", "bob @crew.internal"),
    ("newline-injected second domain", "bob@crew.internal\n@evil.example"),
    # Homoglyphs of the ALLOWED domain (crew.internal) must not sneak past the
    # exact IDNA match: the Cyrillic lookalikes collapse to punycode, not ASCII.
    ("cyrillic-c homoglyph", "bob@сrew.internal"),  # first c is Cyrillic U+0441
    ("cyrillic-e homoglyph", "bob@crеw.internal"),  # the e is Cyrillic U+0435
    ("address literal", "bob@[192.168.0.1]"),
    ("empty domain", "bob@"),
    ("double dot", "bob@crew..internal"),
]


@pytest.mark.parametrize("label,email", REJECTED, ids=[r[0] for r in REJECTED])
async def test_spoof_and_malformed_registrations_rejected(
    client, db_session, reset_instance_config, label, email
):
    r = await _register(client, email)
    assert r.status_code != 201, f"{label}: unexpectedly accepted {email!r}"
    assert r.status_code in (403, 422), f"{label}: {r.status_code}"

    # And no credential landed for anything resembling this address (no partial write).
    count = await db_session.scalar(
        select(func.count()).select_from(Credential).where(
            func.lower(Credential.identifier) == email.strip().lower()
        )
    )
    assert count == 0, f"{label}: an account was created for {email!r}"


async def test_domain_in_localpart_cannot_login(client, reset_instance_config):
    """The classic bypass must leave no usable account behind."""
    email = "bob@crew.internal.evil.example"
    assert (await _register(client, email)).status_code == 403
    login = await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    assert login.status_code == 401


# --- Root-configurable allowlist ------------------------------------------
async def _put_settings(root, domains):
    return await root.client.put(
        f"{API}/settings",
        json={"notes_policy_enabled": True, "allowed_registration_domains": domains},
    )


async def test_root_can_change_allowlist_and_it_takes_effect(
    make_user, client, reset_instance_config
):
    root = await make_user(role="root")
    r = await _put_settings(root, ["example.org"])
    assert r.status_code == 200, r.text
    assert r.json()["allowed_registration_domains"] == ["example.org"]

    # New domain now works; the previous default no longer does.
    assert (await _register(client, _local("newdom", "example.org"))).status_code == 201
    assert (await _register(client, _local("olddom", "crew.internal"))).status_code == 403


async def test_set_allowlist_normalizes_and_dedupes(make_user, reset_instance_config):
    root = await make_user(role="root")
    r = await _put_settings(root, ["  CREW.INTERNAL ", "crew.internal", "Evil.EXAMPLE"])
    assert r.status_code == 200, r.text
    assert r.json()["allowed_registration_domains"] == ["crew.internal", "evil.example"]


async def test_empty_allowlist_accepted_and_closes_domain_path(
    make_user, client, reset_instance_config
):
    """An explicitly EMPTY domain allowlist is now a VALID posture — it closes the
    domain path (registration is closed unless an address is on the email list).
    A DB-stored empty list is AUTHORITATIVE: it overrides the env fallback."""
    root = await make_user(role="root")
    r = await _put_settings(root, [])
    assert r.status_code == 200, r.text
    assert r.json()["allowed_registration_domains"] == []
    # With both lists empty, registration is closed — even for the env-baseline
    # domain (crew.internal), since the DB empty overrides the env fallback.
    assert (await _register(client, _local("nobody"))).status_code == 403


async def test_garbage_only_allowlist_still_rejected(make_user, reset_instance_config):
    """"Close it" must be an explicitly empty list — a list of only-malformed
    domains is a bad request (422), never silently coerced to "closed"."""
    root = await make_user(role="root")
    assert (await _put_settings(root, ["   ", "@@@"])).status_code == 422


async def test_registration_disabled_refuses_signup(client, monkeypatch, reset_instance_config):
    from config import settings

    # Root-only instance: self-service registration is turned off entirely.
    monkeypatch.setattr(settings, "REGISTRATION_DISABLED", True)
    r = await _register(client, _local("nobody"))
    assert r.status_code == 403
    assert "disabled" in r.json()["detail"].lower()


async def test_env_allowlist_drives_registration_when_db_unset(
    client, monkeypatch, reset_instance_config
):
    from config import settings

    # There is NO built-in default domain: the deployer's env value is the sole
    # fallback when the DB is unset, and it drives which domains may register.
    monkeypatch.setattr(settings, "REGISTRATION_ALLOWED_DOMAINS", "example.org")
    assert (await _register(client, _local("a", "example.org"))).status_code == 201
    assert (await _register(client, _local("b", "crew.internal"))).status_code == 403


@pytest.mark.parametrize("role", ["consultant", "lead", "admin"])
async def test_allowlist_is_root_only(make_user, reset_instance_config, role):
    u = await make_user(role=role)
    assert (await u.client.get(f"{API}/settings")).status_code == 403
    r = await u.client.put(
        f"{API}/settings",
        json={"notes_policy_enabled": True, "allowed_registration_domains": ["other.example"]},
    )
    assert r.status_code == 403


# --- Structured add/remove of allowed registration domains -----------------
async def _add(root, domain):
    return await root.client.post(
        f"{API}/settings/registration-domains", json={"domain": domain}
    )


async def _remove(root, domain):
    return await root.client.delete(f"{API}/settings/registration-domains/{domain}")


async def _effective(root):
    return (await root.client.get(f"{API}/settings")).json()["allowed_registration_domains"]


async def test_add_domain_appears_as_entry(make_user, reset_instance_config):
    root = await make_user(role="root")
    r = await _add(root, "example.org")
    assert r.status_code == 200
    assert "example.org" in r.json()["allowed_registration_domains"]


async def test_add_normalizes_uppercase_and_whitespace(make_user, reset_instance_config):
    root = await make_user(role="root")
    r = await _add(root, "  EXAMPLE.ORG  ")
    assert r.status_code == 200
    domains = r.json()["allowed_registration_domains"]
    assert "example.org" in domains and "EXAMPLE.ORG" not in domains


@pytest.mark.parametrize("bad", ["not a domain", "bob@evil.example", "evil.example/path", "under_score.com"])
async def test_add_malformed_rejected_inline(make_user, reset_instance_config, bad):
    root = await make_user(role="root")
    r = await _add(root, bad)
    assert r.status_code == 422
    assert bad.strip().lower() not in await _effective(root)  # not added


async def test_add_duplicate_rejected(make_user, reset_instance_config):
    root = await make_user(role="root")
    assert (await _add(root, "acme.example")).status_code == 200
    dup = await _add(root, "ACME.example")  # same domain, different case
    assert dup.status_code == 409
    # Still a single entry.
    assert (await _effective(root)).count("acme.example") == 1


async def test_remove_domain(make_user, reset_instance_config):
    root = await make_user(role="root")
    await _add(root, "removeme.example")
    r = await _remove(root, "removeme.example")
    assert r.status_code == 200
    assert "removeme.example" not in r.json()["allowed_registration_domains"]


async def test_remove_not_present_404(make_user, reset_instance_config):
    root = await make_user(role="root")
    assert (await _remove(root, "ghost.example")).status_code == 404


async def test_remove_last_domain_empties_allowlist(
    make_user, client, monkeypatch, reset_instance_config
):
    root = await make_user(role="root")
    # Start from a single explicit domain, then remove it. Emptying the domain
    # allowlist is now ALLOWED (no last-entry constraint) — it just closes the
    # domain path. Pin the env fallback empty so the effective list is truly empty.
    from config import settings

    monkeypatch.setattr(settings, "REGISTRATION_ALLOWED_DOMAINS", "")
    await _put_settings(root, ["only.example"])
    r = await _remove(root, "only.example")
    assert r.status_code == 200
    assert await _effective(root) == []  # emptied, not refused
    # And registration is now closed (nothing on either list).
    assert (await _register(client, _local("nobody", "only.example"))).status_code == 403


async def test_added_domain_matches_registration_exactly(make_user, client, reset_instance_config):
    """Allowlist ↔ registration parsing consistency: a domain added via the endpoint
    is exactly what registration accepts."""
    root = await make_user(role="root")
    await _add(root, "acme.example")
    assert (await _register(client, _local("u", "acme.example"))).status_code == 201
    assert (await _register(client, _local("u", "notadded.example"))).status_code == 403
    # A homoglyph domain is stored as its punycode form and matches the same way.
    await _add(root, "café.example")
    assert "xn--caf-dma.example" in await _effective(root)


@pytest.mark.parametrize("role", ["consultant", "lead", "admin"])
async def test_domain_add_remove_is_root_only(make_user, reset_instance_config, role):
    u = await make_user(role=role)
    assert (await _add(u, "other.example")).status_code == 403
    assert (await _remove(u, "other.example")).status_code == 403


async def test_put_full_list_rejects_malformed_element(make_user, reset_instance_config):
    """Even the raw-list PUT path cannot persist a malformed element."""
    root = await make_user(role="root")
    r = await root.client.put(
        f"{API}/settings",
        json={
            "notes_policy_enabled": True,
            "allowed_registration_domains": ["good.example", "bad domain"],
        },
    )
    assert r.status_code == 422
    assert "bad domain" not in await _effective(root)


# --- Explicit-email allowlist (OR logic with domains) ----------------------
async def _add_email(root, email):
    return await root.client.post(
        f"{API}/settings/registration-emails", json={"email": email}
    )


async def _remove_email(root, email):
    return await root.client.delete(f"{API}/settings/registration-emails", params={"email": email})


async def _emails(root):
    return (await root.client.get(f"{API}/settings")).json()["allowed_registration_emails"]


async def test_exact_email_registers_even_when_domain_not_allowed(
    make_user, client, reset_instance_config
):
    """The headline feature: a specific address on a NON-allowed domain registers."""
    root = await make_user(role="root")
    addr = _local("contractor", "example.com")  # example.com NOT on the domain allowlist
    assert (await _add_email(root, addr)).status_code == 200

    # This exact address is permitted even though its domain is not.
    assert (await _register(client, addr)).status_code == 201
    # A different example.com address is still rejected, since the allowance is exact.
    assert (await _register(client, _local("someone-else", "example.com"))).status_code == 403


async def test_email_allowlist_match_is_case_insensitive(
    make_user, client, reset_instance_config
):
    root = await make_user(role="root")
    local = f"case-{uuid.uuid4().hex[:8]}"
    assert (await _add_email(root, f"{local}@Example.com")).status_code == 200
    # Stored normalized (lowercased); registration of any casing matches.
    assert f"{local}@example.com" in await _emails(root)
    assert (await _register(client, f"{local}@EXAMPLE.COM")).status_code == 201


async def test_email_on_allowed_domain_still_registers(client, reset_instance_config):
    """OR logic: the domain path is unaffected — an allowed-domain email registers
    with no email-allowlist entry needed."""
    assert (await _register(client, _local("alice"))).status_code == 201


async def test_email_matching_neither_list_rejected_and_audited(
    make_user, client, reset_instance_config
):
    root = await make_user(role="root")
    await _add_email(root, "contractor@example.com")  # a specific allow, unrelated
    bad = _local("mallory", "evil.example")
    assert (await _register(client, bad)).status_code == 403
    # Audited as a rejection (root can see it).
    rejected = (
        await root.client.get(f"{API}/audit", params={"event_type": "registration_rejected"})
    ).json()
    assert any(r["actor_email"] == bad for r in rejected)


@pytest.mark.parametrize(
    "bad", ["not-an-email", "bob@evil.example@other.example", "bob @example.com", "bob@", "@example.com"]
)
async def test_add_malformed_email_rejected_inline(make_user, reset_instance_config, bad):
    root = await make_user(role="root")
    r = await _add_email(root, bad)
    assert r.status_code == 422
    assert bad.strip().lower() not in await _emails(root)


async def test_add_duplicate_email_rejected(make_user, reset_instance_config):
    root = await make_user(role="root")
    assert (await _add_email(root, "temp@example.net")).status_code == 200
    dup = await _add_email(root, "TEMP@Example.net")  # same address, different case
    assert dup.status_code == 409
    assert (await _emails(root)).count("temp@example.net") == 1


async def test_remove_email_can_empty_the_list(make_user, reset_instance_config):
    """Unlike domains, the email allowlist has NO last-entry constraint."""
    root = await make_user(role="root")
    await _add_email(root, "only@example.com")
    r = await _remove_email(root, "only@example.com")
    assert r.status_code == 200
    assert await _emails(root) == []  # emptying is allowed


async def test_remove_email_not_present_404(make_user, reset_instance_config):
    root = await make_user(role="root")
    assert (await _remove_email(root, "ghost@example.com")).status_code == 404


async def test_added_email_matches_registration_exactly(
    make_user, client, reset_instance_config
):
    """Allowlist ↔ registration parsing consistency for the email path."""
    root = await make_user(role="root")
    addr = _local("exact", "example.com")
    await _add_email(root, addr)
    assert (await _register(client, addr)).status_code == 201
    assert (await _register(client, _local("other", "example.com"))).status_code == 403


@pytest.mark.parametrize("role", ["consultant", "lead", "admin"])
async def test_email_add_remove_is_root_only(make_user, reset_instance_config, role):
    u = await make_user(role=role)
    assert (await _add_email(u, "x@example.com")).status_code == 403
    assert (await _remove_email(u, "x@example.com")).status_code == 403


def test_registration_open_setting_is_removed_entirely():
    """REGISTRATION_OPEN must not exist as config — a stray env value is inert."""
    from config import settings

    assert not hasattr(settings, "REGISTRATION_OPEN")


def test_no_builtin_default_registration_domain():
    """There is NO hardcoded default domain: a fresh, unconfigured instance must
    start with an EMPTY allowlist, never a pre-populated real domain."""
    from config import settings

    assert not hasattr(settings, "DEFAULT_REGISTRATION_DOMAINS")


async def test_empty_both_allowlists_closes_registration_but_boots(
    make_user, client, monkeypatch, reset_instance_config
):
    """Empty domains AND empty emails → registration CLOSED (nobody registers), but
    the instance is fully usable: root logs in and opens it by adding an entry."""
    from config import settings

    # Bootstrap root BEFORE emptying the allowlist (stands in for the CLI create-root
    # path, which does not go through the self-service allowlist gate).
    root = await make_user(role="root")

    # Now simulate a deployment with NO env domain fallback and no DB config, so the
    # effective domain allowlist is genuinely empty (there is no built-in default).
    monkeypatch.setattr(settings, "REGISTRATION_ALLOWED_DOMAINS", "")

    # Root can still log in (login ignores allowlists) and sees empty allowlists.
    assert (await _emails(root)) == []
    assert (await root.client.get(f"{API}/settings")).json()["allowed_registration_domains"] == []

    # Registration is closed for everyone.
    assert (await _register(client, _local("nobody", "example.com"))).status_code == 403
    assert (await _register(client, _local("nobody2", "crew.internal"))).status_code == 403

    # Root opens it for one specific address; that address can now register.
    addr = _local("contractor", "example.com")
    assert (await _add_email(root, addr)).status_code == 200
    assert (await _register(client, addr)).status_code == 201
