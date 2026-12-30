"""PostgreSQL operations for mobile pairing and authenticated sessions."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from .credentials import matches_digest, new_device_token, pairing_digest, token_digest

PAIR_TTL = timedelta(minutes=5)
MAX_ATTEMPTS = 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS mobile_pairings (
    challenge_hash bytea PRIMARY KEY,
    code_hash bytea NOT NULL,
    user_id uuid NOT NULL REFERENCES users(id),
    expires_at timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0,
    consumed_at timestamptz
);
CREATE TABLE IF NOT EXISTS mobile_sessions (
    token_hash bytea PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz
);
CREATE TABLE IF NOT EXISTS mobile_images (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id),
    content_type text NOT NULL,
    data bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS mobile_receipt_requests (
    user_id uuid NOT NULL REFERENCES users(id),
    request_id uuid NOT NULL,
    payload_hash bytea NOT NULL,
    receipt_id uuid NOT NULL REFERENCES receipts(id),
    PRIMARY KEY (user_id, request_id)
);
CREATE TABLE IF NOT EXISTS mobile_receipt_metadata (
    receipt_id uuid PRIMARY KEY REFERENCES receipts(id) ON DELETE CASCADE,
    image_id uuid REFERENCES mobile_images(id),
    latitude double precision,
    longitude double precision
);
"""


async def create_pairing(conn, challenge: str, code: str, user_id: uuid.UUID, key: bytes):
    async with conn.transaction():
        # Serialize requests for this account across workers and restarts.
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", str(user_id))
        recent = await conn.fetchval(
            """SELECT EXISTS(SELECT 1 FROM mobile_pairings WHERE user_id = $1
               AND expires_at > now() + interval '4 minutes')""", user_id
        )
        if recent:
            return False
        await conn.execute(
            """INSERT INTO mobile_pairings (challenge_hash, code_hash, user_id, expires_at)
               VALUES ($1, $2, $3, $4)""",
            token_digest(challenge), pairing_digest(code, challenge, key), user_id,
            datetime.now(timezone.utc) + PAIR_TTL,
        )
    return True


async def complete_pairing(conn, challenge: str, code: str, key: bytes) -> str | None:
    """Consume a challenge atomically and issue one token after a correct code."""
    try:
        challenge_hash = token_digest(challenge)
        candidate = pairing_digest(code, challenge, key)
    except (TypeError, ValueError):
        return None
    token = None
    async with conn.transaction():
        row = await conn.fetchrow(
            """SELECT code_hash, user_id, expires_at, attempts, consumed_at
               FROM mobile_pairings WHERE challenge_hash = $1 FOR UPDATE""",
            challenge_hash,
        )
        if row is None or row["consumed_at"] is not None or row["attempts"] >= MAX_ATTEMPTS:
            return None
        if row["expires_at"] <= datetime.now(timezone.utc):
            return None
        if not matches_digest(row["code_hash"], candidate):
            await conn.execute(
                "UPDATE mobile_pairings SET attempts = attempts + 1 WHERE challenge_hash = $1",
                challenge_hash,
            )
            return None
        token = new_device_token()
        await conn.execute(
            "UPDATE mobile_pairings SET consumed_at = now() WHERE challenge_hash = $1",
            challenge_hash,
        )
        await conn.execute(
            """INSERT INTO mobile_sessions (token_hash, user_id, expires_at)
               VALUES ($1, $2, now() + interval '90 days')""",
            token_digest(token), row["user_id"],
        )
    return token


async def authenticated_user(conn, token: str) -> uuid.UUID | None:
    try:
        digest = token_digest(token)
    except (TypeError, ValueError):
        return None
    return await conn.fetchval(
        """SELECT user_id FROM mobile_sessions
           WHERE token_hash = $1 AND revoked_at IS NULL AND expires_at > now()""",
        digest,
    )
