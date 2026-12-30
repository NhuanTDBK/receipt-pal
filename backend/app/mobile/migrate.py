"""Apply additive mobile tables separately from the bot's Alembic chain."""

import asyncio

import asyncpg

from .main import database_url
from .store import SCHEMA


async def migrate():
    conn = await asyncpg.connect(database_url())
    try:
        async with conn.transaction():
            await conn.execute(SCHEMA)
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(migrate())
