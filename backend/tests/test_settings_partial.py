"""Instance settings edits change only what they name.

- PUT /settings is partial: an omitted field is left alone, so flipping the notes
  policy cannot re-send a stale copy of the allowlists and reopen registration.
  An explicit null is a 422.
- An allowlisted address can always be removed, including one whose local part
  holds a "/" (legal in an address, but not in a path segment).
"""

from __future__ import annotations

from config import settings

API = settings.API_PREFIX


async def test_toggling_the_notes_policy_leaves_the_allowlists_alone(make_user, reset_instance_config):
    root = await make_user("root")
    r = await root.client.post(f"{API}/settings/registration-domains", json={"domain": "crew.example.com"})
    assert r.status_code == 200
    # A second tab still showing the old list removes nothing by toggling.
    r = await root.client.put(f"{API}/settings", json={"notes_policy_enabled": False})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["notes_policy_enabled"] is False
    assert "crew.example.com" in body["allowed_registration_domains"]


async def test_settings_put_refuses_explicit_nulls(make_user, reset_instance_config):
    root = await make_user("root")
    for field in ("notes_policy_enabled", "allowed_registration_domains", "allowed_registration_emails"):
        r = await root.client.put(f"{API}/settings", json={field: None})
        assert r.status_code == 422, (field, r.status_code)


async def test_an_address_with_a_slash_can_be_removed(make_user, reset_instance_config):
    root = await make_user("root")
    address = "ops/team@example.com"
    r = await root.client.post(f"{API}/settings/registration-emails", json={"email": address})
    assert r.status_code == 200, r.text
    assert address in r.json()["allowed_registration_emails"]
    r = await root.client.delete(f"{API}/settings/registration-emails", params={"email": address})
    assert r.status_code == 200, r.text
    assert address not in r.json()["allowed_registration_emails"]
