import pytest

from app.mobile.images import MAX_IMAGE_BYTES, validate_image


@pytest.mark.parametrize(
    ("content_type", "data"),
    [("image/jpeg", b"\xff\xd8\xffabc"), ("image/png", b"\x89PNG\r\n\x1a\nabc")],
)
def test_accepts_known_image_signatures(content_type, data):
    validate_image(data, content_type)


@pytest.mark.parametrize(
    ("content_type", "data"),
    [("image/png", b"\xff\xd8\xffabc"), ("image/heic", b"abc"), ("image/jpeg", b"")],
)
def test_rejects_invalid_or_mismatched_images(content_type, data):
    with pytest.raises(ValueError):
        validate_image(data, content_type)


def test_rejects_large_images():
    with pytest.raises(ValueError):
        validate_image(b"\xff\xd8\xff" + b"x" * MAX_IMAGE_BYTES, "image/jpeg")
