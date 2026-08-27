"""Security regression: reference_url must be an absolute http(s):// URL on EVERY
write path, so a hostile scheme (``javascript:``, ``data:``, ...) can never be
stored and later rendered as an executable link href in the SPA.

The bug this locks down: the seed/import schema validated the scheme but the
direct test-case API (``POST``/``PATCH /test-cases``) did not, so a root user could
store ``reference_url = "javascript:alert(document.cookie)"`` that then rendered as
a live href to every user viewing that test case's coverage card. React does not
sanitize hrefs, so this was stored XSS. All three write schemas now share one
validator (``validate_optional_http_url``).
"""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from schemas.seed import TestCaseSeed
from schemas.test_case import TestCaseCreate, TestCaseUpdate

API = "/api/v1"

HOSTILE = [
    "javascript:alert(document.cookie)",
    "javascript:alert(1)",
    "JavaScript:alert(1)",  # case trick — allowlisting http(s) rejects it anyway
    "data:text/html,<script>alert(1)</script>",
    "vbscript:msgbox(1)",
    "  javascript:alert(1)",  # leading whitespace does not sneak past
    "//evil.example",  # scheme-relative
    "file:///etc/passwd",
]

SAFE = [
    "https://owasp.org/wstg",
    "http://example.com/ref",
    None,  # omitted reference is valid
]


@pytest.mark.parametrize("url", HOSTILE)
def test_create_schema_rejects_hostile_scheme(url):
    with pytest.raises(ValidationError):
        TestCaseCreate(methodology_id=uuid.uuid4(), category="c", name="n", reference_url=url)


@pytest.mark.parametrize("url", HOSTILE)
def test_update_schema_rejects_hostile_scheme(url):
    with pytest.raises(ValidationError):
        TestCaseUpdate(reference_url=url)


@pytest.mark.parametrize("url", HOSTILE)
def test_seed_schema_rejects_hostile_scheme(url):
    with pytest.raises(ValidationError):
        TestCaseSeed(id="X", order=1, name="n", reference_url=url)


@pytest.mark.parametrize("url", SAFE)
def test_safe_urls_accepted_on_every_path(url):
    assert TestCaseCreate(
        methodology_id=uuid.uuid4(), category="c", name="n", reference_url=url
    ).reference_url == url
    assert TestCaseUpdate(reference_url=url).reference_url == url
    assert TestCaseSeed(id="X", order=1, name="n", reference_url=url).reference_url == url


# --- API-level: the actual endpoints reject it (root is the only writer) ------
async def _methodology(root_client):
    from helpers import create_methodology

    m = await create_methodology(name=f"refurl-{uuid.uuid4().hex[:8]}")
    return m["id"]


async def test_api_create_test_case_rejects_javascript_url(make_user):
    root = await make_user(role="root")
    mid = await _methodology(root.client)
    r = await root.client.post(
        f"{API}/test-cases",
        json={
            "methodology_id": mid,
            "category": "c",
            "name": "evil",
            "reference_url": "javascript:alert(document.cookie)",
        },
    )
    assert r.status_code == 422, r.text
    assert "reference_url" in r.text


async def test_api_update_test_case_rejects_javascript_url(make_user):
    root = await make_user(role="root")
    mid = await _methodology(root.client)
    created = await root.client.post(
        f"{API}/test-cases",
        json={
            "methodology_id": mid,
            "category": "c",
            "name": "ok",
            "reference_url": "https://owasp.org/wstg",
        },
    )
    assert created.status_code == 201, created.text
    tc_id = created.json()["id"]

    r = await root.client.patch(
        f"{API}/test-cases/{tc_id}",
        json={"reference_url": "javascript:alert(1)"},
    )
    assert r.status_code == 422, r.text

    # The stored value is unchanged — the hostile scheme never landed.
    got = (await root.client.get(f"{API}/test-cases/{tc_id}")).json()
    assert got["reference_url"] == "https://owasp.org/wstg"


async def test_api_create_test_case_accepts_https_url(make_user):
    root = await make_user(role="root")
    mid = await _methodology(root.client)
    r = await root.client.post(
        f"{API}/test-cases",
        json={
            "methodology_id": mid,
            "category": "c",
            "name": "good",
            "reference_url": "https://owasp.org/www-project-web-security-testing-guide/",
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["reference_url"].startswith("https://")
