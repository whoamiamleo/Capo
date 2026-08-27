"""Notes-usage policy: read, server-recorded versioned acknowledgment, and the
notes-write gate (acknowledgment is server-authoritative, not client-asserted)."""

from __future__ import annotations

import uuid

from config import settings
from helpers import (
    bootstrap,
    create_engagement,
    create_methodology,
    create_test_case,
    list_coverage,
)

API = settings.API_PREFIX


async def _an_item(user) -> str:
    m = await create_methodology(user.client)
    await create_test_case(user.client, m["id"])
    eng = await create_engagement(user.client)
    await bootstrap(user.client, eng["id"], m["id"])
    return (await list_coverage(user.client, eng["id"]))[0]["id"]


async def test_notes_policy_requires_auth(client):
    assert (await client.get(f"{API}/notes-policy")).status_code == 401


async def test_read_policy_shows_text_reminder_and_unacknowledged(make_user):
    from services.notes_policy import POLICY_VERSION

    a = await make_user(role="lead")
    pol = (await a.client.get(f"{API}/notes-policy")).json()
    assert pol["version"] == POLICY_VERSION
    assert pol["enabled"] is True
    assert pol["acknowledged"] is False
    assert "Never put sensitive data in notes" in pol["text"]
    assert pol["reminder"].startswith("⚠️")


# --- The policy says one thing, and says it plainly ------------------------
def test_policy_says_only_what_to_exclude():
    """The policy's whole message is "no sensitive data". It must not drift back
    into prescribing HOW to write notes: an example of good notes invites pasting
    real data to follow it, and every extra line is one more thing skimmed past."""
    from services.notes_policy import POLICY_TEXT, REMINDER_TEXT

    for name, text in (("POLICY_TEXT", POLICY_TEXT), ("REMINDER_TEXT", REMINDER_TEXT)):
        lowered = text.lower()
        assert "never put sensitive data in notes" in lowered, name
        # Named categories of what is forbidden, so the rule is concrete.
        for forbidden in ("credentials", "tokens", "personal data", "customer records"):
            assert forbidden in lowered, f"{name} no longer names {forbidden}"
        # …and no prescription of what TO write.
        for tell in ("describe how", "focus on", "e.g.", "for example", "write \""):
            assert tell not in lowered, f"{name} prescribes how to write notes: {tell}"


def test_policy_text_is_plain_prose():
    """The same no-AI-tell punctuation standard as the chain rationales: no
    semicolons, no colons as sentence punctuation, no em or en dashes."""
    from services.notes_policy import POLICY_TEXT, REMINDER_TEXT

    for name, text in (("POLICY_TEXT", POLICY_TEXT), ("REMINDER_TEXT", REMINDER_TEXT)):
        for banned in (";", ":", "—", "–"):
            assert banned not in text, f"{name} contains a banned character: {banned!r}"


def test_acknowledgment_records_the_text_that_shipped():
    """The recorded text must be the text a user actually saw, so the version and
    the text are one unit: bumping one without the other silently re-gates users
    on identical wording, or records the wrong wording against a version."""
    from services.notes_policy import POLICY_TEXT, POLICY_VERSION

    assert POLICY_VERSION == "2"  # bumped when the text below was rewritten
    assert POLICY_TEXT.startswith("Notes Policy\n")


async def test_notes_write_blocked_without_ack(make_user):
    a = await make_user(role="lead")
    iid = await _an_item(a)
    # A non-notes update is never gated.
    assert (
        await a.client.patch(f"{API}/coverage-items/{iid}", json={"status": "in_progress"})
    ).status_code == 200
    # Writing notes without an acknowledgment is rejected.
    r = await a.client.patch(f"{API}/coverage-items/{iid}", json={"notes": "x"})
    assert r.status_code == 403
    assert "policy" in r.json()["detail"].lower()


async def test_ack_unlocks_notes_and_is_recorded_server_side(db_session, make_user):
    from sqlalchemy import select

    from models.notes_policy import NotesPolicyAcknowledgment
    from services.notes_policy import POLICY_TEXT, POLICY_VERSION

    a = await make_user(role="lead")
    iid = await _an_item(a)

    ack = await a.client.post(f"{API}/notes-policy/acknowledge")
    assert ack.status_code == 201
    assert ack.json()["version"] == POLICY_VERSION and ack.json()["acknowledged_at"]

    pol = (await a.client.get(f"{API}/notes-policy")).json()
    assert pol["acknowledged"] is True

    # Notes write now succeeds.
    r = await a.client.patch(
        f"{API}/coverage-items/{iid}", json={"notes": "tested reflected XSS"}
    )
    assert r.status_code == 200 and r.json()["notes"] == "tested reflected XSS"

    # The acknowledgment is a queryable server-side record (user + version + text + ts).
    row = (
        await db_session.execute(
            select(NotesPolicyAcknowledgment).where(
                NotesPolicyAcknowledgment.user_id == uuid.UUID(a.id)
            )
        )
    ).scalar_one()
    assert row.policy_version == POLICY_VERSION
    assert row.policy_text == POLICY_TEXT
    assert row.created_at is not None


async def test_acknowledge_is_idempotent(make_user):
    a = await make_user(role="lead")
    first = await a.client.post(f"{API}/notes-policy/acknowledge")
    second = await a.client.post(f"{API}/notes-policy/acknowledge")
    assert first.status_code == 201 and second.status_code == 201
    assert first.json()["acknowledged_at"] == second.json()["acknowledged_at"]


async def test_version_bump_forces_reacknowledgment(db_session, make_user, monkeypatch):
    from sqlalchemy import func, select

    import services.notes_policy as np
    from models.notes_policy import NotesPolicyAcknowledgment

    a = await make_user(role="lead")
    iid = await _an_item(a)
    await a.client.post(f"{API}/notes-policy/acknowledge")  # accepts the current version

    monkeypatch.setattr(np, "POLICY_VERSION", "next")
    # An old-version acceptance does not satisfy the new version.
    assert (await a.client.get(f"{API}/notes-policy")).json()["acknowledged"] is False
    assert (
        await a.client.patch(f"{API}/coverage-items/{iid}", json={"notes": "x"})
    ).status_code == 403

    # Re-acknowledging the new version unlocks writes again.
    assert (await a.client.post(f"{API}/notes-policy/acknowledge")).json()["version"] == "next"
    assert (
        await a.client.patch(f"{API}/coverage-items/{iid}", json={"notes": "x"})
    ).status_code == 200

    count = await db_session.scalar(
        select(func.count())
        .select_from(NotesPolicyAcknowledgment)
        .where(NotesPolicyAcknowledgment.user_id == uuid.UUID(a.id))
    )
    assert count == 2  # one row per accepted version


async def test_seam_disabled_allows_notes_without_ack(
    db_session, make_user, reset_instance_config
):
    from services import instance_config

    # The seam now resolves the persisted instance setting; turn it off there.
    await instance_config.set_notes_policy_enabled(db_session, False)
    await db_session.commit()

    a = await make_user(role="lead")  # no acknowledgment
    iid = await _an_item(a)
    assert (await a.client.get(f"{API}/notes-policy")).json()["enabled"] is False
    # With the seam off, enforcement (which reads the flag) lets the write through.
    assert (
        await a.client.patch(f"{API}/coverage-items/{iid}", json={"notes": "x"})
    ).status_code == 200


async def test_no_bypass_via_coverage_item_create(make_user):
    a = await make_user(role="lead")
    m = await create_methodology(a.client)
    tc = await create_test_case(a.client, m["id"])
    eng = await create_engagement(a.client)
    r = await a.client.post(
        f"{API}/coverage-items",
        json={"engagement_id": eng["id"], "test_case_id": tc["id"], "notes": "x"},
    )
    assert r.status_code == 403
