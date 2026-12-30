from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.mobile.extraction import extract_receipt


class Completions:
    def __init__(self, content):
        self.content = content
        self.request = None

    async def create(self, **kwargs):
        self.request = kwargs
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))])


@pytest.mark.asyncio
async def test_extraction_returns_validated_draft_without_saving():
    fake = Completions('{"merchant_name":"Cafe","total":45000,"items":[]}')
    client = SimpleNamespace(chat=SimpleNamespace(completions=fake))
    draft, warnings, observed_date = await extract_receipt(client, "model", b"\xff\xd8\xfftest", "image/jpeg")
    assert draft.total == 45000
    assert warnings == ["Check the receipt category."]
    assert observed_date is None
    assert fake.request["messages"][1]["content"][1]["image_url"]["url"].startswith(
        "data:image/jpeg;base64,"
    )


@pytest.mark.asyncio
async def test_extraction_rejects_incomplete_provider_output():
    fake = Completions('{"merchant_name":"Cafe"}')
    client = SimpleNamespace(chat=SimpleNamespace(completions=fake))
    with pytest.raises(ValidationError):
        await extract_receipt(client, "model", b"\xff\xd8\xfftest", "image/jpeg")


@pytest.mark.asyncio
async def test_ambiguous_date_is_preserved_for_review():
    fake = Completions('{"merchant_name":"Cafe","total":45000,"category":"cafe","receipt_datetime":"2026-12-30"}')
    client = SimpleNamespace(chat=SimpleNamespace(completions=fake))
    draft, warnings, observed = await extract_receipt(client, "model", b"\xff\xd8\xfftest", "image/jpeg")
    assert draft.receipt_datetime is None
    assert observed == "2026-12-30"
    assert warnings
