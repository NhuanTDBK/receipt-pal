"""Private, account-scoped receipt images stored in PostgreSQL."""

from __future__ import annotations

from uuid import UUID, uuid4

MAX_IMAGE_BYTES = 10 * 1024 * 1024


def validate_image(data: bytes, content_type: str) -> None:
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ValueError("image must be between 1 byte and 10 MiB")
    signatures = {"image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n"}
    signature = signatures.get(content_type)
    if signature is None or not data.startswith(signature):
        raise ValueError("image must be JPEG or PNG with a matching content type")


async def save_image(conn, user_id: UUID, data: bytes, content_type: str) -> UUID:
    validate_image(data, content_type)
    image_id = uuid4()
    await conn.execute(
        "INSERT INTO mobile_images (id,user_id,content_type,data) VALUES ($1,$2,$3,$4)",
        image_id, user_id, content_type, data,
    )
    return image_id


async def get_image(conn, user_id: UUID, image_id: UUID):
    return await conn.fetchrow(
        "SELECT content_type,data FROM mobile_images WHERE id = $1 AND user_id = $2",
        image_id, user_id,
    )
