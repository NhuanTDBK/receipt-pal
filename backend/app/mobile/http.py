"""HTTP boundary for the mobile API. This service is not the Telegram bot."""

from __future__ import annotations

import json
from datetime import date, datetime
from uuid import UUID

from aiohttp import web
from pydantic import ValidationError

from . import images, receipts, store
from .credentials import new_device_token, new_pairing_code


def json_response(value, *, status=200):
    return web.Response(
        text=json.dumps(value, default=lambda v: str(v) if isinstance(v, (UUID, date, datetime)) else None),
        status=status, content_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


async def body(request):
    try:
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError
        return data
    except (ValueError, json.JSONDecodeError, UnicodeDecodeError):
        raise web.HTTPBadRequest(text="Invalid JSON")


@web.middleware
async def authenticate(request, handler):
    if request.path in {"/health", "/v1/pair/start", "/v1/pair/complete"}:
        return await handler(request)
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        raise web.HTTPUnauthorized()
    async with request.app["pool"].acquire() as conn:
        user = await store.authenticated_user(conn, header[7:])
    if user is None:
        raise web.HTTPUnauthorized()
    request["user_id"] = user
    return await handler(request)


async def health(request):
    try:
        async with request.app["pool"].acquire() as conn:
            await conn.fetchval("SELECT 1")
    except Exception:
        raise web.HTTPServiceUnavailable(text="Database unavailable")
    return json_response({"status": "ok"})


async def pairing_start(request):
    challenge, code = new_device_token(), new_pairing_code()
    async with request.app["pool"].acquire() as conn:
        created = await store.create_pairing(
            conn, challenge, code, request.app["owner_id"], request.app["pairing_key"]
        )
    if not created:
        raise web.HTTPTooManyRequests(text="Try again later")
    try:
        await request.app["send_code"](code)
    except Exception:
        # A failed delivery cannot leave a valid code in circulation.
        from .credentials import token_digest
        async with request.app["pool"].acquire() as conn:
            await conn.execute(
                "UPDATE mobile_pairings SET consumed_at = now() WHERE challenge_hash = $1",
                token_digest(challenge),
            )
        raise web.HTTPServiceUnavailable(text="Pairing unavailable")
    return json_response({"challenge": challenge, "expires_in_seconds": 300})


async def pairing_complete(request):
    data = await body(request)
    async with request.app["pool"].acquire() as conn:
        token = await store.complete_pairing(
            conn, data.get("challenge"), data.get("code"), request.app["pairing_key"]
        )
    if token is None:
        raise web.HTTPUnauthorized(text="Invalid or expired pairing")
    return json_response({"access_token": token, "token_type": "Bearer", "expires_in_days": 90})


async def receipt_list(request):
    try:
        limit = int(request.query.get("limit", 50))
        offset = int(request.query.get("offset", 0))
        async with request.app["pool"].acquire() as conn:
            rows = await receipts.list_receipts(conn, request["user_id"], limit, offset)
    except ValueError:
        raise web.HTTPBadRequest(text="Invalid pagination")
    return json_response({"receipts": rows})


async def receipt_detail(request):
    try:
        receipt_id = UUID(request.match_info["receipt_id"])
    except ValueError:
        raise web.HTTPNotFound()
    async with request.app["pool"].acquire() as conn:
        receipt = await receipts.get_receipt(conn, request["user_id"], receipt_id)
    if receipt is None:
        raise web.HTTPNotFound()
    return json_response(receipt)


async def image_upload(request):
    data = await request.read()
    try:
        images.validate_image(data, request.content_type)
    except ValueError:
        raise web.HTTPBadRequest(text="Invalid image")
    async with request.app["pool"].acquire() as conn:
        image_id = await images.save_image(conn, request["user_id"], data, request.content_type)
    return json_response({"image_id": image_id}, status=201)


async def image_detail(request):
    try:
        image_id = UUID(request.match_info["image_id"])
    except ValueError:
        raise web.HTTPNotFound()
    async with request.app["pool"].acquire() as conn:
        image = await images.get_image(conn, request["user_id"], image_id)
    if image is None:
        raise web.HTTPNotFound()
    return web.Response(body=image["data"], content_type=image["content_type"],
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


async def receipt_create(request):
    try:
        request_id = UUID(request.headers["Idempotency-Key"])
        value = receipts.ReceiptInput.model_validate_json(await request.read())
    except (KeyError, ValueError, ValidationError):
        raise web.HTTPBadRequest(text="Invalid receipt or Idempotency-Key")
    try:
        async with request.app["pool"].acquire() as conn:
            receipt_id, created = await receipts.create_receipt(
                conn, request["user_id"], request_id, value
            )
    except receipts.IdempotencyConflict:
        raise web.HTTPConflict(text="Idempotency-Key already used")
    except ValueError:
        raise web.HTTPBadRequest(text="Invalid receipt or image")
    return json_response({"id": receipt_id}, status=201 if created else 200)


async def receipt_extract(request):
    try:
        image_id = UUID(request.match_info["image_id"])
    except ValueError:
        raise web.HTTPNotFound()
    async with request.app["pool"].acquire() as conn:
        image = await images.get_image(conn, request["user_id"], image_id)
    if image is None:
        raise web.HTTPNotFound()
    if request.app["extract"] is None:
        raise web.HTTPServiceUnavailable(text="Extraction unavailable")
    try:
        draft, warnings, observed_date = await request.app["extract"](image["data"], image["content_type"])
    except Exception:
        raise web.HTTPBadGateway(text="Receipt extraction failed")
    value = draft.model_dump(mode="json")
    value["image_id"] = str(image_id)
    return json_response({"draft": value, "warnings": warnings, "observed_date": observed_date})


async def logout(request):
    from .credentials import token_digest

    token = request.headers["Authorization"][7:]
    async with request.app["pool"].acquire() as conn:
        await conn.execute(
            "UPDATE mobile_sessions SET revoked_at=now() WHERE token_hash=$1 AND user_id=$2",
            token_digest(token), request["user_id"],
        )
    return web.Response(status=204, headers={"Cache-Control": "no-store"})


def create_app(pool, owner_id, pairing_key, send_code, extract=None):
    app = web.Application(middlewares=[authenticate], client_max_size=images.MAX_IMAGE_BYTES)
    app.update(pool=pool, owner_id=owner_id, pairing_key=pairing_key, send_code=send_code, extract=extract)
    app.add_routes([
        web.get("/health", health),
        web.post("/v1/pair/start", pairing_start),
        web.post("/v1/pair/complete", pairing_complete),
        web.post("/v1/logout", logout),
        web.get("/v1/receipts", receipt_list),
        web.post("/v1/receipts", receipt_create),
        web.get("/v1/receipts/{receipt_id}", receipt_detail),
        web.post("/v1/images", image_upload),
        web.get("/v1/images/{image_id}", image_detail),
        web.post("/v1/images/{image_id}/extract", receipt_extract),
    ])
    return app
