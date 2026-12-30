"""Queries scoped to the authenticated mobile account."""

from __future__ import annotations

from uuid import UUID
from uuid import uuid4
from datetime import datetime

import hashlib
import json

from pydantic import BaseModel, ConfigDict, Field


class ReceiptItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=500)
    amount: int = Field(ge=0, le=2147483647)
    quantity: int = Field(default=1, ge=1, le=100000)
    unit_price: int | None = Field(default=None, ge=0, le=2147483647)


class ReceiptInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    merchant_name: str = Field(min_length=1, max_length=255)
    merchant_address: str | None = Field(default=None, max_length=500)
    category: str = Field(default="other", min_length=1, max_length=50)
    receipt_datetime: datetime | None = None
    subtotal: int | None = Field(default=None, ge=0, le=2147483647)
    discount: int | None = Field(default=None, ge=0, le=2147483647)
    tax_amount: int | None = Field(default=None, ge=0, le=2147483647)
    total: int = Field(ge=0, le=2147483647)
    currency: str = Field(default="VND", min_length=3, max_length=10)
    items: list[ReceiptItemInput] = Field(default_factory=list, max_length=200)
    image_id: UUID | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)


class IdempotencyConflict(ValueError):
    pass


async def create_receipt(conn, user_id: UUID, request_id: UUID, receipt: ReceiptInput):
    if (receipt.latitude is None) != (receipt.longitude is None):
        raise ValueError("latitude and longitude must be provided together")
    if receipt.receipt_datetime is not None and receipt.receipt_datetime.utcoffset() is None:
        raise ValueError("receipt datetime must include a timezone")
    payload = json.dumps(receipt.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(payload.encode()).digest()
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", str(user_id) + str(request_id))
        existing = await conn.fetchrow(
            "SELECT receipt_id,payload_hash FROM mobile_receipt_requests WHERE user_id=$1 AND request_id=$2",
            user_id, request_id,
        )
        if existing:
            if existing["payload_hash"] != digest:
                raise IdempotencyConflict("request ID already used for different receipt")
            return existing["receipt_id"], False
        if receipt.image_id is not None:
            owned = await conn.fetchval(
                "SELECT EXISTS(SELECT 1 FROM mobile_images WHERE id=$1 AND user_id=$2)",
                receipt.image_id, user_id,
            )
            if not owned:
                raise ValueError("image unavailable")
        receipt_id = uuid4()
        await conn.execute(
            """INSERT INTO receipts (id,user_id,merchant_name,merchant_address,category,source,total,currency,
                                      receipt_datetime,subtotal,discount,tax_amount)
               VALUES ($1,$2,$3,$4,$5,'paper',$6,$7,$8,$9,$10,$11)""",
            receipt_id, user_id, receipt.merchant_name, receipt.merchant_address,
            receipt.category, receipt.total, receipt.currency, receipt.receipt_datetime,
            receipt.subtotal, receipt.discount, receipt.tax_amount,
        )
        for item in receipt.items:
            await conn.execute(
                """INSERT INTO receipt_items (id,receipt_id,name,quantity,unit_price,amount,confidence)
                   VALUES ($1,$2,$3,$4,$5,$6,'unknown')""",
                uuid4(), receipt_id, item.name, item.quantity, item.unit_price, item.amount,
            )
        await conn.execute(
            "INSERT INTO mobile_receipt_metadata VALUES ($1,$2,$3,$4)",
            receipt_id, receipt.image_id, receipt.latitude, receipt.longitude,
        )
        await conn.execute(
            "INSERT INTO mobile_receipt_requests VALUES ($1,$2,$3,$4)",
            user_id, request_id, digest, receipt_id,
        )
        return receipt_id, True


async def list_receipts(conn, user_id: UUID, limit: int = 50, offset: int = 0):
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("invalid pagination")
    rows = await conn.fetch(
        """SELECT id, merchant_name, merchant_address, receipt_datetime,
                  category, total, currency, created_at
           FROM receipts WHERE user_id = $1
           ORDER BY receipt_datetime DESC NULLS LAST, created_at DESC, id DESC
           LIMIT $2 OFFSET $3""",
        user_id, limit, offset,
    )
    return [dict(row) for row in rows]


async def get_receipt(conn, user_id: UUID, receipt_id: UUID):
    row = await conn.fetchrow(
        """SELECT id, merchant_name, merchant_address, receipt_datetime, category,
                  subtotal, discount, tax_amount, total, currency, notes, created_at
           FROM receipts WHERE id = $1 AND user_id = $2""",
        receipt_id, user_id,
    )
    if row is None:
        return None
    items = await conn.fetch(
        """SELECT id, name, quantity, unit_price, amount, confidence
           FROM receipt_items WHERE receipt_id = $1 ORDER BY id""",
        receipt_id,
    )
    metadata = await conn.fetchrow(
        "SELECT image_id, latitude, longitude FROM mobile_receipt_metadata WHERE receipt_id = $1",
        receipt_id,
    )
    return {**dict(row), "items": [dict(item) for item in items],
            "capture": dict(metadata) if metadata else None}
