"""Lists are read page by page (the server caps a page), so the order must be
total: rows that tie on the sort key (a bootstrap creates many at once) must
still come back in the same order on every page request, or paging repeats
some rows and skips others."""

from __future__ import annotations

from config import settings
from helpers import bootstrap, create_engagement, create_methodology, create_test_case

API = settings.API_PREFIX


async def _page_through(client, path: str, size: int, **params) -> list[str]:
    ids: list[str] = []
    skip = 0
    while True:
        r = await client.get(f"{API}{path}", params={**params, "skip": skip, "limit": size})
        assert r.status_code == 200, r.text
        page = r.json()
        ids += [row["id"] for row in page]
        if len(page) < size:
            return ids
        skip += size


async def test_coverage_pages_cover_every_item_once(make_user):
    lead = await make_user(role="lead")
    m = await create_methodology()
    for i in range(23):
        await create_test_case(methodology_id=m["id"], name=f"tc{i}", category="c")
    eng = await create_engagement(lead.client)
    await bootstrap(lead.client, eng["id"], m["id"])  # 23 rows, one timestamp
    ids = await _page_through(lead.client, "/coverage-items", 4, engagement_id=eng["id"])
    assert len(ids) == 23 and len(set(ids)) == 23


async def test_test_case_pages_cover_every_case_once(make_user):
    lead = await make_user(role="lead")
    m = await create_methodology()
    for i in range(17):  # same category, order and name: ties on every key but id
        await create_test_case(methodology_id=m["id"], name="same", category="c")
    ids = await _page_through(lead.client, "/test-cases", 3, methodology_id=m["id"])
    assert len(ids) == 17 and len(set(ids)) == 17


async def test_editing_a_card_while_the_board_pages_skips_nothing(make_user):
    """The board is read page by page while teammates work. The order must not
    depend on when a card last changed, or an edit made mid-read moves a card
    into a page already read and it is never seen."""
    lead = await make_user(role="lead")
    m = await create_methodology()
    for i in range(23):
        await create_test_case(methodology_id=m["id"], name=f"tc{i}", category="c")
    eng = await create_engagement(lead.client)
    await bootstrap(lead.client, eng["id"], m["id"])
    params = {"engagement_id": eng["id"], "limit": 10}

    first = (await lead.client.get(f"{API}/coverage-items", params={**params, "skip": 0})).json()
    everything = await _page_through(lead.client, "/coverage-items", 23, engagement_id=eng["id"])
    unread = next(i for i in everything[15:] if i not in {r["id"] for r in first})
    r = await lead.client.patch(f"{API}/coverage-items/{unread}", json={"status": "in_progress"})
    assert r.status_code == 200

    seen = {row["id"] for row in first}
    for skip in (10, 20):
        page = (await lead.client.get(f"{API}/coverage-items", params={**params, "skip": skip})).json()
        seen |= {row["id"] for row in page}
    assert seen == set(everything)
