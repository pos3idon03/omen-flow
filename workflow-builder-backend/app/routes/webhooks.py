"""Webhook endpoints for external event triggers and trigger management."""

from fastapi import APIRouter, HTTPException, Request, Response

from app.dtos.execution_dto import QueueStatusResponse
from app.dtos.trigger_dto import (
    ActivateTriggerRequest,
    BulkTriggerActionResponse,
    TriggerActionResponse,
    TriggerStatusResponse,
)
from app.features.channels import trigger_manager
from app.features.channels.webhook_handler import (
    handle_gmail_webhook,
    handle_google_calendar_webhook,
    handle_outlook_webhook,
    handle_telegram_webhook,
    handle_whatsapp_webhook,
    handle_whatsapp_verification,
)
from app.features.queue import queue_manager
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


# ---------------------------------------------------------------------------
# Inbound webhook endpoints (called by external services)
# ---------------------------------------------------------------------------


@router.post("/gmail")
async def gmail_webhook(request: Request):
    """Google Pub/Sub push endpoint for Gmail notifications."""
    payload = await request.json()
    result = await handle_gmail_webhook(payload)
    return result


@router.post("/outlook")
async def outlook_webhook(request: Request):
    """Microsoft Graph change notification endpoint.

    Graph sends a validation request on subscription creation with a
    ``validationToken`` query parameter.
    """
    validation_token = request.query_params.get("validationToken")
    if validation_token:
        return Response(content=validation_token, media_type="text/plain")

    payload = await request.json()
    result = await handle_outlook_webhook(payload)
    return result


@router.post("/telegram/{webhook_secret}")
async def telegram_webhook(webhook_secret: str, request: Request):
    """Telegram Bot API webhook endpoint."""
    payload = await request.json()
    result = await handle_telegram_webhook(webhook_secret, payload)
    return result


@router.get("/whatsapp")
async def whatsapp_verification(request: Request):
    """Meta webhook verification challenge for WhatsApp Business."""
    mode = request.query_params.get("hub.mode", "")
    token = request.query_params.get("hub.verify_token", "")
    challenge = request.query_params.get("hub.challenge", "")
    result = handle_whatsapp_verification(mode, token, challenge)
    if result is None:
        raise HTTPException(status_code=403, detail="Verification failed")
    return Response(content=result, media_type="text/plain")


@router.post("/whatsapp")
async def whatsapp_webhook(request: Request):
    """WhatsApp Business Cloud API webhook endpoint."""
    payload = await request.json()
    result = await handle_whatsapp_webhook(payload)
    return result


@router.post("/google-calendar")
async def google_calendar_webhook(request: Request):
    """Google Calendar push notification endpoint."""
    channel_id = request.headers.get("X-Goog-Channel-ID", "")
    resource_id = request.headers.get("X-Goog-Resource-ID", "")
    resource_state = request.headers.get("X-Goog-Resource-State", "")
    result = await handle_google_calendar_webhook(channel_id, resource_id, resource_state)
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


# ---------------------------------------------------------------------------
# Trigger management endpoints
# ---------------------------------------------------------------------------


@router.post("/{workflow_id}/activate", response_model=TriggerActionResponse)
async def activate_trigger(workflow_id: str, body: ActivateTriggerRequest | None = None):
    """Activate a single trigger for a workflow (by trigger_node_id or first found)."""
    try:
        trigger_node_id = body.trigger_node_id if body else None
        result = await trigger_manager.activate_trigger(workflow_id, trigger_node_id)
        return TriggerActionResponse(
            workflow_id=workflow_id,
            trigger_id=result["id"],
            action="activated",
            is_active=True,
            message=f"{result.get('trigger_service', '')} trigger activated",
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post("/{workflow_id}/activate-all", response_model=BulkTriggerActionResponse)
async def activate_all_triggers(workflow_id: str):
    """Activate every trigger node in the workflow."""
    try:
        results = await trigger_manager.activate_all_triggers(workflow_id)
        items = [
            TriggerActionResponse(
                workflow_id=workflow_id,
                trigger_id=r["id"],
                action="activated",
                is_active=True,
                message=f"{r.get('trigger_service', '')} trigger activated",
            )
            for r in results
        ]
        return BulkTriggerActionResponse(
            workflow_id=workflow_id,
            action="activated",
            results=items,
            message=f"{len(items)} trigger(s) activated",
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post("/{workflow_id}/deactivate", response_model=TriggerActionResponse)
async def deactivate_trigger(workflow_id: str, body: ActivateTriggerRequest | None = None):
    """Deactivate a single trigger for a workflow."""
    try:
        trigger_node_id = body.trigger_node_id if body else None
        result = await trigger_manager.deactivate_trigger(workflow_id, trigger_node_id)
        return TriggerActionResponse(
            workflow_id=workflow_id,
            trigger_id=result["id"],
            action="deactivated",
            is_active=False,
            message="Trigger deactivated",
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.post("/{workflow_id}/deactivate-all", response_model=BulkTriggerActionResponse)
async def deactivate_all_triggers(workflow_id: str):
    """Deactivate every active trigger for a workflow."""
    try:
        results = await trigger_manager.deactivate_all_triggers(workflow_id)
        items = [
            TriggerActionResponse(
                workflow_id=workflow_id,
                trigger_id=r["id"],
                action="deactivated",
                is_active=False,
                message="Trigger deactivated",
            )
            for r in results
        ]
        return BulkTriggerActionResponse(
            workflow_id=workflow_id,
            action="deactivated",
            results=items,
            message=f"{len(items)} trigger(s) deactivated",
        )
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("/{workflow_id}/status", response_model=TriggerStatusResponse)
async def trigger_status(workflow_id: str):
    """Check the current trigger status for all triggers in a workflow."""
    try:
        result = await trigger_manager.get_trigger_status(workflow_id)
        return TriggerStatusResponse(**result)
    except WorkflowBuilderError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
