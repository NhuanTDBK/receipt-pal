"""Provision mobile tables and a restricted database role.

Run explicitly with an administrative DATABASE_URL. The API never runs this on startup.
"""

import asyncio
import os

import asyncpg

from .main import database_url
from .store import SCHEMA

ROLE = "receipt_pal_mobile"
TABLES = (
    "mobile_pairings", "mobile_sessions", "mobile_images",
    "mobile_receipt_requests", "mobile_receipt_metadata",
)


async def provision():
    password = os.environ["MOBILE_DB_PASSWORD"]
    if len(password) < 32:
        raise ValueError("mobile database password is too short")
    conn = await asyncpg.connect(database_url())
    try:
        async with conn.transaction():
            if await conn.fetchval("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=$1)", ROLE):
                raise RuntimeError("mobile database role already exists; inspect before proceeding")
            for table in TABLES:
                if await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", table):
                    raise RuntimeError(f"mobile database table already exists: {table}")
            await conn.execute(SCHEMA)
            quoted = await conn.fetchval("SELECT quote_literal($1::text)", password)
            await conn.execute(f"CREATE ROLE {ROLE} LOGIN NOINHERIT PASSWORD {quoted}")
            await conn.execute(f"GRANT USAGE ON SCHEMA public TO {ROLE}")
            await conn.execute(f"GRANT SELECT (id, telegram_id) ON users TO {ROLE}")
            await conn.execute(f"GRANT SELECT, INSERT ON receipts, receipt_items TO {ROLE}")
            await conn.execute(
                f"GRANT SELECT, INSERT, UPDATE ON mobile_pairings, mobile_sessions TO {ROLE}"
            )
            await conn.execute(
                f"GRANT SELECT, INSERT ON mobile_images, mobile_receipt_requests, "
                f"mobile_receipt_metadata TO {ROLE}"
            )
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(provision())
