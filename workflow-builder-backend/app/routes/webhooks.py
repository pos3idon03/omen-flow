"""Webhook endpoints for inbound Telegram updates and queue monitoring."""

from fastapi import APIRouter, HTTPException, Request

from app.dal import trigger_channel_dal
from app.dtos.execution_dto import QueueStatusResponse
from app.features.channels import event_dedup, telegram_header
from app.features.channels.webhook_handler import handle_telegram_webhook
from app.features.queue import queue_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()

# As for Slack: a crash between claiming and queueing must not lose the message for long.
CLAIM_TTL_SECONDS = 60
HANDLED_TTL_SECONDS = 3600


# ---------------------------------------------------------------------------
# Inbound webhook endpoints (called by external services)
# ---------------------------------------------------------------------------


@router.post("/telegram/{webhook_secret}")
async def telegram_webhook(webhook_secret: str, request: Request):
    """Telegram Bot API webhook endpoint. 401 for a call that does not have the secret of the registration."""
    channel = await trigger_channel_dal.get_by_event_key("telegram", webhook_secret)
    if not channel:
        logger.warning("No active Telegram channel for this webhook secret")
        return {"status": "ignored", "detail": "no matching channel"}
    if not telegram_header.is_valid(channel, request.headers.get(telegram_header.NAME, "")):
        logger.warning("Telegram update refused, its secret is missing or wrong: channel=%s", channel["id"])
        raise HTTPException(status_code=401, detail="Invalid secret token")
    update = await request.json()
    # Telegram sends an update again when the answer was lost or took too long.
    key = f"telegram:{channel['id']}:{update.get('update_id')}"
    if not await event_dedup.claim(key, CLAIM_TTL_SECONDS):
        if not await event_dedup.is_handled(key, CLAIM_TTL_SECONDS):
            raise HTTPException(status_code=503, detail="Temporarily unavailable")  # it comes again
        return {"status": "ignored", "detail": "this update came before"}
    try:
        answer = await handle_telegram_webhook(channel, update)
    except Exception as exc:  # Telegram sends it again
        logger.error("Telegram update not accepted: channel=%s error=%s", channel["id"], type(exc).__name__)
        await event_dedup.release(key)
        raise HTTPException(status_code=503, detail="Temporarily unavailable") from None
    await event_dedup.extend(key, HANDLED_TTL_SECONDS)
    return answer


# ---------------------------------------------------------------------------
# Queue monitoring
# ---------------------------------------------------------------------------


@router.get("/queue/status", response_model=QueueStatusResponse)
async def queue_status():
    """Return current job-queue depth, backpressure state, and config."""
    try:
        stats = await queue_manager.get_queue_stats()
        return QueueStatusResponse(**stats)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
