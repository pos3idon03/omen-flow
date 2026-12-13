"""Download and process file attachments from Telegram messages.

Each fetch function returns a list of processed AttachmentPayload dicts
ready to be injected into the workflow execution pipeline.  Individual
attachment failures are logged and skipped so the webhook never aborts.
"""

import mimetypes
from typing import Any

import httpx

from app.features.channels.file_processor import ALLOWED_MIMES, process_file
from app.utils.config import get_telegram_api_url
from app.utils.logger import get_logger

logger = get_logger(__name__)

_HTTP_TIMEOUT = httpx.Timeout(30.0)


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


def has_telegram_file(tg_message: dict[str, Any]) -> bool:
    return bool(_extract_telegram_file_info(tg_message))


async def fetch_telegram_attachments(
    bot_token: str,
    tg_message: dict[str, Any],
    *,
    folder: str,
) -> list[dict[str, Any]]:
    """Download attachments from a Telegram message and process them.

    ``folder`` says whose they are (see ``shared_files.whose``).

    Uses the Bot API ``getFile`` + file download endpoints.
    Returns a list of ``AttachmentPayload.model_dump()`` dicts.
    """
    results: list[dict[str, Any]] = []
    file_infos = _extract_telegram_file_info(tg_message)
    if not file_infos:
        return results

    base_api = f"{get_telegram_api_url()}/bot{bot_token}"
    base_file = f"{get_telegram_api_url()}/file/bot{bot_token}"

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

                payload = await process_file(file_bytes, filename, mime_type, folder=folder)
                results.append(payload.model_dump())
                logger.info("Processed Telegram attachment: %s (%s)", filename, mime_type)
            except Exception as exc:
                # httpx errors embed the request URL, which holds the bot token.
                logger.warning(
                    "Failed to process Telegram attachment %s: %s",
                    filename, type(exc).__name__,
                )

    return results
