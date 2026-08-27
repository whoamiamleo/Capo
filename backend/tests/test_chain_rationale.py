"""Chain-edge rationale: authored per edge, persisted, exposed read-only.

Every chain edge in a methodology file carries a ``rationale`` — WHY pwning the
source makes the target worth trying. It is authored per EDGE, so it belongs to
the edge and not to either endpoint: the same target reached from two different
sources is unlocked for two different reasons. These tests pin that down through
the seeder, the association row, and the API.
"""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from config import settings
from helpers import (
    create_methodology,
    create_test_case,
    edge,
    methodology_id_by_name,
    methodology_seed_payload,
    seed,
)
from schemas.seed import MethodologySeed
from seeder import METHODOLOGIES_DIR, load_seed

API = settings.API_PREFIX


def _name() -> str:
    return f"Rationale-{uuid.uuid4().hex[:10]}"


async def _cases_by_external(client, methodology_id: str) -> dict:
    tcs = (
        await client.get(
            f"{API}/test-cases", params={"methodology_id": methodology_id, "limit": 500}
        )
    ).json()
    return {tc["external_id"]: tc for tc in tcs}


def _edge(source: dict, target_id: str) -> dict | None:
    return next((c for c in source["chained_test_cases"] if c["id"] == target_id), None)


# --- Seeded rationale reaches the API --------------------------------------
async def test_seeded_rationale_is_exposed_on_the_chain_edge(db_session, make_user):
    user = await make_user()
    name = _name()
    await seed(db_session, methodology_seed_payload(name))  # T-01 -> T-02
    mid = await methodology_id_by_name(user.client, name)

    by_ext = await _cases_by_external(user.client, mid)
    edge = _edge(by_ext["T-01"], by_ext["T-02"]["id"])
    assert edge is not None
    assert edge["rationale"] == "alpha unlocks bravo"


async def test_rationale_belongs_to_the_edge_not_the_target(db_session, make_user):
    """The trap this guards: T-03 is chained from BOTH T-01 and T-02, for
    different reasons. A rationale hung off the shared target test case would let
    one edge's reasoning overwrite the other's — both refs must keep their own.
    """
    user = await make_user()
    name = _name()
    payload = methodology_seed_payload(
        name,
        chains=[
            {"from": "T-01", "to": [edge("T-03", "alpha reason")]},
            {"from": "T-02", "to": [edge("T-03", "bravo reason")]},
        ],
    )
    await seed(db_session, payload)
    mid = await methodology_id_by_name(user.client, name)

    by_ext = await _cases_by_external(user.client, mid)
    target_id = by_ext["T-03"]["id"]
    assert _edge(by_ext["T-01"], target_id)["rationale"] == "alpha reason"
    assert _edge(by_ext["T-02"], target_id)["rationale"] == "bravo reason"


async def test_one_source_many_targets_each_keeps_its_OWN_rationale(
    db_session, make_user
):
    """THE bug this format change fixes: one source, two targets. The old format
    hoisted a single rationale over the whole `to` list, so both targets showed the
    same generic string. Each edge must now carry its own distinct reason.
    """
    user = await make_user()
    name = _name()
    payload = methodology_seed_payload(
        name,
        chains=[
            {
                "from": "T-01",
                "to": [
                    edge("T-02", "bravo-specific reason"),
                    edge("T-03", "charlie-specific reason"),
                ],
            },
        ],
    )
    await seed(db_session, payload)
    mid = await methodology_id_by_name(user.client, name)

    by_ext = await _cases_by_external(user.client, mid)
    src = by_ext["T-01"]
    bravo = _edge(src, by_ext["T-02"]["id"])["rationale"]
    charlie = _edge(src, by_ext["T-03"]["id"])["rationale"]
    assert bravo == "bravo-specific reason"
    assert charlie == "charlie-specific reason"
    assert bravo != charlie  # the regression guard: no shared broadcast string


# --- The format forbids a shared/absent rationale --------------------------
def test_format_rejects_an_edge_without_its_own_rationale():
    payload = methodology_seed_payload(_name(), chains=[{"from": "T-01", "to": [{"id": "T-02"}]}])
    with pytest.raises(ValidationError):
        MethodologySeed.model_validate(payload)


def test_format_rejects_an_empty_rationale():
    payload = methodology_seed_payload(
        _name(), chains=[{"from": "T-01", "to": [{"id": "T-02", "rationale": ""}]}]
    )
    with pytest.raises(ValidationError):
        MethodologySeed.model_validate(payload)


def test_format_rejects_the_old_shared_rationale_shape():
    """The superseded shape — bare target ids plus one entry-level rationale — is
    rejected outright rather than silently loading with a broadcast string."""
    payload = methodology_seed_payload(
        _name(), chains=[{"from": "T-01", "to": ["T-02", "T-03"], "rationale": "shared"}]
    )
    with pytest.raises(ValidationError):
        MethodologySeed.model_validate(payload)


async def test_reseeding_updates_the_rationale_in_place(db_session, make_user):
    user = await make_user()
    name = _name()
    await seed(db_session, methodology_seed_payload(name))
    mid = await methodology_id_by_name(user.client, name)

    await seed(
        db_session,
        methodology_seed_payload(
            name, chains=[{"from": "T-01", "to": [edge("T-02", "revised reason")]}]
        ),
    )
    by_ext = await _cases_by_external(user.client, mid)
    assert _edge(by_ext["T-01"], by_ext["T-02"]["id"])["rationale"] == "revised reason"


async def test_reseeding_removes_an_edge_the_file_no_longer_authors(
    db_session, make_user
):
    """Cutting an edge from the file must actually remove it on re-seed.

    The chain graph is declarative. The trap: when a source's LAST target is cut,
    the source disappears from the file's chain entries entirely — so a rebuild
    that only clears "sources mentioned in the file" never clears it, and the cut
    edge lingers forever in an already-seeded database.
    """
    user = await make_user()
    name = _name()
    # T-01 -> T-02 is T-01's only edge; T-03 -> T-02 is untouched.
    await seed(
        db_session,
        methodology_seed_payload(
            name,
            chains=[
                {"from": "T-01", "to": [edge("T-02", "doomed edge")]},
                {"from": "T-03", "to": [edge("T-02", "surviving edge")]},
            ],
        ),
    )
    mid = await methodology_id_by_name(user.client, name)
    by_ext = await _cases_by_external(user.client, mid)
    assert _edge(by_ext["T-01"], by_ext["T-02"]["id"]) is not None

    # Re-seed with T-01's entry gone entirely (the membership-audit case).
    result = await seed(
        db_session,
        methodology_seed_payload(
            name, chains=[{"from": "T-03", "to": [edge("T-02", "surviving edge")]}]
        ),
    )
    assert result.chains == 1

    by_ext = await _cases_by_external(user.client, mid)
    assert _edge(by_ext["T-01"], by_ext["T-02"]["id"]) is None  # gone, not lingering
    assert _edge(by_ext["T-03"], by_ext["T-02"]["id"])["rationale"] == "surviving edge"


async def test_rationale_is_optional_and_null_for_api_wired_chains(make_user):
    """Edges wired ad hoc through the API carry no authored reasoning — the field
    is present and null rather than absent, and nothing breaks."""
    root = await make_user(role="root")
    m = await create_methodology(name=_name())
    target = await create_test_case(methodology_id=m["id"], name="Target")
    source = await create_test_case(
        methodology_id=m["id"], name="Source", chained=[target["id"]]
    )

    got = (await root.client.get(f"{API}/test-cases/{source['id']}")).json()
    edge = _edge(got, target["id"])
    assert edge is not None
    assert edge["rationale"] is None


# --- The real shipped methodology ------------------------------------------
async def test_wstg_edges_carry_their_authored_rationale(db_session, make_user):
    """The published WSTG file authors a rationale on every edge; seeding must
    persist them rather than discard them (which is what used to happen)."""
    user = await make_user()
    seed_def = load_seed(METHODOLOGIES_DIR / "owasp_wstg_v4.2.json")
    await seed(db_session, seed_def.model_dump(by_alias=True))
    mid = await methodology_id_by_name(user.client, "OWASP Web Security Testing Guide")

    by_ext = await _cases_by_external(user.client, mid)

    # Every authored edge in the file resolves to a stored, non-empty rationale.
    checked = 0
    for chain in seed_def.chains:
        source = by_ext[chain.from_id]
        for target in chain.to:
            got = _edge(source, by_ext[target.id]["id"])
            assert got is not None, f"{chain.from_id} -> {target.id} missing"
            assert got["rationale"] == target.rationale
            assert got["rationale"]
            checked += 1
    assert checked == 45  # every edge in the shipped file

    # Spot-check a known edge end to end.
    idor = by_ext["WSTG-ATHZ-04"]
    privesc_id = by_ext["WSTG-ATHZ-03"]["id"]
    assert "administrator's object" in _edge(idor, privesc_id)["rationale"]


def test_every_wstg_edge_has_a_distinct_rationale():
    """No two edges in the shipped file share a rationale string. A repeated text
    is the old broadcast bug reappearing: it means one sentence is being stretched
    to cover more than one target."""
    seed_def = load_seed(METHODOLOGIES_DIR / "owasp_wstg_v4.2.json")
    texts = [t.rationale for c in seed_def.chains for t in c.to]
    assert len(texts) == 45
    dupes = sorted({t for t in texts if texts.count(t) > 1})
    assert not dupes, f"rationale text shared by multiple edges: {dupes}"


def test_no_rationale_uses_semicolon_colon_or_em_dash():
    """Rationales read as human prose: no semicolons, colons or em/en dashes used
    as sentence-joiners. Plain sentences, commas and 'and' instead. Hyphens in
    compound words (confirmed-valid, cross-origin, HttpOnly) are fine — only the
    listed characters are banned. Guards against reintroduction on future edits."""
    seed_def = load_seed(METHODOLOGIES_DIR / "owasp_wstg_v4.2.json")
    banned = {";": "semicolon", ":": "colon", "—": "em dash", "–": "en dash"}
    offenders = [
        (c.from_id, t.id, name)
        for c in seed_def.chains
        for t in c.to
        for ch, name in banned.items()
        if ch in t.rationale
    ]
    assert not offenders, f"rationale text contains banned punctuation: {offenders}"


def test_wstg_multi_target_sources_say_different_things():
    """Every source with more than one target explains each one differently —
    directly asserting the IDNT-04 symptom is gone across the whole file."""
    seed_def = load_seed(METHODOLOGIES_DIR / "owasp_wstg_v4.2.json")
    multi = [c for c in seed_def.chains if len(c.to) > 1]
    assert multi, "expected the shipped file to still have multi-target sources"
    for chain in multi:
        texts = [t.rationale for t in chain.to]
        assert len(set(texts)) == len(texts), f"{chain.from_id} reuses a rationale"


async def test_wstg_sqli_to_auth_bypass_reflects_multiple_paths(db_session, make_user):
    """SQLi → auth bypass is not merely login-query injection: DB access collapses
    authentication by several routes. The rationale must say so."""
    user = await make_user()
    seed_def = load_seed(METHODOLOGIES_DIR / "owasp_wstg_v4.2.json")
    await seed(db_session, seed_def.model_dump(by_alias=True))
    mid = await methodology_id_by_name(user.client, "OWASP Web Security Testing Guide")

    by_ext = await _cases_by_external(user.client, mid)
    got = _edge(by_ext["WSTG-INPV-05"], by_ext["WSTG-ATHN-04"]["id"])
    assert got is not None
    text = got["rationale"].lower()
    assert "session token" in text
    assert "password-reset token" in text or "reset token" in text
    assert "credential store" in text
