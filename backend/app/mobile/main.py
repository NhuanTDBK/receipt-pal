"""Entrypoint for the separately deployed mobile HTTP service."""

from __future__ import annotations

import base64
import os
from functools import partial

import aiohttp
import asyncpg
from aiohttp import web
from openai import AsyncOpenAI

from .extraction import extract_receipt
from .http import create_app
from .telegram import TelegramPairingSender


def database_url():
    return os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://", 1)


async def create_service():
    key = base64.b64decode(os.environ["MOBILE_PAIRING_KEY"], validate=True)
    if len(key) < 32:
        raise ValueError("MOBILE_PAIRING_KEY must decode to at least 32 bytes")
    telegram_id = int(os.environ["MOBILE_OWNER_TELEGRAM_ID"])
    pool = await asyncpg.create_pool(database_url(), min_size=1, max_size=5)
    try:
        async with pool.acquire() as conn:
            owner_id = await conn.fetchval("SELECT id FROM users WHERE telegram_id=$1", telegram_id)
            if owner_id is None:
                raise ValueError("configured Telegram account does not exist")
            for table in ("mobile_pairings", "mobile_sessions", "mobile_images",
                          "mobile_receipt_requests", "mobile_receipt_metadata"):
                if not await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", table):
                    raise RuntimeError(f"missing mobile database table: {table}")
        session = aiohttp.ClientSession()
        sender = TelegramPairingSender(session, os.environ["TELEGRAM_BOT_TOKEN"], telegram_id)
        provider_key = os.getenv("OPENAI_API_KEY") or os.environ["GEMINI_API_KEY"]
        provider = AsyncOpenAI(
            api_key=provider_key,
            base_url=os.getenv("OPENAI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
        )
        model = os.getenv("MODEL") or os.getenv("GEMINI_MODEL") or "gemini-2.0-flash-lite"
        extractor = partial(extract_receipt, provider, model)
        app = create_app(pool, owner_id, key, sender, extractor)

        async def cleanup(_app):
            await provider.close()
            await session.close()
            await pool.close()

        app.on_cleanup.append(cleanup)
        return app
    except BaseException:
        await pool.close()
        raise


def main():
    web.run_app(create_service(), host="127.0.0.1", port=18080, access_log=None)


if __name__ == "__main__":
    main()
