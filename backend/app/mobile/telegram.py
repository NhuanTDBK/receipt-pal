"""Deliver pairing codes to the configured owner's existing Telegram account."""

from __future__ import annotations

import aiohttp


class TelegramPairingSender:
    def __init__(self, session: aiohttp.ClientSession, bot_token: str, chat_id: int):
        if not bot_token or not chat_id:
            raise ValueError("Telegram bot token and owner chat ID are required")
        self._session = session
        self._url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        self._chat_id = chat_id

    async def __call__(self, code: str) -> None:
        async with self._session.post(
            self._url,
            json={
                "chat_id": self._chat_id,
                "text": f"Receipt Pal pairing code: {code}\nExpires in 5 minutes. Do not share this code.",
                "disable_notification": False,
            },
            timeout=aiohttp.ClientTimeout(total=10),
        ) as response:
            data = await response.json(content_type=None)
            if response.status != 200 or data.get("ok") is not True:
                raise RuntimeError("Telegram pairing delivery failed")
