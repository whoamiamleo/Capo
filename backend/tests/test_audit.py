"""Security audit log — event capture, identity-snapshot survival, root-only
read access, append-only (no mutation path), and filtering.

Adversarial focus: read access can't be bypassed, there is NO write/mutate/delete
API, identity snapshots survive deletion of the referenced user, and an
audit-write failure never breaks the primary action (fail-open)."""

from __future__ import annotations

import uuid

import pytest

from config import settings

API = settings.API_PREFIX
PW = "correct-horse-battery-staple"


def _email() -> str:
    return f"{uuid.uuid4().hex}@crew.internal"


async def audit_rows(root, **params):
    r = await root.client.get(f"{API}/audit", params=params)
    assert r.status_code == 200, r.text
    return r.json()


# --- Read access: ROOT ONLY ------------------------------------------------
async def test_audit_read_requires_auth(client):
    assert (await client.get(f"{API}/audit")).status_code == 401


@pytest.mark.parametrize("role", ["consultant", "lead", "admin"])
async def test_audit_read_is_root_only(make_user, role):
    u = await make_user(role=role)
    assert (await u.client.get(f"{API}/audit")).status_code == 403


async def test_root_can_read_audit(make_user):
    root = await make_user(role="root")
    assert (await root.client.get(f"{API}/audit")).status_code == 200


# --- Append-only: NO mutation path exists ----------------------------------
async def test_no_mutation_endpoints_on_audit(make_user):
    root = await make_user(role="root")
    # None of these verbs are routed → 405 (method not allowed) or 404.
    assert (await root.client.post(f"{API}/audit", json={})).status_code in (404, 405)
    assert (await root.client.put(f"{API}/audit", json={})).status_code in (404, 405)
    assert (await root.client.patch(f"{API}/audit/{uuid.uuid4()}", json={})).status_code in (404, 405)
    assert (await root.client.delete(f"{API}/audit/{uuid.uuid4()}")).status_code in (404, 405)


# --- Event capture ---------------------------------------------------------
async def test_login_success_and_failure_recorded(client, make_user):
    root = await make_user(role="root")
    u = await make_user(role="consultant")  # make_user logs in → login_success

    success = await audit_rows(root, actor_user_id=u.id, event_type="login_success")
    assert len(success) >= 1
    assert success[0]["actor_email"] == u.email and success[0]["outcome"] == "success"

    # A failed login is recorded even though the request 401s (independent write).
    await client.post(f"{API}/auth/login", json={"email": u.email, "password": "wrong-000000"})
    failures = await audit_rows(root, event_type="login_failure")
    mine = [r for r in failures if r["actor_email"] == u.email]
    assert mine and mine[0]["outcome"] == "failure"


async def test_logout_recorded(make_user):
    root = await make_user(role="root")
    u = await make_user(role="consultant")
    await u.client.post(f"{API}/auth/logout")
    rows = await audit_rows(root, actor_user_id=u.id, event_type="logout")
    assert len(rows) >= 1


async def test_role_change_recorded_with_old_new(make_user):
    root = await make_user(role="root")
    target = await make_user(role="consultant")
    await root.client.patch(f"{API}/users/{target.id}/role", json={"role": "lead"})

    rows = await audit_rows(root, event_type="role_change", actor_user_id=root.id)
    mine = [r for r in rows if r["target_user_id"] == target.id]
    assert mine
    assert mine[0]["detail"] == {"old_role": "consultant", "new_role": "lead"}
    assert mine[0]["target_email"] == target.email


async def test_user_deletion_recorded_and_snapshot_survives(make_user):
    root = await make_user(role="root")
    victim = await make_user(role="consultant")
    victim_email, victim_id = victim.email, victim.id

    assert (await root.client.delete(f"{API}/users/{victim_id}")).status_code == 204

    rows = await audit_rows(root, event_type="user_deleted")
    mine = [r for r in rows if r["target_user_id"] == victim_id]
    assert mine, "deletion not recorded"
    rec = mine[0]
    # The target identity snapshot survives the account's deletion.
    assert rec["target_email"] == victim_email
    assert rec["target_name"] == "Tester"

    # And the victim's OWN prior actions (their login_success) remain attributable
    # by snapshot even though the user row is gone.
    logins = await audit_rows(root, event_type="login_success")
    victim_logins = [r for r in logins if r["actor_email"] == victim_email]
    assert victim_logins, "actor snapshot lost after deletion"
    assert victim_logins[0]["actor_name"] == "Tester"


async def test_registration_allowed_and_rejected_recorded(client, make_user):
    root = await make_user(role="root")
    good = _email()
    await client.post(f"{API}/auth/register", json={"name": "G", "email": good, "password": PW})
    allowed = await audit_rows(root, event_type="registration_allowed")
    assert any(r["actor_email"] == good for r in allowed)

    bad = f"{uuid.uuid4().hex}@evil.example"
    r = await client.post(f"{API}/auth/register", json={"name": "B", "email": bad, "password": PW})
    assert r.status_code == 403
    rejected = await audit_rows(root, event_type="registration_rejected")
    mine = [x for x in rejected if x["actor_email"] == bad]
    assert mine and mine[0]["outcome"] == "rejected"
    assert mine[0]["detail"]["domain"] == "evil.example"


async def test_email_verified_recorded(client, make_user):
    from services import mailer
    from urllib.parse import parse_qs, urlparse

    root = await make_user(role="root")
    mailer.dev_clear()
    email = _email()
    await client.post(f"{API}/auth/register", json={"name": "V", "email": email, "password": PW})
    token = parse_qs(urlparse(mailer.dev_last_link(email)).query)["token"][0]
    await client.post(f"{API}/auth/verify-email", json={"token": token, "password": PW})

    rows = await audit_rows(root, event_type="email_verified")
    assert any(r["actor_email"] == email for r in rows)


async def test_verification_resent_recorded(client, make_user):
    root = await make_user(role="root")
    email = _email()
    await client.post(f"{API}/auth/register", json={"name": "R", "email": email, "password": PW})
    await client.post(f"{API}/auth/resend-verification", json={"email": email})
    rows = await audit_rows(root, event_type="verification_resent")
    mine = [r for r in rows if r["actor_email"] == email]
    assert mine and mine[0]["detail"]["sent"] is True


async def test_settings_change_recorded(make_user, reset_instance_config):
    root = await make_user(role="root")
    await root.client.put(
        f"{API}/settings",
        json={"notes_policy_enabled": False, "allowed_registration_domains": ["crew.internal"]},
    )
    rows = await audit_rows(root, event_type="settings_changed", actor_user_id=root.id)
    assert rows
    changed = rows[0]["detail"]["changed"]
    assert changed["notes_policy_enabled"] == {"old": True, "new": False}


async def test_rate_limit_recorded(client, make_user, monkeypatch, reset_rate_limiter):
    root = await make_user(role="root")  # created while limiting is off
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_MAX", 1)

    await client.post(f"{API}/auth/login", json={"email": _email(), "password": "x" * 12})
    r = await client.post(f"{API}/auth/login", json={"email": _email(), "password": "x" * 12})
    assert r.status_code == 429

    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)  # let the root read
    rows = await audit_rows(root, event_type="rate_limit_triggered")
    assert any(r["detail"]["bucket"] == "auth" for r in rows)


async def test_create_root_recorded(client, root_env, monkeypatch):
    import manage

    monkeypatch.setattr(manage, "_prompt_password", lambda: PW)
    email = _email()
    await manage._create_root_command(email, "AuditCo")

    # Log in as the freshly-created root and read the governance record.
    await client.post(f"{API}/auth/login", json={"email": email, "password": PW})
    r = await client.get(f"{API}/audit", params={"event_type": "create_root"})
    assert r.status_code == 200
    mine = [x for x in r.json() if x["target_email"] == email]
    assert mine and mine[0]["detail"]["via"] == "host_cli"


# --- Filtering -------------------------------------------------------------
async def test_filtering_by_event_type_and_actor(make_user):
    root = await make_user(role="root")
    u = await make_user(role="consultant")
    rows = await audit_rows(root, actor_user_id=u.id)
    # Every row for this actor belongs to this actor; and event_type filter narrows.
    assert all(r["actor_user_id"] == u.id for r in rows)
    typed = await audit_rows(root, actor_user_id=u.id, event_type="login_success")
    assert all(r["event_type"] == "login_success" for r in typed)


async def test_filtering_by_time_range_excludes_future(make_user):
    root = await make_user(role="root")
    future = "2999-01-01T00:00:00Z"
    assert await audit_rows(root, start=future) == []


async def test_audit_write_failure_does_not_break_primary_action(make_user, monkeypatch):
    """Fail-open: if the audit backend/write fails, the primary action still
    succeeds (the failure is swallowed + logged inside audit.record)."""
    from services import audit

    def broken_session(*args, **kwargs):
        raise RuntimeError("audit backend down")

    # Break the independent session the audit writer opens.
    monkeypatch.setattr(audit, "AsyncSessionLocal", broken_session)
    # make_user performs a registration + a login; both call audit.record. If the
    # swallowed write failure leaked, these would 500 and make_user would assert-fail.
    u = await make_user(role="consultant")
    me = await u.client.get(f"{API}/auth/me")
    assert me.status_code == 200 and me.json()["id"] == u.id
