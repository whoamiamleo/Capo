"""Chains as suggestions: one card per test case, always.

The model's central invariant is that a test case is exactly ONE coverage item per
engagement, carrying one state — even when several sources chain to it. Pwning a
finding creates nothing; it only reveals what that finding points at next.
"""

from __future__ import annotations

import uuid

from config import settings
from helpers import (
    edge,
    bootstrap,
    coverage_by_test_case,
    create_engagement,
    external_id_map,
    list_coverage,
    methodology_id_by_name,
    methodology_seed_payload,
    seed,
)
from seeder import METHODOLOGIES_DIR, load_seed, seed_methodology
from services import coverage as svc

API = settings.API_PREFIX


def _name() -> str:
    return f"Methodology-{uuid.uuid4().hex[:10]}"


async def _setup(db_session, user, chains=None):
    """Seed a methodology, bootstrap an engagement; return (eid, items keyed by
    external_id). There is exactly one item per test case, by construction."""
    name = _name()
    await seed(db_session, methodology_seed_payload(name, chains=chains))
    mid = await methodology_id_by_name(user.client, name)
    eng = await create_engagement(user.client)
    await bootstrap(user.client, eng["id"], mid)
    ext = await external_id_map(user.client, mid)
    cov = await coverage_by_test_case(user.client, eng["id"])
    return eng["id"], {x: cov[tc_id] for x, tc_id in ext.items()}


async def _pwn(client, item_id, **extra):
    r = await client.patch(
        f"{API}/coverage-items/{item_id}", json={"chaining_flag": True, **extra}
    )
    assert r.status_code == 200, r.text
    return r.json()


# --- One card per test case ------------------------------------------------
async def test_bootstrap_creates_exactly_one_item_per_test_case(db_session, make_user):
    a = await make_user()
    eid, items = await _setup(db_session, a)

    cov = await list_coverage(a.client, eid)
    assert len(cov) == 3  # T-01, T-02, T-03 — the whole methodology, once each
    assert len({c["test_case_id"] for c in cov}) == 3
    assert set(items) == {"T-01", "T-02", "T-03"}


async def test_bootstrap_is_idempotent(db_session, make_user):
    """Re-bootstrapping never adds a second card for a test case."""
    a = await make_user()
    name = _name()
    await seed(db_session, methodology_seed_payload(name))
    mid = await methodology_id_by_name(a.client, name)
    eng = await create_engagement(a.client)
    await bootstrap(a.client, eng["id"], mid)
    again = await bootstrap(a.client, eng["id"], mid)

    assert again == []  # nothing new to create
    cov = await list_coverage(a.client, eng["id"])
    assert len(cov) == 3
    assert len({c["test_case_id"] for c in cov}) == 3


async def test_pwn_creates_no_rows(db_session, make_user):
    """Pwning is a state change on one card. It materialises nothing."""
    a = await make_user()
    eid, items = await _setup(db_session, a)
    before = await list_coverage(a.client, eid)

    await _pwn(a.client, items["T-01"]["id"])

    after = await list_coverage(a.client, eid)
    assert len(after) == len(before) == 3
    assert {c["id"] for c in after} == {c["id"] for c in before}
    # The chained-to test case is untouched: still one card, still not started.
    t02 = next(c for c in after if c["test_case_id"] == items["T-02"]["test_case_id"])
    assert t02["status"] == "not_started"
    assert t02["chaining_flag"] is False


async def test_unpwn_deletes_nothing(db_session, make_user):
    a = await make_user()
    eid, items = await _setup(db_session, a)
    await _pwn(a.client, items["T-01"]["id"])
    await a.client.patch(
        f"{API}/coverage-items/{items['T-01']['id']}", json={"chaining_flag": False}
    )
    assert len(await list_coverage(a.client, eid)) == 3


async def test_target_chained_from_two_sources_is_one_card(db_session, make_user):
    """The duplicate-card regression: T-03 is reachable from both T-01 and T-02
    and must still be exactly one card with one state."""
    a = await make_user()
    chains = [
        {"from": "T-01", "to": [edge("T-03", "alpha reaches charlie")]},
        {"from": "T-02", "to": [edge("T-03", "bravo reaches charlie")]},
    ]
    eid, items = await _setup(db_session, a, chains=chains)

    await _pwn(a.client, items["T-01"]["id"])
    await _pwn(a.client, items["T-02"]["id"])

    cov = await list_coverage(a.client, eid)
    t03_id = items["T-03"]["test_case_id"]
    assert [c["test_case_id"] for c in cov].count(t03_id) == 1
    assert len(cov) == 3

    # Both sources suggest it, and both suggest the SAME card.
    from_t01 = await svc.chain_suggestions(db_session, uuid.UUID(items["T-01"]["id"]))
    from_t02 = await svc.chain_suggestions(db_session, uuid.UUID(items["T-02"]["id"]))
    assert [str(s.id) for s in from_t01] == [items["T-03"]["id"]]
    assert [str(s.id) for s in from_t02] == [items["T-03"]["id"]]


async def test_state_is_per_test_case(db_session, make_user):
    """Working a chained-to test case updates the one card everyone sees."""
    a = await make_user()
    eid, items = await _setup(db_session, a)
    await _pwn(a.client, items["T-01"]["id"])

    r = await a.client.patch(
        f"{API}/coverage-items/{items['T-02']['id']}", json={"status": "completed"}
    )
    assert r.status_code == 200, r.text

    cov = await coverage_by_test_case(a.client, eid)
    assert cov[items["T-02"]["test_case_id"]]["status"] == "completed"
    assert len(await list_coverage(a.client, eid)) == 3


async def test_coverage_item_carries_no_parent(db_session, make_user):
    """The occurrence model is gone from the API surface entirely."""
    a = await make_user()
    eid, _ = await _setup(db_session, a)
    for item in await list_coverage(a.client, eid):
        assert "parent_id" not in item


# --- Suggestions -----------------------------------------------------------
async def test_suggestions_are_the_sources_outgoing_edges(db_session, make_user):
    a = await make_user()
    _, items = await _setup(db_session, a)  # default chain: T-01 -> T-02

    suggestions = await svc.chain_suggestions(db_session, uuid.UUID(items["T-01"]["id"]))
    assert [str(s.id) for s in suggestions] == [items["T-02"]["id"]]


async def test_no_suggestions_for_a_test_case_that_chains_nowhere(db_session, make_user):
    a = await make_user()
    _, items = await _setup(db_session, a)  # only T-01 chains
    assert await svc.chain_suggestions(db_session, uuid.UUID(items["T-03"]["id"])) == []


async def test_suggestions_are_one_hop_never_the_chain_beyond(db_session, make_user):
    a = await make_user()
    chains = [
        {"from": "T-01", "to": [edge("T-02", "a to b")]},
        {"from": "T-02", "to": [edge("T-03", "b to c")]},
    ]
    _, items = await _setup(db_session, a, chains=chains)

    # T-01 suggests T-02 alone; what T-02 suggests is T-02's card's business.
    from_t01 = await svc.chain_suggestions(db_session, uuid.UUID(items["T-01"]["id"]))
    assert [str(s.id) for s in from_t01] == [items["T-02"]["id"]]


async def test_a_graph_cycle_needs_no_guard(db_session, make_user):
    """T-01 <-> T-02 is a legitimate graph. With nothing to materialise there is
    nothing to recurse into, so each simply suggests the other, once."""
    a = await make_user()
    chains = [
        {"from": "T-01", "to": [edge("T-02", "a to b")]},
        {"from": "T-02", "to": [edge("T-01", "b back to a")]},
    ]
    eid, items = await _setup(db_session, a, chains=chains)
    await _pwn(a.client, items["T-01"]["id"])
    await _pwn(a.client, items["T-02"]["id"])

    from_t01 = await svc.chain_suggestions(db_session, uuid.UUID(items["T-01"]["id"]))
    from_t02 = await svc.chain_suggestions(db_session, uuid.UUID(items["T-02"]["id"]))
    assert [str(s.id) for s in from_t01] == [items["T-02"]["id"]]
    assert [str(s.id) for s in from_t02] == [items["T-01"]["id"]]
    assert len(await list_coverage(a.client, eid)) == 3  # still one card each


# --- Coverage math ---------------------------------------------------------
async def test_coverage_math_over_the_single_cards(db_session, make_user):
    a = await make_user()
    eid, items = await _setup(db_session, a)  # 3 test cases

    before = (await a.client.get(f"{API}/engagements/{eid}/coverage-summary")).json()
    assert before["total"] == 3
    # Occurrences are gone, so is the field that reported them.
    assert "chain_occurrences" not in before
    assert "chain_by_status" not in before

    # Pwning cannot move the denominator — it creates nothing.
    await _pwn(a.client, items["T-01"]["id"])
    after = (await a.client.get(f"{API}/engagements/{eid}/coverage-summary")).json()
    assert after["total"] == 3

    await a.client.patch(
        f"{API}/coverage-items/{items['T-01']['id']}", json={"status": "completed"}
    )
    s = (await a.client.get(f"{API}/engagements/{eid}/coverage-summary")).json()
    assert s["completion_percent"] == 33.33
    assert s["total"] == 3


# --- Scale (full WSTG) -----------------------------------------------------
async def test_bootstrap_full_wstg_scale(db_session, make_user):
    a = await make_user()
    seed_def = load_seed(METHODOLOGIES_DIR / "owasp_wstg_v4.2.json")
    await seed_methodology(db_session, seed_def)
    await db_session.commit()
    mid = await methodology_id_by_name(a.client, seed_def.name)

    eng = await create_engagement(a.client)
    created = await bootstrap(a.client, eng["id"], mid)
    assert len(created) >= 95
    cov = await list_coverage(a.client, eng["id"])
    assert len(cov) >= 95
    # One card per test case across the whole real methodology.
    assert len({c["test_case_id"] for c in cov}) == len(cov)


async def test_full_wstg_idor_chain_suggests_privilege_escalation(db_session, make_user):
    """Against real WSTG: confirming IDOR suggests privilege escalation — and
    leaves the board at exactly one card per test case."""
    a = await make_user()
    seed_def = load_seed(METHODOLOGIES_DIR / "owasp_wstg_v4.2.json")
    await seed_methodology(db_session, seed_def)
    await db_session.commit()
    mid = await methodology_id_by_name(a.client, seed_def.name)
    eng = await create_engagement(a.client)
    await bootstrap(a.client, eng["id"], mid)
    cov = await coverage_by_test_case(a.client, eng["id"])
    ext = await external_id_map(a.client, mid)

    idor_item = cov[ext["WSTG-ATHZ-04"]]
    before = len(await list_coverage(a.client, eng["id"]))
    await _pwn(a.client, idor_item["id"])

    suggestions = await svc.chain_suggestions(db_session, uuid.UUID(idor_item["id"]))
    assert ext["WSTG-ATHZ-03"] in {str(s.test_case_id) for s in suggestions}
    # …and it points at the existing card, having created nothing.
    assert {str(s.id) for s in suggestions} <= {c["id"] for c in cov.values()}
    assert len(await list_coverage(a.client, eng["id"])) == before


async def test_full_wstg_multi_source_target_stays_one_card(db_session, make_user):
    """Real WSTG has test cases chained to from several sources. Pwning every
    source must still leave exactly one card per test case."""
    a = await make_user()
    seed_def = load_seed(METHODOLOGIES_DIR / "owasp_wstg_v4.2.json")
    await seed_methodology(db_session, seed_def)
    await db_session.commit()
    mid = await methodology_id_by_name(a.client, seed_def.name)
    eng = await create_engagement(a.client)
    await bootstrap(a.client, eng["id"], mid)
    cov = await list_coverage(a.client, eng["id"])

    # Real WSTG must actually exercise the multi-source case, or this proves nothing.
    targets: dict[str, int] = {}
    for chain in seed_def.chains:
        for target in chain.to:
            targets[target.id] = targets.get(target.id, 0) + 1
    assert [tid for tid, n in targets.items() if n > 1], "no multi-source chain target"

    # Pwn every card — i.e. every source of everything — at once.
    for item in cov:
        await _pwn(a.client, item["id"])

    after = await list_coverage(a.client, eng["id"])
    assert len(after) == len(cov)
    assert len({c["test_case_id"] for c in after}) == len(after)
