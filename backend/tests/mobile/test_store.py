from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.mobile.credentials import new_device_token, pairing_digest
from app.mobile.store import MAX_ATTEMPTS, complete_pairing


class FakeConnection:
    def __init__(self, row):
        self.row = row
        self.sessions = []

    @asynccontextmanager
    async def transaction(self):
        yield

    async def fetchrow(self, query, *args):
        return self.row

    async def execute(self, query, *args):
        if "attempts = attempts + 1" in query:
            self.row["attempts"] += 1
        elif "consumed_at = now()" in query:
            self.row["consumed_at"] = datetime.now(timezone.utc)
        elif "INSERT INTO mobile_sessions" in query:
            self.sessions.append(args)


def pairing(challenge, code, key):
    return {
        "code_hash": pairing_digest(code, challenge, key),
        "user_id": uuid4(),
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=5),
        "attempts": 0,
        "consumed_at": None,
    }


@pytest.mark.asyncio
async def test_pairing_consumed_only_once():
    challenge, key = new_device_token(), b"x" * 32
    conn = FakeConnection(pairing(challenge, "123456", key))
    assert await complete_pairing(conn, challenge, "123456", key)
    assert await complete_pairing(conn, challenge, "123456", key) is None
    assert len(conn.sessions) == 1
    assert len(conn.sessions[0][0]) == 32


@pytest.mark.asyncio
async def test_wrong_codes_are_limited():
    challenge, key = new_device_token(), b"x" * 32
    conn = FakeConnection(pairing(challenge, "123456", key))
    for _ in range(MAX_ATTEMPTS):
        assert await complete_pairing(conn, challenge, "000000", key) is None
    assert await complete_pairing(conn, challenge, "123456", key) is None
    assert not conn.sessions


@pytest.mark.asyncio
async def test_expired_pairing_is_rejected():
    challenge, key = new_device_token(), b"x" * 32
    row = pairing(challenge, "123456", key)
    row["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    conn = FakeConnection(row)
    assert await complete_pairing(conn, challenge, "123456", key) is None
    assert not conn.sessions
