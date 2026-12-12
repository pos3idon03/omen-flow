"""Webhook endpoints for inbound Telegram updates and queue monitoring."""

from fastapi import APIRouter, HTTPException, Request

from app.dtos.execution_dto import QueueStatusResponse
from app.features.channels.webhook_handler import handle_telegram_webhook
from app.features.queue import queue_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


# ---------------------------------------------------------------------------
# Inbound webhook endpoints (called by external services)
# ---------------------------------------------------------------------------


@router.post("/telegram/{webhook_secret}")
async def telegram_webhook(webhook_secret: str, request: Request):
    """Telegram Bot API webhook endpoint."""
    payload = await request.json()
    result = await handle_telegram_webhook(webhook_secret, payload)
    return result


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
