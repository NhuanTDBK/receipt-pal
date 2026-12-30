import pytest

from app.mobile.telegram import TelegramPairingSender


class Response:
    def __init__(self, status, data):
        self.status, self.data = status, data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def json(self, **kwargs):
        return self.data


class Session:
    def __init__(self, status=200, data=None):
        self.status, self.data, self.calls = status, data or {"ok": True}, []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return Response(self.status, self.data)


@pytest.mark.asyncio
async def test_pairing_code_is_delivered_only_to_configured_chat():
    session = Session()
    sender = TelegramPairingSender(session, "token", 123)
    await sender("123456")
    assert session.calls[0][1]["json"]["chat_id"] == 123
    assert "123456" in session.calls[0][1]["json"]["text"]


@pytest.mark.asyncio
async def test_rejected_telegram_delivery_raises():
    session = Session(status=403, data={"ok": False})
    with pytest.raises(RuntimeError, match="delivery failed"):
        await TelegramPairingSender(session, "token", 123)("123456")
