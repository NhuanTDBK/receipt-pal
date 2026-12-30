from uuid import uuid4

import pytest

from app.mobile.receipts import get_receipt, list_receipts


class FakeConnection:
    def __init__(self, row=None):
        self.row = row
        self.calls = []

    async def fetchrow(self, query, *args):
        self.calls.append((query, args))
        return self.row

    async def fetch(self, query, *args):
        self.calls.append((query, args))
        return []


@pytest.mark.asyncio
async def test_detail_requires_account_match_before_querying_items():
    conn, owner, receipt = FakeConnection(), uuid4(), uuid4()
    assert await get_receipt(conn, owner, receipt) is None
    assert len(conn.calls) == 1
    assert conn.calls[0][1] == (receipt, owner)
    assert "user_id = $2" in conn.calls[0][0]


@pytest.mark.asyncio
async def test_list_limits_pagination_and_scopes_user():
    conn, owner = FakeConnection(), uuid4()
    assert await list_receipts(conn, owner, 25, 10) == []
    assert conn.calls[0][1] == (owner, 25, 10)
    assert "user_id = $1" in conn.calls[0][0]
    with pytest.raises(ValueError):
        await list_receipts(conn, owner, 101)
