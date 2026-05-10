"""Download and process file attachments from external service messages.

Each fetch function returns a list of processed AttachmentPayload dicts
ready to be injected into the workflow execution pipeline.  Individual
attachment failures are logged and skipped so the webhook never aborts.
"""

import base64
import mimetypes
from typing import Any

import httpx

from app.features.channels.file_processor import ALLOWED_MIMES, process_file
from app.utils.logger import get_logger

logger = get_logger(__name__)

_HTTP_TIMEOUT = httpx.Timeout(30.0)


# ---------------------------------------------------------------------------
# Gmail
# ---------------------------------------------------------------------------


def _walk_gmail_parts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Recursively collect MIME parts that carry an attachment."""
    parts: list[dict[str, Any]] = []
    for part in payload.get("parts", []):
        body = part.get("body", {})
        if body.get("attachmentId") and part.get("filename"):
            parts.append(part)
        if part.get("parts"):
            parts.extend(_walk_gmail_parts(part))
    return parts


async def fetch_gmail_attachments(
    service: Any,
    gmail_message_id: str,
) -> list[dict[str, Any]]:
    """Download attachments from a Gmail message and process them.

    ``service`` is an authenticated ``googleapiclient`` Gmail service object.
    Returns a list of ``AttachmentPayload.model_dump()`` dicts.
    """
    results: list[dict[str, Any]] = []
    try:
        msg = service.users().messages().get(
            userId="me", id=gmail_message_id, format="full",
        ).execute()
    except Exception as exc:
        logger.warning("Gmail fetch full message failed: %s", exc)
        return results

    attachment_parts = _walk_gmail_parts(msg.get("payload", {}))
    if not attachment_parts:
        return results

    for part in attachment_parts:
        filename = part.get("filename", "attachment")
        mime_type = part.get("mimeType", "application/octet-stream")
        attachment_id = part["body"]["attachmentId"]

        if mime_type not in ALLOWED_MIMES:
            logger.debug("Skipping unsupported Gmail attachment: %s (%s)", filename, mime_type)
            continue

        try:
            att_resp = service.users().messages().attachments().get(
                userId="me", messageId=gmail_message_id, id=attachment_id,
            ).execute()
            file_bytes = base64.urlsafe_b64decode(att_resp["data"])

            payload = await process_file(file_bytes, filename, mime_type)
            results.append(payload.model_dump())
            logger.info("Processed Gmail attachment: %s (%s)", filename, mime_type)
        except Exception as exc:
            logger.warning("Failed to process Gmail attachment %s: %s", filename, exc)

    return results


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------

_TG_PHOTO_MIME = "image/jpeg"


def _extract_telegram_file_info(
    tg_message: dict[str, Any],
) -> list[dict[str, Any]]:
    """Extract file_id, filename, and mime_type from Telegram message fields."""
    files: list[dict[str, Any]] = []

    if doc := tg_message.get("document"):
        files.append({
            "file_id": doc["file_id"],
            "filename": doc.get("file_name", "document"),
            "mime_type": doc.get("mime_type", "application/octet-stream"),
        })

    if photos := tg_message.get("photo"):
        best = photos[-1]
        files.append({
            "file_id": best["file_id"],
            "filename": "photo.jpg",
            "mime_type": _TG_PHOTO_MIME,
        })

    if audio := tg_message.get("audio"):
        files.append({
            "file_id": audio["file_id"],
            "filename": audio.get("file_name", "audio.mp3"),
            "mime_type": audio.get("mime_type", "audio/mpeg"),
        })

    if voice := tg_message.get("voice"):
        files.append({
            "file_id": voice["file_id"],
            "filename": "voice.ogg",
            "mime_type": voice.get("mime_type", "audio/ogg"),
        })

    return files


async def fetch_telegram_attachments(
    bot_token: str,
    tg_message: dict[str, Any],
) -> list[dict[str, Any]]:
    """Download attachments from a Telegram message and process them.

    Uses the Bot API ``getFile`` + file download endpoints.
    Returns a list of ``AttachmentPayload.model_dump()`` dicts.
    """
    results: list[dict[str, Any]] = []
    file_infos = _extract_telegram_file_info(tg_message)
    if not file_infos:
        return results

    base_api = f"https://api.telegram.org/bot{bot_token}"
    base_file = f"https://api.telegram.org/file/bot{bot_token}"

    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        for info in file_infos:
            filename = info["filename"]
            mime_type = info["mime_type"]

            if mime_type not in ALLOWED_MIMES:
                guessed, _ = mimetypes.guess_type(filename)
                if guessed and guessed in ALLOWED_MIMES:
                    mime_type = guessed
                else:
                    logger.debug("Skipping unsupported Telegram attachment: %s (%s)", filename, mime_type)
                    continue

            try:
                get_resp = await client.get(f"{base_api}/getFile", params={"file_id": info["file_id"]})
                get_resp.raise_for_status()
                file_path = get_resp.json().get("result", {}).get("file_path", "")
                if not file_path:
                    logger.warning("Telegram getFile returned no file_path for %s", filename)
                    continue

                dl_resp = await client.get(f"{base_file}/{file_path}")
                dl_resp.raise_for_status()
                file_bytes = dl_resp.content

                payload = await process_file(file_bytes, filename, mime_type)
                results.append(payload.model_dump())
                logger.info("Processed Telegram attachment: %s (%s)", filename, mime_type)
            except Exception as exc:
                logger.warning("Failed to process Telegram attachment %s: %s", filename, exc)

    return results


# ---------------------------------------------------------------------------
# Outlook (Microsoft Graph)
# ---------------------------------------------------------------------------


async def fetch_outlook_attachments(
    access_token: str,
    resource: str,
) -> list[dict[str, Any]]:
    """Download attachments from an Outlook message via Microsoft Graph.

    ``resource`` is the Graph API resource path (e.g. ``me/messages/{id}``).
    Returns a list of ``AttachmentPayload.model_dump()`` dicts.
    """
    results: list[dict[str, Any]] = []
    url = f"https://graph.microsoft.com/v1.0/{resource}?$expand=attachments"

    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
            resp = await client.get(
                url,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            resp.raise_for_status()
            msg_data = resp.json()
    except Exception as exc:
        logger.warning("Outlook fetch message with attachments failed: %s", exc)
        return results

    for att in msg_data.get("attachments", []):
        odata_type = att.get("@odata.type", "")
        if odata_type != "#microsoft.graph.fileAttachment":
            continue

        filename = att.get("name", "attachment")
        mime_type = att.get("contentType", "application/octet-stream")
        content_b64 = att.get("contentBytes", "")

        if mime_type not in ALLOWED_MIMES:
            logger.debug("Skipping unsupported Outlook attachment: %s (%s)", filename, mime_type)
            continue

        if not content_b64:
            continue

        try:
            file_bytes = base64.b64decode(content_b64)
            payload = await process_file(file_bytes, filename, mime_type)
            results.append(payload.model_dump())
            logger.info("Processed Outlook attachment: %s (%s)", filename, mime_type)
        except Exception as exc:
            logger.warning("Failed to process Outlook attachment %s: %s", filename, exc)

    return results
