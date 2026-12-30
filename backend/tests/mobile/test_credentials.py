import pytest

from app.mobile.credentials import (
    matches_digest,
    new_device_token,
    new_pairing_code,
    pairing_digest,
    token_digest,
)


def test_device_token_is_random_and_digest_is_stable():
    token = new_device_token()
    assert token != new_device_token()
    assert len(token_digest(token)) == 32
    assert matches_digest(token_digest(token), token_digest(token))
    assert not matches_digest(token_digest(token), token_digest(new_device_token()))


@pytest.mark.parametrize("value", ["", "a" * 42, "!" * 43, "a" * 44])
def test_rejects_invalid_bearer_tokens(value):
    with pytest.raises(ValueError):
        token_digest(value)


def test_pairing_digest_is_bound_to_challenge_and_server_key():
    code = new_pairing_code()
    challenge = new_device_token()
    key = b"x" * 32
    digest = pairing_digest(code, challenge, key)
    assert matches_digest(digest, pairing_digest(code, challenge, key))
    assert not matches_digest(digest, pairing_digest(code, new_device_token(), key))
    assert not matches_digest(digest, pairing_digest(code, challenge, b"y" * 32))
    with pytest.raises(ValueError):
        pairing_digest("bad", challenge, key)
    with pytest.raises(ValueError):
        pairing_digest(code, challenge, b"short")
