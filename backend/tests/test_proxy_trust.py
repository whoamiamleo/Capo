"""Security regression: the client IP the app derives (rate-limit key + audit
source_ip) must NOT be settable by a remote client via X-Forwarded-For.

The bug this locks down: both entrypoints ran uvicorn with
``--forwarded-allow-ips '*'``. That makes uvicorn's ProxyHeadersMiddleware trust
the LEFTMOST X-Forwarded-For entry from ANY peer, so a client-supplied header wins.
Consequences, both confirmed live:
  * rate-limit bypass — rotate the header, get a fresh per-IP budget (defeats the
    brute-force / registration-probing limits);
  * forged audit source_ip — the security log records an attacker-chosen address.

The fix has two independent layers, each verified here:
  1. Prod uvicorn trusts ONLY the private proxy network, not '*'. Behaviourally,
     given Caddy's authoritative header, the real client is extracted and a spoofed
     leftmost is ignored.
  2. Caddy (the only front door) OVERWRITES X-Forwarded-For with the true remote
     host, so nothing client-supplied reaches the backend in the first place.
  3. Dev is directly exposed with no proxy, so it runs WITHOUT --proxy-headers and
     the connection peer (unspoofable) is used as-is.

These tests parse the actual command/config, so a regression to '*' (or dropping
Caddy's override) fails the suite rather than passing silently.
"""

from __future__ import annotations

import pathlib
import re

import pytest

from uvicorn.middleware.proxy_headers import _TrustedHosts

# backend/ dir — the same location whether tests run from the repo (host) or from
# the copied source in the test image (/app). The entrypoints live here and ship in
# the image, so these guards run under `make check`.
BACKEND = pathlib.Path(__file__).resolve().parents[1]
PROD_ENTRY = BACKEND / "entrypoint.prod.sh"
DEV_ENTRY = BACKEND / "entrypoint.sh"
# deploy/Caddyfile is a repo artifact NOT copied into the backend image, so this
# guard runs on the host / anywhere the repo tree is present and skips (never
# silently passes) where only backend/ is available.
CADDYFILE = BACKEND.parent / "deploy" / "Caddyfile"

# The RFC1918 ranges the prod entrypoint trusts (the Docker internal network).
PROD_TRUST = "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"


# --- Behavioural: uvicorn's own trust logic with our chosen config -----------
def test_wildcard_trust_returns_the_spoofed_leftmost():
    """Documents the vulnerability: '*' takes the attacker-controlled leftmost."""
    hosts = _TrustedHosts("*")
    # Caddy appends the real peer to any client-sent header:
    assert hosts.get_trusted_client_host("9.9.9.1, 203.0.113.7") == "9.9.9.1"


def test_private_trust_ignores_spoofed_leftmost():
    """The prod config: trusting only the private proxy network, uvicorn walks the
    chain from the right and returns the first UNTRUSTED host — the real client that
    Caddy appended — never the attacker's leftmost spoof."""
    hosts = _TrustedHosts(PROD_TRUST)
    # peer is Caddy on the docker net; header = <spoof>, <realclient-appended-by-caddy>
    assert hosts.get_trusted_client_host("9.9.9.1, 203.0.113.7") == "203.0.113.7"


def test_private_trust_extracts_authoritative_single_entry():
    """With Caddy OVERWRITING the header to just the real client, the single entry
    is untrusted (public) and returned verbatim."""
    hosts = _TrustedHosts(PROD_TRUST)
    assert hosts.get_trusted_client_host("203.0.113.7") == "203.0.113.7"
    # A public peer is never in the trusted set.
    assert "203.0.113.7" not in hosts
    # The private proxy ranges are.
    assert "172.18.0.5" in hosts
    assert "10.1.2.3" in hosts


# --- Config: the actual commands/files, parsed (not grep-for-absence) --------
def _code(script: str) -> str:
    """The script with shell comments stripped, so an assertion about a flag reads
    the actual COMMAND and never a comment that merely names the flag (the
    text-matching-for-absence trap: this file's own comments mention --proxy-headers
    while the command must not use it)."""
    lines = []
    for raw in script.splitlines():
        stripped = raw.lstrip()
        if stripped.startswith("#"):
            continue
        # Drop trailing inline comments (no '#' appears inside our quoted args).
        lines.append(raw.split(" #", 1)[0])
    return "\n".join(lines)


def _uvicorn_forwarded_allow_ips(script: str) -> str | None:
    """Extract the --forwarded-allow-ips argument value from the COMMAND (comments
    stripped), or None if the flag is absent."""
    m = re.search(r"--forwarded-allow-ips\s+'([^']*)'", _code(script))
    return m.group(1) if m else None


def test_prod_entrypoint_does_not_trust_wildcard():
    script = PROD_ENTRY.read_text()
    value = _uvicorn_forwarded_allow_ips(script)
    assert value is not None, "prod entrypoint must set --forwarded-allow-ips"
    assert value != "*", "prod must NOT trust '*' (client can spoof X-Forwarded-For)"
    # And what it does trust must parse as private networks only.
    trusted = _TrustedHosts(value)
    assert not trusted.always_trust
    # A public client address must not be trusted to set its own IP.
    assert "203.0.113.7" not in trusted


def test_prod_entrypoint_still_enables_proxy_headers():
    # Behind Caddy we DO want the forwarded client honoured — just from a bounded
    # trust list, not '*'.
    assert "--proxy-headers" in _code(PROD_ENTRY.read_text())


def test_dev_entrypoint_has_no_proxy_headers():
    """Dev publishes :8000 directly with no proxy, so proxy-headers (which would let
    a direct client spoof its IP) must be OFF. Checks the COMMAND, not comments."""
    code = _code(DEV_ENTRY.read_text())
    assert "--proxy-headers" not in code
    assert "--forwarded-allow-ips" not in code


def test_caddy_overwrites_x_forwarded_for_authoritatively():
    """Caddy must set X-Forwarded-For to the true remote host on BOTH proxied blocks
    (/api and /ws), discarding any client-supplied value."""
    if not CADDYFILE.exists():
        pytest.skip(
            "deploy/Caddyfile not in this build context (backend-only image); this "
            "ops-layer guard runs where the repo tree is present. The in-container "
            "guarantee is carried by the entrypoint + behavioural tests above."
        )
    text = CADDYFILE.read_text()
    overrides = re.findall(r"header_up\s+X-Forwarded-For\s+\{remote_host\}", text)
    # One for the /api reverse_proxy, one for the /ws reverse_proxy.
    assert len(overrides) >= 2, (
        "both /api and /ws reverse_proxy blocks must overwrite X-Forwarded-For "
        f"with the real remote host; found {len(overrides)}"
    )
