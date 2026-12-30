"""Opaque device credentials and one-time pairing secrets.

Only digests belong in persistent storage. Session and pairing expiry,
attempt limits and atomic consumption are enforced by the persistence layer.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets

_TOKEN = re.compile(r"^[A-Za-z0-9_-]{43}$")
_CODE = re.compile(r"^[0-9]{6}$")


def new_device_token() -> str:
    """Return a 256-bit bearer token encoded for HTTP headers."""
    return secrets.token_urlsafe(32)


def token_digest(token: str) -> bytes:
    if not _TOKEN.fullmatch(token):
        raise ValueError("invalid device token")
    return hashlib.sha256(token.encode("ascii")).digest()


def new_pairing_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def pairing_digest(code: str, challenge: str, server_key: bytes) -> bytes:
    """Bind a short code to a random challenge using a server-side key."""
    if not _CODE.fullmatch(code) or not _TOKEN.fullmatch(challenge):
        raise ValueError("invalid pairing input")
    if len(server_key) < 32:
        raise ValueError("server key must contain at least 32 bytes")
    return hmac.digest(server_key, f"{challenge}:{code}".encode("ascii"), "sha256")


def matches_digest(expected: bytes, actual: bytes) -> bool:
    return hmac.compare_digest(expected, actual)
