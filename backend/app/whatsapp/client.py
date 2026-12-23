"""Thin wrapper around the Meta WhatsApp Cloud API."""
from typing import Any

import httpx

from app.core.config import settings


async def send_whatsapp_message(
    phone_number_id: str,
    access_token: str,
    to: str,
    message_type: str,
    content: Any,
) -> dict:
    """
    Send a message. `content` is the text for "text"; for every other type it is
    the object Meta expects under that type's key.
    """
    body = {"body": content, "preview_url": False} if message_type == "text" else content
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": message_type,
        message_type: body,
    }
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(
            f"{settings.WHATSAPP_API_URL}/{phone_number_id}/messages",
            json=payload,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        response.raise_for_status()
        return response.json()


def message_id(response: dict) -> str | None:
    return (response.get("messages") or [{}])[0].get("id")


async def upload_media(
    phone_number_id: str, access_token: str, data: bytes, filename: str, mime_type: str
) -> str:
    """Upload a file to Meta and return its media id."""
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            f"{settings.WHATSAPP_API_URL}/{phone_number_id}/media",
            headers={"Authorization": f"Bearer {access_token}"},
            data={"messaging_product": "whatsapp", "type": mime_type},
            files={"file": (filename, data, mime_type)},
        )
        response.raise_for_status()
        return response.json()["id"]


async def download_media(media_id: str, access_token: str) -> tuple[bytes, str]:
    """Return (bytes, mime type). Meta gives a short-lived URL first, then the file."""
    headers = {"Authorization": f"Bearer {access_token}"}
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        meta = await client.get(f"{settings.WHATSAPP_API_URL}/{media_id}", headers=headers)
        meta.raise_for_status()
        info = meta.json()
        file = await client.get(info["url"], headers=headers)
        file.raise_for_status()
        return file.content, info.get("mime_type", "application/octet-stream")
