"""Registration domain allowlist — spoof-resistant email-domain enforcement.

The registered domain is extracted by *properly parsing* the address with
``email_validator`` (the same library backing pydantic's ``EmailStr``), which:
  * rejects multiple ``@``, whitespace, trailing dots, empty/garbage parts, and
    quoted-local-part / address-literal tricks (``EmailNotValidError``);
  * IDNA-normalizes the domain to lowercase ASCII, so unicode/homoglyph
    lookalikes become their punycode form and cannot exact-match an ASCII domain.

Enforcement is an EXACT (case-insensitive) match of that canonical domain against
the normalized allowlist — never substring or suffix matching, so
``bob@example.com.evil.example`` (domain ``example.com.evil.example``) and
``bob@mail.example.com`` (a subdomain) are both rejected unless listed verbatim.
"""

from __future__ import annotations

import unicodedata

from email_validator import EmailNotValidError, validate_email


def extract_registered_domain(email: str) -> str | None:
    """Return the canonical (IDNA-normalized, lowercase ASCII) domain of ``email``,
    or ``None`` if the address is malformed / cannot be safely parsed."""
    try:
        # check_deliverability=False: we gate on domain policy, not DNS/MX.
        result = validate_email(email, check_deliverability=False)
    except EmailNotValidError:
        return None
    return result.ascii_domain.lower()


def normalize_domain(domain: str) -> str:
    """Normalize an allowlist domain to the same canonical form used for matching:
    NFKC unicode-normalize, strip, lowercase, IDNA-encode. Returns '' if unusable."""
    candidate = unicodedata.normalize("NFKC", domain).strip().lower().rstrip(".")
    if not candidate:
        return ""
    # Parse it as the domain of a throwaway address to reuse the strict IDNA path,
    # so a homoglyph entry is stored as its punycode form (matching how addresses
    # are canonicalized) and an invalid entry is dropped.
    try:
        result = validate_email(f"probe@{candidate}", check_deliverability=False)
    except EmailNotValidError:
        return ""
    return result.ascii_domain.lower()


def normalize_domains(domains: list[str]) -> list[str]:
    """Normalize + de-duplicate a list of allowlist domains, dropping invalids,
    preserving order."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in domains:
        norm = normalize_domain(raw)
        if norm and norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


def normalize_domain_strict(domain: str) -> str:
    """Like :func:`normalize_domain` but RAISES ``ValueError`` on anything that is
    not a valid registrable domain (instead of returning ''). This is the single
    gate for adding an allowlist entry — a malformed/spoofable value can never be
    stored. Uses the exact same parsing as registration, so an entry that passes
    here matches registration emails by construction."""
    norm = normalize_domain(domain)
    if not norm:
        raise ValueError(
            f"'{domain.strip()}' is not a valid domain (use a bare domain like "
            "example.com)"
        )
    return norm


def normalize_domains_strict(domains: list[str]) -> list[str]:
    """Strictly normalize + de-duplicate a list; RAISES on any invalid element. An
    EMPTY result is allowed — an empty domain allowlist simply closes registration
    (the email allowlist can still gate it, or registration is intentionally
    closed). A malformed element (e.g. ``"@@@"``) still RAISES, so a request that
    means to CLOSE registration must pass an explicitly empty list, never garbage."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in domains:
        norm = normalize_domain_strict(raw)
        if norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


def is_domain_allowed(email: str, allowlist: list[str]) -> bool:
    """True iff ``email``'s canonical domain EXACTLY matches a normalized allowlist
    entry. Malformed addresses and any non-exact match are rejected."""
    domain = extract_registered_domain(email)
    if domain is None:
        return False
    return domain in set(normalize_domains(allowlist))


# --- Explicit-email allowlist ---------------------------------------------
# The full-address analog of the domain helpers above. The SAME spoof-resistant
# parse is used, so an entry that passes here matches registration addresses by
# construction: the domain is IDNA-normalized to lowercase ASCII (homoglyph /
# unicode lookalikes collapse to punycode) and the whole address is lowercased —
# consistent with how the registration path normalizes the identifier
# (``strip().lower()``) and how credentials are stored/matched (``lower()``).


def extract_registered_email(email: str) -> str | None:
    """Return the canonical (IDNA-domain, fully-lowercased) address of ``email``,
    or ``None`` if it is malformed / cannot be safely parsed."""
    try:
        result = validate_email(email, check_deliverability=False)
    except EmailNotValidError:
        return None
    return f"{result.local_part.lower()}@{result.ascii_domain.lower()}"


def normalize_email(email: str) -> str:
    """Canonicalize an allowlist address to the form used for matching, or '' if
    it is not a valid, safely-parseable address."""
    return extract_registered_email(email) or ""


def normalize_email_strict(email: str) -> str:
    """Like :func:`normalize_email` but RAISES ``ValueError`` on anything that is
    not a valid address. The single gate for adding an email-allowlist entry — a
    malformed / spoofable value can never be stored."""
    norm = normalize_email(email)
    if not norm:
        raise ValueError(
            f"'{email.strip()}' is not a valid email address"
        )
    return norm


def normalize_emails(emails: list[str]) -> list[str]:
    """Normalize + de-duplicate a list of allowlist addresses, dropping invalids,
    preserving order."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in emails:
        norm = normalize_email(raw)
        if norm and norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


def normalize_emails_strict(emails: list[str]) -> list[str]:
    """Strictly normalize + de-duplicate; RAISES on any invalid element. Unlike the
    domain equivalent, an EMPTY result is allowed — the email allowlist may be
    empty (domains can still gate registration, or registration is intentionally
    closed)."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in emails:
        norm = normalize_email_strict(raw)
        if norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


def is_email_allowed(email: str, allowlist: list[str]) -> bool:
    """True iff ``email``'s canonical address EXACTLY matches a normalized
    allowlist entry. Malformed addresses and any non-exact match are rejected."""
    normalized = extract_registered_email(email)
    if normalized is None:
        return False
    return normalized in set(normalize_emails(allowlist))
