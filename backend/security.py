"""Security primitives: password hashing (argon2id), emailed-token hashing, and
JWT handling.

This module is deliberately free of web/DB concerns so it is trivial to unit
test and reuse. Argon2's default ``PasswordHasher`` uses the argon2id variant.
"""

from __future__ import annotations

import asyncio
import hashlib
import secrets
import uuid
import weakref
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError, VerifyMismatchError

from config import settings

_password_hasher = PasswordHasher()

# A real argon2id hash used to spend comparable CPU when an account is not found,
# so login response time does not reveal whether an account exists.
_DUMMY_HASH = _password_hasher.hash("capo-timing-equalizer")


# --- Passwords -------------------------------------------------------------
def hash_password(plaintext: str) -> str:
    """Return an argon2id hash of ``plaintext``."""
    return _password_hasher.hash(plaintext)


def dummy_verify(plaintext: str) -> None:
    """Verify against a throwaway hash to equalize timing on the no-user path."""
    try:
        _password_hasher.verify(_DUMMY_HASH, plaintext)
    except Argon2Error:
        pass


def verify_password(stored_hash: str, plaintext: str) -> bool:
    """Constant-time-ish verification; returns False on any mismatch/garbage."""
    try:
        return _password_hasher.verify(stored_hash, plaintext)
    except (VerifyMismatchError, Argon2Error, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    """True if the hash should be upgraded (parameters changed)."""
    try:
        return _password_hasher.check_needs_rehash(stored_hash)
    except (Argon2Error, InvalidHashError):
        return False


# Argon2 is CPU and memory heavy by design (tens of milliseconds, 64 MiB each).
# Run on the event loop it stalls every request and WebSocket in the process, so
# request paths use these wrappers, which hash in a worker thread. The semaphore
# bounds how many hashes run at once, and so the memory they take.
# One semaphore per event loop, since an asyncio primitive belongs to the loop
# it first waits on.
_HASH_CONCURRENCY = 4
_hash_slots: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = (
    weakref.WeakKeyDictionary()
)


def _slots() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    slots = _hash_slots.get(loop)
    if slots is None:
        slots = _hash_slots[loop] = asyncio.Semaphore(_HASH_CONCURRENCY)
    return slots


async def hash_password_async(plaintext: str) -> str:
    async with _slots():
        return await asyncio.to_thread(hash_password, plaintext)


async def verify_password_async(stored_hash: str, plaintext: str) -> bool:
    async with _slots():
        return await asyncio.to_thread(verify_password, stored_hash, plaintext)


async def dummy_verify_async(plaintext: str) -> None:
    async with _slots():
        await asyncio.to_thread(dummy_verify, plaintext)


# --- Emailed one-time tokens -----------------------------------------------
# Shared by every flow that mails a bearer secret (email verification, password
# reset). One implementation, so a second flow cannot quietly ship weaker token
# generation or a different hash than the one that was reviewed.
#
# SHA-256 rather than argon2 is correct HERE and only here: these tokens are 256
# bits of CSPRNG output, so there is no guessable input to slow an attacker down
# to. The hash exists so a database read cannot yield a usable token, and it must
# stay fast because it is also the indexed lookup key. Passwords are the opposite
# case and keep argon2id.
def new_token() -> str:
    """A fresh emailed token: 32 random bytes, URL-safe (~256 bits of entropy)."""
    return secrets.token_urlsafe(32)


def hash_token(raw_token: str) -> str:
    """SHA-256 hex of the raw token — what we persist and compare against."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


# --- JWT -------------------------------------------------------------------
class TokenError(Exception):
    """Raised when a token is missing, malformed, expired or otherwise invalid."""


@dataclass(frozen=True)
class TokenClaims:
    """The trusted claims carried by an access token: the subject user id and the
    revocation counter (``ver``). NOTHING else is trusted from the token — role and
    identity are always re-resolved from the DB per request. ``ver`` is a plain
    integer compared against the user's current ``token_version``."""

    sub: uuid.UUID
    ver: int


def create_access_token(subject: uuid.UUID | str, token_version: int) -> str:
    """Mint a signed access token for ``subject`` (a user id).

    ``token_version`` is the user's revocation counter at mint time, embedded as
    the ``ver`` claim. It is the ONLY additional claim — no role or other identity
    data is ever placed in the token.
    """
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(subject),
        "iat": now,
        "exp": now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
        "type": "access",
        "ver": int(token_version),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> TokenClaims:
    """Validate ``token`` and return its trusted claims (subject id + ``ver``).

    Raises :class:`TokenError` for any invalid/expired/tampered token, including a
    token that predates the revocation mechanism and so lacks the ``ver`` claim
    (``require`` enforces its presence) — such a token forces a clean re-login.
    """
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["exp", "iat", "sub", "ver"]},
        )
    except jwt.PyJWTError as exc:
        raise TokenError(str(exc)) from exc

    if payload.get("type") != "access":
        raise TokenError("Unexpected token type")
    try:
        sub = uuid.UUID(payload["sub"])
    except (KeyError, ValueError) as exc:
        raise TokenError("Invalid subject") from exc

    ver = payload["ver"]
    # A JSON bool is an int subclass; reject it so `true`/`false` can't masquerade
    # as version 1/0. Require a genuine integer counter.
    if not isinstance(ver, int) or isinstance(ver, bool):
        raise TokenError("Invalid version claim")
    return TokenClaims(sub=sub, ver=ver)
