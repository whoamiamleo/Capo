"""Methodology seeder: idempotency, validation, update semantics, real WSTG file."""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from config import settings
from helpers import (
    edge,
    bootstrap,
    create_engagement,
    external_id_map,
    list_coverage,
    methodology_id_by_name,
    methodology_seed_payload,
    seed,
)
from schemas.seed import MethodologySeed
from seeder import METHODOLOGIES_DIR, load_seed, seed_methodology

API = settings.API_PREFIX


def _name() -> str:
    return f"Methodology-{uuid.uuid4().hex[:10]}"


async def test_seed_inserts_then_is_idempotent(db_session, make_user):
    a = await make_user()
    name = _name()
    payload = methodology_seed_payload(name)

    first = await seed(db_session, payload)
    assert (first.inserted, first.updated, first.chains) == (3, 0, 1)

    second = await seed(db_session, payload)
    assert (second.inserted, second.updated, second.chains) == (0, 3, 1)

    mid = await methodology_id_by_name(a.client, name)
    ext = await external_id_map(a.client, mid)
    assert set(ext) == {"T-01", "T-02", "T-03"}  # no duplicates after re-seed


async def test_seed_resolves_chains(db_session, make_user):
    a = await make_user()
    name = _name()
    await seed(db_session, methodology_seed_payload(name))
    mid = await methodology_id_by_name(a.client, name)

    full = (await a.client.get(f"{API}/methodologies/{mid}")).json()
    t01 = next(tc for tc in full["test_cases"] if tc["external_id"] == "T-01")
    assert [c["external_id"] for c in t01["chained_test_cases"]] == ["T-02"]


async def test_seed_applies_reference_and_priority(db_session, make_user):
    a = await make_user()
    name = _name()
    await seed(db_session, methodology_seed_payload(name))
    mid = await methodology_id_by_name(a.client, name)
    tcs = (
        await a.client.get(
            f"{API}/test-cases", params={"methodology_id": mid, "limit": 500}
        )
    ).json()
    t01 = next(tc for tc in tcs if tc["external_id"] == "T-01")
    # Direct per-case reference_url (authored verbatim — no composition).
    assert t01["reference_url"] == "https://example.test/a/01-Alpha"
    assert t01["base_priority"] == "high"


def test_validation_rejects_duplicate_ids():
    payload = methodology_seed_payload(_name())
    payload["categories"][0]["test_cases"].append(
        {"id": "T-01", "order": 4, "name": "dup", "base_priority": "low"}
    )
    with pytest.raises(ValidationError, match="Duplicate test case id"):
        MethodologySeed.model_validate(payload)


def test_validation_rejects_unknown_chain_reference():
    payload = methodology_seed_payload(_name())
    payload["chains"] = [{"from": "T-01", "to": [edge("T-99")]}]
    with pytest.raises(ValidationError):
        MethodologySeed.model_validate(payload)


def test_validation_rejects_self_chain():
    payload = methodology_seed_payload(_name())
    payload["chains"] = [{"from": "T-01", "to": [edge("T-01")]}]
    with pytest.raises(ValidationError):
        MethodologySeed.model_validate(payload)


def test_validation_rejects_duplicate_chain_edge_across_entries():
    payload = methodology_seed_payload(_name())
    # Same (from, to) edge authored twice in separate entries.
    payload["chains"] = [
        {"from": "T-01", "to": [edge("T-02", "first")]},
        {"from": "T-01", "to": [edge("T-02", "dup")]},
    ]
    with pytest.raises(ValidationError, match="Duplicate chain edge"):
        MethodologySeed.model_validate(payload)


def test_validation_rejects_duplicate_chain_edge_within_to_list():
    payload = methodology_seed_payload(_name())
    # Same target repeated inside a single `to` list.
    payload["chains"] = [{"from": "T-01", "to": [edge("T-02", "a"), edge("T-02", "b")]}]
    with pytest.raises(ValidationError, match="Duplicate chain edge"):
        MethodologySeed.model_validate(payload)


def test_validation_rejects_bad_priority():
    payload = methodology_seed_payload(_name())
    payload["categories"][0]["test_cases"][0]["base_priority"] = "apocalyptic"
    with pytest.raises(ValidationError):
        MethodologySeed.model_validate(payload)


def test_reference_url_is_optional():
    """A test case may omit reference_url entirely — it loads as None."""
    payload = methodology_seed_payload(_name())
    del payload["categories"][0]["test_cases"][0]["reference_url"]
    seed = MethodologySeed.model_validate(payload)  # no error
    t01 = next(tc for tc in seed.categories[0].test_cases if tc.id == "T-01")
    assert t01.reference_url is None


@pytest.mark.parametrize(
    "bad", ["not-a-url", "/relative/path", "ftp://example.test/x", "example.test/x", ""]
)
def test_validation_rejects_non_absolute_reference_url(bad):
    payload = methodology_seed_payload(_name())
    payload["categories"][0]["test_cases"][0]["reference_url"] = bad
    with pytest.raises(ValidationError, match="absolute http"):
        MethodologySeed.model_validate(payload)


def test_composition_fields_are_rejected():
    """The removed composition mechanism is gone: a file using reference_base /
    reference_path / page is REJECTED (extra keys forbidden), so the format is
    unambiguous — there is exactly one way to express a reference."""
    base = methodology_seed_payload(_name())

    with_ref_base = {**base, "reference_base": "https://example.test/"}
    with pytest.raises(ValidationError):
        MethodologySeed.model_validate(with_ref_base)

    with_ref_path = {
        **base,
        "categories": [{**base["categories"][0], "reference_path": "a/"}],
    }
    with pytest.raises(ValidationError):
        MethodologySeed.model_validate(with_ref_path)

    tc0 = base["categories"][0]["test_cases"][0]
    with_page = {
        **base,
        "categories": [
            {
                **base["categories"][0],
                "test_cases": [{**tc0, "page": "01-Alpha"}] + base["categories"][0]["test_cases"][1:],
            }
        ],
    }
    with pytest.raises(ValidationError):
        MethodologySeed.model_validate(with_page)


def test_wstg_seed_every_case_has_direct_absolute_reference_url():
    """All 97 WSTG cases carry a direct absolute OWASP reference_url (no page)."""
    from seeder import METHODOLOGIES_DIR, load_seed

    seed = load_seed(METHODOLOGIES_DIR / "owasp_wstg_v4.2.json")
    cases = [tc for cat in seed.categories for tc in cat.test_cases]
    assert len(cases) == 97
    for tc in cases:
        assert tc.reference_url is not None
        assert tc.reference_url.startswith("https://owasp.org/")
        assert " " not in tc.reference_url


async def test_migrated_wstg_reference_urls_match_pre_migration(db_session, make_user):
    """Equivalence: the migrated (direct-URL) file produces the SAME reference_url
    for every case as the pre-migration composition did, against a frozen snapshot
    captured before the format change."""
    import json
    from pathlib import Path

    from seeder import METHODOLOGIES_DIR, seed_from_files

    snapshot = json.loads(
        (Path(__file__).resolve().parent / "data" / "wstg_reference_urls_pre_migration.json")
        .read_text(encoding="utf-8")
    )
    assert len(snapshot) == 97

    a = await make_user()
    await seed_from_files(db_session, [METHODOLOGIES_DIR / "owasp_wstg_v4.2.json"])
    mid = await methodology_id_by_name(a.client, "OWASP Web Security Testing Guide")
    tcs = (
        await a.client.get(f"{API}/test-cases", params={"methodology_id": mid, "limit": 500})
    ).json()

    by_ext = {tc["external_id"]: tc["reference_url"] for tc in tcs}
    assert len(by_ext) == 97
    for external_id, expected_url in snapshot.items():
        assert by_ext[external_id] == expected_url, external_id


async def test_update_retains_removed_cases_and_protects_coverage(db_session, make_user):
    """Re-seeding without a test case must not delete it or its coverage items."""
    a = await make_user()
    name = _name()
    await seed(db_session, methodology_seed_payload(name))
    mid = await methodology_id_by_name(a.client, name)

    eng = await create_engagement(a.client)
    await bootstrap(a.client, eng["id"], mid)
    assert len(await list_coverage(a.client, eng["id"])) == 3

    # Re-seed: rename T-01, drop T-02, keep T-03 (no chains now).
    updated_payload = {
        "name": name,
        "version": "1.0",
        "categories": [
            {
                "key": "A",
                "name": "Category A",
                "order": 1,
                "test_cases": [
                    {"id": "T-01", "order": 1, "name": "Alpha Renamed", "base_priority": "high",
                     "reference_url": "https://example.test/a/01-Alpha"},
                    {"id": "T-03", "order": 3, "name": "Charlie", "base_priority": "low",
                     "reference_url": "https://example.test/a/03-Charlie"},
                ],
            }
        ],
        "chains": [],
    }
    result = await seed(db_session, updated_payload)
    assert "T-02" in result.retained  # retained, not deleted
    assert result.updated == 2 and result.inserted == 0

    # T-02's coverage item is still intact on the live engagement.
    assert len(await list_coverage(a.client, eng["id"])) == 3
    ext = await external_id_map(a.client, mid)
    assert "T-02" in ext  # test case retained in catalogue

    tcs = (
        await a.client.get(
            f"{API}/test-cases", params={"methodology_id": mid, "limit": 500}
        )
    ).json()
    assert next(t["name"] for t in tcs if t["external_id"] == "T-01") == "Alpha Renamed"


async def test_fresh_prod_deploy_seeds_methodology_idempotently(db_session, make_user):
    """A fresh install's first boot loads every file in ``METHODOLOGIES_DIR``
    (``python -m seeder --if-empty`` in entrypoint.prod.sh, which runs
    ``seed_from_files`` when the catalogue is empty), and ``make prod-seed`` re-runs
    the same load. This mirrors that path and asserts the fresh-deploy guarantee
    the bug was about:

      * after seeding, the bootstrap dropdown source (``GET /methodologies``) lists
        OWASP WSTG v4.2 with all 97 cases;
      * a fresh engagement can BOOTSTRAP coverage against it (the reported break);
      * re-running the seeder (a restart) does NOT duplicate the methodology or its
        test cases — it is idempotent.
    """
    from seeder import METHODOLOGIES_DIR, seed_from_files

    user = await make_user()
    paths = sorted(METHODOLOGIES_DIR.glob("*.json"))
    assert paths, "the production image must ship methodology seed files"

    # First boot into an empty catalogue: seed everything.
    await seed_from_files(db_session, paths)

    def _wstg(methodologies):
        return [
            m for m in methodologies
            if m["name"] == "OWASP Web Security Testing Guide" and m["version"] == "4.2"
        ]

    listed = (
        await user.client.get(f"{API}/methodologies", params={"limit": 500})
    ).json()
    wstg = _wstg(listed)
    assert len(wstg) == 1, "WSTG must appear exactly once in the dropdown"
    mid = wstg[0]["id"]
    detail = (await user.client.get(f"{API}/methodologies/{mid}")).json()
    assert len(detail["test_cases"]) == 97

    # A fresh engagement bootstraps coverage against WSTG (the broken flow).
    eng = await create_engagement(user.client)
    await bootstrap(user.client, eng["id"], mid)
    assert len(await list_coverage(user.client, eng["id"])) == 97

    # make prod-seed: idempotent, same methodology id, still 97 cases, no dup.
    await seed_from_files(db_session, paths)
    relisted = (
        await user.client.get(f"{API}/methodologies", params={"limit": 500})
    ).json()
    assert [m["id"] for m in _wstg(relisted)] == [mid]  # still exactly one
    detail2 = (await user.client.get(f"{API}/methodologies/{mid}")).json()
    assert len(detail2["test_cases"]) == 97  # not duplicated on re-run


def test_real_wstg_file_validates():
    seed_def = load_seed(METHODOLOGIES_DIR / "owasp_wstg_v4.2.json")
    assert seed_def.name == "OWASP Web Security Testing Guide"
    assert seed_def.version == "4.2"
    ids = seed_def.all_test_case_ids()
    assert len(ids) >= 95  # full WSTG v4.2 set
    assert "WSTG-ATHZ-04" in ids and "WSTG-INPV-05" in ids


# The strong-default edges authored on top of the original 17, as they stand after
# the membership audit (see WSTG_CUT_EDGES for what it removed).
WSTG_NEW_EDGES = [
    ("WSTG-CONF-03", "WSTG-CONF-04"),
    ("WSTG-CONF-04", "WSTG-ATHN-02"),
    ("WSTG-CONF-05", "WSTG-ATHN-02"),
    ("WSTG-CONF-06", "WSTG-BUSL-09"),
    ("WSTG-CONF-11", "WSTG-ATHN-02"),
    ("WSTG-IDNT-02", "WSTG-IDNT-04"),
    ("WSTG-IDNT-05", "WSTG-IDNT-04"),
    ("WSTG-ATHN-05", "WSTG-SESS-09"),
    ("WSTG-ATHN-08", "WSTG-ATHN-09"),
    ("WSTG-ATHN-09", "WSTG-ATHZ-03"),
    ("WSTG-ATHN-10", "WSTG-ATHN-04"),
    ("WSTG-ATHZ-01", "WSTG-INPV-11"),
    ("WSTG-SESS-02", "WSTG-SESS-09"),
    ("WSTG-SESS-04", "WSTG-SESS-09"),
    ("WSTG-SESS-08", "WSTG-ATHN-04"),
    ("WSTG-INPV-05", "WSTG-INPV-11"),
    ("WSTG-INPV-06", "WSTG-ATHN-04"),
    ("WSTG-INPV-07", "WSTG-INPV-19"),
    ("WSTG-INPV-08", "WSTG-INPV-12"),
    ("WSTG-INPV-09", "WSTG-ATHN-04"),
    ("WSTG-INPV-15", "WSTG-ATHN-04"),
    ("WSTG-INPV-17", "WSTG-ATHN-09"),
    ("WSTG-INPV-19", "WSTG-CONF-05"),
    ("WSTG-CRYP-02", "WSTG-ATHN-04"),
    ("WSTG-BUSL-08", "WSTG-BUSL-09"),
    ("WSTG-CLNT-01", "WSTG-SESS-09"),
    ("WSTG-CLNT-03", "WSTG-CLNT-01"),
    ("WSTG-CLNT-11", "WSTG-CLNT-01"),
    ("WSTG-APIT-01", "WSTG-ATHZ-02"),
    # Authored by the membership audit, replacing weaker edges it cut.
    ("WSTG-ATHN-03", "WSTG-ATHN-07"),
    ("WSTG-IDNT-04", "WSTG-ATHN-03"),
    ("WSTG-CONF-05", "WSTG-ATHN-04"),
]

# Edges that must NOT be authored. Recon→recon chaining is deferred to a future
# context-aware layer; the rest were removed by the membership audit for failing the
# obvious/strong-default bar (category errors where OS-level execution was conflated
# with app-role escalation, mis-targets, and situational edges). Re-authoring any of
# them should fail loudly rather than quietly re-enter the graph.
WSTG_CUT_EDGES = [
    ("WSTG-INFO-03", "WSTG-CONF-05"),
    ("WSTG-INFO-04", "WSTG-CONF-05"),
    ("WSTG-INFO-05", "WSTG-CONF-04"),
    ("WSTG-ERRH-02", "WSTG-INFO-08"),
    ("WSTG-INPV-11", "WSTG-ATHZ-03"),
    ("WSTG-INPV-12", "WSTG-ATHZ-03"),
    ("WSTG-BUSL-09", "WSTG-ATHZ-03"),
    ("WSTG-ATHN-02", "WSTG-ATHZ-03"),
    ("WSTG-IDNT-01", "WSTG-ATHZ-03"),
    ("WSTG-INPV-02", "WSTG-ATHZ-03"),
    ("WSTG-CLNT-07", "WSTG-SESS-09"),
    ("WSTG-CRYP-04", "WSTG-ATHN-04"),
    ("WSTG-ATHN-03", "WSTG-ATHN-04"),
    ("WSTG-IDNT-04", "WSTG-ATHN-04"),
    ("WSTG-INPV-19", "WSTG-ATHZ-01"),
    ("WSTG-CONF-10", "WSTG-SESS-03"),
]


def _wstg_edges() -> list[tuple[str, str]]:
    """The (source, target) pairs of the shipped file. `to` entries are per-edge
    {id, rationale} objects, so the id is what identifies the edge."""
    seed_def = load_seed(METHODOLOGIES_DIR / "owasp_wstg_v4.2.json")
    return [(c.from_id, t.id) for c in seed_def.chains for t in c.to]


def test_wstg_chain_graph_is_the_authored_45_edge_set():
    edges = _wstg_edges()
    # No accidental repeats, and exactly the intended size.
    assert len(edges) == len(set(edges)) == 45


def test_wstg_new_edges_present_and_resolve():
    seed_def = load_seed(METHODOLOGIES_DIR / "owasp_wstg_v4.2.json")
    ids = seed_def.all_test_case_ids()
    edges = set(_wstg_edges())
    for src, dst in WSTG_NEW_EDGES:
        assert (src, dst) in edges, f"missing authored edge {src} -> {dst}"
        # Both endpoints reference real cases (no dangling edge).
        assert src in ids and dst in ids


def test_wstg_cut_edges_are_absent():
    edges = set(_wstg_edges())
    for cut in WSTG_CUT_EDGES:
        assert cut not in edges, f"cut edge should not be authored: {cut}"


def test_wstg_every_chain_endpoint_resolves():
    seed_def = load_seed(METHODOLOGIES_DIR / "owasp_wstg_v4.2.json")
    ids = seed_def.all_test_case_ids()
    for src, dst in _wstg_edges():
        assert src in ids, f"dangling source {src}"
        assert dst in ids, f"dangling target {dst}"


WSTG_CATEGORY_ORDER = [
    "Information Gathering",
    "Configuration and Deployment Management Testing",
    "Identity Management Testing",
    "Authentication Testing",
    "Authorization Testing",
    "Session Management Testing",
    "Input Validation Testing",
    "Error Handling",
    "Cryptography",
    "Business Logic Testing",
    "Client-side Testing",
    "API Testing",
]


async def test_wstg_seeds_all_45_chain_edges_live(db_session, make_user):
    """Seeding the real WSTG file materializes every authored edge, and a newly
    authored edge resolves through the API like the pre-existing ones."""
    a = await make_user()
    seed_def = load_seed(METHODOLOGIES_DIR / "owasp_wstg_v4.2.json")
    result = await seed_methodology(db_session, seed_def)
    await db_session.commit()
    assert result.chains == 45

    mid = await methodology_id_by_name(a.client, seed_def.name)
    full = (await a.client.get(f"{API}/methodologies/{mid}")).json()
    by_ext = {tc["external_id"]: tc for tc in full["test_cases"]}
    # A newly authored edge (SSI injection -> command injection) is live.
    ssi = by_ext["WSTG-INPV-08"]
    assert "WSTG-INPV-12" in {c["external_id"] for c in ssi["chained_test_cases"]}


async def test_wstg_renders_in_methodological_order(db_session, make_user):
    """Categories follow the WSTG sequence (not alphabetical), exposed by the API."""
    a = await make_user()
    seed_def = load_seed(METHODOLOGIES_DIR / "owasp_wstg_v4.2.json")
    await seed_methodology(db_session, seed_def)
    await db_session.commit()
    mid = await methodology_id_by_name(a.client, seed_def.name)

    tcs = (
        await a.client.get(
            f"{API}/test-cases", params={"methodology_id": mid, "limit": 500}
        )
    ).json()

    # Ordering fields are exposed and the API returns methodological order.
    assert tcs[0]["category"] == "Information Gathering"
    assert tcs[0]["external_id"] == "WSTG-INFO-01"
    assert tcs[0]["category_order"] == 1
    assert tcs[0]["order_index"] == 1

    # Distinct categories, in order of first appearance.
    categories: list[str] = []
    for tc in tcs:
        if not categories or categories[-1] != tc["category"]:
            categories.append(tc["category"])
    assert categories == WSTG_CATEGORY_ORDER

    # Explicitly NOT alphabetical (which would lead with "API Testing").
    assert categories != sorted(categories)
    assert categories[0] != sorted(categories)[0]

    # Within a category, ascending order_index following the WSTG numbering.
    info = [tc for tc in tcs if tc["category"] == "Information Gathering"]
    assert [tc["order_index"] for tc in info] == sorted(t["order_index"] for t in info)
    assert [tc["external_id"] for tc in info[:3]] == [
        "WSTG-INFO-01",
        "WSTG-INFO-02",
        "WSTG-INFO-03",
    ]


async def test_seed_validation_rejects_duplicate_category_order():
    payload = methodology_seed_payload(_name())
    payload["categories"].append(
        {
            "key": "B",
            "name": "Category B",
            "order": 1,  # duplicate of category A's order
            "test_cases": [{"id": "B-01", "order": 1, "name": "B one"}],
        }
    )
    with pytest.raises(ValidationError):
        MethodologySeed.model_validate(payload)


def test_seed_validation_rejects_duplicate_test_case_order():
    payload = methodology_seed_payload(_name())
    payload["categories"][0]["test_cases"][1]["order"] = 1  # collides with T-01
    with pytest.raises(ValidationError):
        MethodologySeed.model_validate(payload)
