"""Slack approval: send Block Kit approval messages and handle response updates."""

import json
from typing import Any, Optional

import httpx

from app.utils.logger import get_logger

logger = get_logger(__name__)

SLACK_POST_MESSAGE_URL = "https://slack.com/api/chat.postMessage"
_HTTP_TIMEOUT = 15.0
_VALUE_SEPARATOR = "|"


def _encode_action_value(
    thread_id: str, workflow_id: str, action: str,
) -> str:
    return _VALUE_SEPARATOR.join([thread_id, workflow_id, action])


def decode_action_value(value: str) -> tuple[str, str, str]:
    """Parse ``thread_id|workflow_id|action`` from a Slack button value."""
    parts = value.split(_VALUE_SEPARATOR, maxsplit=2)
    if len(parts) != 3:
        raise ValueError(f"Invalid action value format: {value}")
    return parts[0], parts[1], parts[2]


def _build_blocks(
    prompt: str,
    content: Optional[str],
    thread_id: str,
    workflow_id: str,
) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "Workflow Approval Required"},
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": prompt},
        },
    ]

    if content:
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Content for review:*\n```{content[:2900]}```",
            },
        })

    blocks.append({"type": "divider"})
    blocks.append({
        "type": "actions",
        "elements": [
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "Approve"},
                "style": "primary",
                "action_id": "workflow_approve",
                "value": _encode_action_value(thread_id, workflow_id, "approved"),
            },
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "Reject"},
                "style": "danger",
                "action_id": "workflow_reject",
                "value": _encode_action_value(thread_id, workflow_id, "rejected"),
            },
        ],
    })

    return blocks


async def _get_slack_token() -> str | None:
    """Retrieve a Slack OAuth token from the first available Nango connection."""
    from app.dal import nango_connection_dal
    from app.utils.nango_client import NangoProxyClient

    row = await nango_connection_dal.get_any_connection("nango_slack_toolkit")
    if not row:
        return None

    client = NangoProxyClient("slack-mcp", connection_id=row["connection_id"])
    return await client.get_access_token()


async def send_approval_message(
    slack_tool_id: str,
    slack_channel_id: str,
    prompt: str,
    content: Optional[str],
    thread_id: str,
    workflow_id: str,
) -> bool:
    """Post an approval message with interactive buttons to a Slack channel.

    Returns True on success.
    """
    if not slack_channel_id:
        logger.warning(
            "Slack approval skipped: missing slack_channel_id",
        )
        return False

    token = await _get_slack_token()
    if not token:
        logger.warning("No Nango Slack connection available for approval messages")
        return False

    blocks = _build_blocks(prompt, content, thread_id, workflow_id)
    fallback_text = prompt or "Workflow approval required"

    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.post(
            SLACK_POST_MESSAGE_URL,
            headers={"Authorization": f"Bearer {token}"},
            json={
                "channel": slack_channel_id,
                "text": fallback_text,
                "blocks": blocks,
            },
        )
        body = resp.json()
        if not body.get("ok"):
            logger.error("Slack chat.postMessage failed: %s", body.get("error"))
            return False

    logger.info(
        "Slack approval message sent: channel=%s, thread=%s",
        slack_channel_id, thread_id,
    )
    return True


async def update_approval_message(
    response_url: str,
    action: str,
    user_name: str,
) -> bool:
    """Replace the interactive message with a decision summary via response_url."""
    status_emoji = ":white_check_mark:" if action == "approved" else ":x:"
    status_text = "Approved" if action == "approved" else "Rejected"

    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"{status_emoji} *{status_text}* by {user_name}",
            },
        },
    ]

    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
        resp = await client.post(
            response_url,
            json={
                "replace_original": "true",
                "blocks": blocks,
                "text": f"{status_text} by {user_name}",
            },
        )
        if resp.status_code != 200:
            logger.error(
                "Failed to update Slack message via response_url: %s", resp.text,
            )
            return False

    return True
