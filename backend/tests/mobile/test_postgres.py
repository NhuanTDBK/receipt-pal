"""Integration checks. Set MOBILE_TEST_DATABASE_URL to a disposable PostgreSQL database."""

import asyncio
import os
from uuid import uuid4

import asyncpg
import pytest
from aiohttp.test_utils import TestClient, TestServer

from app.mobile import store
from app.mobile.http import create_app


@pytest.mark.asyncio
async def test_pairing_is_atomic_and_receipts_are_isolated():
    url = os.environ.get("MOBILE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("MOBILE_TEST_DATABASE_URL is not set")
    schema = "mobile_test_" + uuid4().hex
    admin = await asyncpg.connect(url)
    await admin.execute(f'CREATE SCHEMA "{schema}"')
    pool = None
    client = None
    try:
        pool = await asyncpg.create_pool(
            url, min_size=1, max_size=5, server_settings={"search_path": schema}
        )
        async with pool.acquire() as conn:
            await conn.execute(
                """CREATE TABLE users (id uuid PRIMARY KEY);
                CREATE TABLE receipts (
                    id uuid PRIMARY KEY, user_id uuid REFERENCES users(id),
                    merchant_name text, merchant_address text, receipt_datetime timestamptz,
                    category text, source text, subtotal integer, discount integer, tax_amount integer,
                    total integer, currency text, notes text, created_at timestamptz DEFAULT now()
                );
                CREATE TABLE receipt_items (
                    id uuid PRIMARY KEY, receipt_id uuid REFERENCES receipts(id),
                    name text, quantity integer, unit_price integer, amount integer, confidence text
                );"""
            )
            await conn.execute(store.SCHEMA)
            owner, other, receipt = uuid4(), uuid4(), uuid4()
            await conn.execute("INSERT INTO users VALUES ($1), ($2)", owner, other)
            await conn.execute(
                "INSERT INTO receipts (id,user_id,merchant_name,total,currency) VALUES ($1,$2,'Private',100,'VND')",
                receipt, other,
            )
        codes = []

        async def send_code(code):
            codes.append(code)

        async def extract(data, content_type):
            from app.mobile.receipts import ReceiptInput
            assert data.startswith(b"\xff\xd8\xff")
            assert content_type == "image/jpeg"
            return ReceiptInput(merchant_name="Extracted", total=123), [], None

        client = TestClient(TestServer(create_app(pool, owner, b"x" * 32, send_code, extract)))
        await client.start_server()
        assert (await client.get("/v1/receipts")).status == 401
        first = await client.post("/v1/pair/start")
        assert first.status == 200
        challenge = (await first.json())["challenge"]
        assert (await client.post("/v1/pair/start")).status == 429

        async def complete():
            response = await client.post(
                "/v1/pair/complete", json={"challenge": challenge, "code": codes[0]}
            )
            return response.status, await response.json() if response.status == 200 else None

        results = await asyncio.gather(complete(), complete())
        assert sorted(status for status, _ in results) == [200, 401]
        token = next(data["access_token"] for status, data in results if status == 200)
        headers = {"Authorization": "Bearer " + token}
        response = await client.get("/v1/receipts", headers=headers)
        assert response.status == 200 and (await response.json())["receipts"] == []
        assert (await client.get(f"/v1/receipts/{receipt}", headers=headers)).status == 404
        response = await client.post(
            "/v1/images", data=b"\xff\xd8\xffsample",
            headers={**headers, "Content-Type": "image/jpeg"},
        )
        assert response.status == 201
        image_id = (await response.json())["image_id"]
        response = await client.post(f"/v1/images/{image_id}/extract", headers=headers)
        assert response.status == 200 and (await response.json())["draft"]["total"] == 123
        response = await client.get(f"/v1/images/{image_id}", headers=headers)
        assert response.status == 200 and await response.read() == b"\xff\xd8\xffsample"
        request_id = str(uuid4())
        data = {
            "merchant_name": "Test merchant", "total": 100, "currency": "VND",
            "receipt_datetime": "2026-12-30T10:00:00+07:00",
            "image_id": image_id, "items": [{"name": "Item", "amount": 100}],
        }
        async def save():
            response = await client.post(
                "/v1/receipts", json=data, headers={**headers, "Idempotency-Key": request_id}
            )
            return response.status, await response.json()
        writes = await asyncio.gather(save(), save())
        assert sorted(status for status, _ in writes) == [200, 201]
        assert writes[0][1]["id"] == writes[1][1]["id"]
        data["total"] = 200
        assert (await client.post("/v1/receipts", json=data,
                                  headers={**headers, "Idempotency-Key": request_id})).status == 409
    finally:
        if client is not None:
            await client.close()
        if pool is not None:
            await pool.close()
        await admin.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await admin.close()
