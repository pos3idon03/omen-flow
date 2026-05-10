"""Slack interactive message webhook for workflow approval buttons."""

import hashlib
import hmac
import json
import os
import time

from fastapi import APIRouter, HTTPException, Request

from app.features.channels.slack_approval import decode_action_value, update_approval_message
from app.features.workflow import workflow_executor
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()

_VALID_ACTIONS = {"workflow_approve", "workflow_reject"}
_TIMESTAMP_TOLERANCE = 5 * 60


def _verify_slack_signature(
    signing_secret: str,
    timestamp: str,
    body: bytes,
    signature: str,
) -> bool:
    if abs(time.time() - int(timestamp)) > _TIMESTAMP_TOLERANCE:
        return False
    sig_basestring = f"v0:{timestamp}:{body.decode('utf-8')}"
    computed = "v0=" + hmac.new(
        signing_secret.encode(), sig_basestring.encode(), hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(computed, signature)


@router.post("/interactivity")
async def slack_interactivity(request: Request):
    """Handle Slack interactive message payloads (button clicks)."""
    raw_body = await request.body()

    signing_secret = os.environ.get("SLACK_SIGNING_SECRET", "")
    if signing_secret:
        ts = request.headers.get("X-Slack-Request-Timestamp", "")
        sig = request.headers.get("X-Slack-Signature", "")
        if not _verify_slack_signature(signing_secret, ts, raw_body, sig):
            raise HTTPException(status_code=403, detail="Invalid Slack signature")

    form = await request.form()
    payload_raw = form.get("payload")
    if not payload_raw:
        raise HTTPException(status_code=400, detail="Missing payload")

    try:
        payload = json.loads(payload_raw)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    if payload.get("type") != "block_actions":
        return {"ok": True}

    actions = payload.get("actions", [])
    if not actions:
        return {"ok": True}

    action = actions[0]
    action_id = action.get("action_id", "")
    if action_id not in _VALID_ACTIONS:
        return {"ok": True}

    try:
        thread_id, workflow_id, decision = decode_action_value(action.get("value", ""))
    except ValueError:
        raise HTTPException(status_code=400, detail="Malformed action value")

    user_name = payload.get("user", {}).get("name", "unknown")
    response_url = payload.get("response_url", "")

    logger.info(
        "Slack approval received: action=%s, user=%s, thread=%s, workflow=%s",
        decision, user_name, thread_id, workflow_id,
    )

    try:
        await workflow_executor.resume_workflow(workflow_id, thread_id, decision)
    except Exception as exc:
        logger.error("Failed to resume workflow from Slack approval: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to resume workflow")

    if response_url:
        await update_approval_message(response_url, decision, user_name)

    return {"ok": True}
