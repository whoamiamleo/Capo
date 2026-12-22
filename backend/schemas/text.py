"""Shared rules for text a person types.

A display name (a user's name, a client name, the company) is shown to other
people, in the UI and in audit records. It is trimmed, and it may not carry
control characters, line breaks, or the invisible and bidirectional-override
characters that make one name look like another (``Mallory\\u202egnp.exe``
renders as ``Malloryexe.png``). Zero-width joiners stay allowed, since several
scripts need them to spell names correctly.

Free text (notes, scope) keeps newlines and tabs, but a NUL character can never
be stored, so it is refused up front rather than failing in the database.
"""

from __future__ import annotations

import unicodedata
from typing import Annotated

from pydantic import AfterValidator

# Invisible or direction-changing code points that are not control characters
# (category Cc) but still let one name impersonate another.
_DECEPTIVE = frozenset(
    [0x061C, 0x200B, 0x200E, 0x200F, 0x2060, 0xFEFF]
    + list(range(0x202A, 0x202F))
    + list(range(0x2066, 0x206A))
)


def clean_name(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be blank")
    for ch in value:
        if (
            ord(ch) in _DECEPTIVE
            or unicodedata.category(ch) in ("Cc", "Cs", "Zl", "Zp")
        ):
            raise ValueError("must not contain control or invisible formatting characters")
    return value


def no_nul(value: str) -> str:
    if "\x00" in value:
        raise ValueError("must not contain NUL characters")
    return value


DisplayName = Annotated[str, AfterValidator(clean_name)]
FreeText = Annotated[str, AfterValidator(no_nul)]
