"""Password strength policy — a common/breached-password denylist.

Deliberately NOT complexity rules (character-class requirements are discouraged by
NIST SP 800-63B). The 12-character minimum length is enforced where passwords are
set (the RegisterRequest schema and create-root); this module adds an OFFLINE,
bundled denylist of common/breached passwords, checked case-insensitively.

No network calls (no HIBP lookup): the list is a bundled file
(``backend/data/common_passwords.txt``, one lowercase password per line). It is a
curated subset of well-known breach lists and can be swapped for a larger list
(e.g. a full top-10k) without code changes — same format.
"""

from __future__ import annotations

from pathlib import Path

_DENYLIST_PATH = (
    Path(__file__).resolve().parent.parent / "data" / "common_passwords.txt"
)
_denylist: frozenset[str] | None = None


def _load() -> frozenset[str]:
    global _denylist
    if _denylist is None:
        try:
            lines = _DENYLIST_PATH.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:  # pragma: no cover - defensive
            lines = []
        _denylist = frozenset(
            line.strip().lower()
            for line in lines
            if line.strip() and not line.startswith("#")
        )
    return _denylist


def is_common_password(password: str) -> bool:
    """True if ``password`` is on the common/breached denylist (case-insensitive)."""
    return password.strip().lower() in _load()
