"""Inbound Slack events for bot-token channels.

The route only verifies the signature, filters, claims the event and queues
it, so it answers inside Slack's 3 seconds. Nothing Slack sent (text, tokens,
the signing secret, the event key) is logged.
"""

import json
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel

from app.dal import pending_interrupt_dal, pending_route_selection_dal, trigger_channel_dal
from app.features.channels import event_dedup, slack_client
from app.features.channels.channel_secrets import get_secret
from app.features.channels.slack_events import SlackMessage, interpret
from app.features.queue import queue_manager
from app.utils.errors import BackpressureError, RateLimitExceededError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()

MAX_BODY_BYTES = 1024 * 1024
BARE_ANSWER_HINT = (
    "Please reply in the thread under my question so I know which request you mean."
)


class SlackEventAck(BaseModel):
    ok: bool = True
    challenge: str | None = None


async def _read_capped(request: Request) -> bytes:
    """Read the body, refusing more than ``MAX_BODY_BYTES`` before buffering it all."""
    declared = request.headers.get("content-length")
    if declared:
        try:
            too_big = int(declared) > MAX_BODY_BYTES
        except ValueError:
            raise HTTPException(status_code=400, detail="Bad request") from None
        if too_big:
            raise HTTPException(status_code=413, detail="Request too large")
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="Request too large")
        chunks.append(chunk)
    return b"".join(chunks)


async def load_verified_slack_channel(request: Request, event_key: str) -> tuple[dict, bytes]:
    """The active Slack channel for ``event_key`` and the raw body, signature checked.

    404 for an unknown key (also a Telegram channel's key or an inactive
    channel), 413 for a body over 1 MB, 401 for a missing or bad signature or
    an unreadable signing secret.
    """
    channel = await trigger_channel_dal.get_by_event_key("slack", event_key)
    if (
        not channel
        or channel.get("channel_type") != "slack"
        or not channel.get("is_active")
        or channel.get("event_key") != event_key
    ):
        raise HTTPException(status_code=404, detail="Not found")

    body = await _read_capped(request)

    signing_secret = get_secret(channel, "signing_secret")
    valid = bool(signing_secret) and slack_client.verify_signature(
        signing_secret,
        request.headers.get("X-Slack-Request-Timestamp", ""),
        body,
        request.headers.get("X-Slack-Signature", ""),
    )
    if not valid:
        raise HTTPException(status_code=401, detail="Invalid signature")
    return channel, body


async def _has_pending_question(channel_id: str, sender_key: str) -> bool:
    """True when this exact sender key (on this channel row) awaits an answer."""
    if await pending_route_selection_dal.get_active_for_sender(channel_id, sender_key):
        return True
    return bool(await pending_interrupt_dal.get_pending_for_sender(channel_id, sender_key))


async def _send_hint(channel: dict, message: SlackMessage) -> None:
    token = get_secret(channel, "bot_token")
    if not token:
        return
    payload = message.event_payload
    try:
        await slack_client.post_message(
            token, payload["slack_channel"], BARE_ANSWER_HINT, thread_ts=payload["ts"],
        )
    except slack_client.SlackError as exc:
        logger.warning("Slack hint not sent: channel=%s code=%s", channel["id"], exc.code)


@router.post(
    "/slack/{event_key}/events", response_model=SlackEventAck, response_model_exclude_none=True,
)
async def slack_events(
    event_key: str, request: Request, background_tasks: BackgroundTasks,
) -> SlackEventAck:
    """Slack Events API endpoint for one bot-token channel."""
    channel, body = await load_verified_slack_channel(request, event_key)

    try:
        payload = json.loads(body)
    except ValueError:
        raise HTTPException(status_code=400, detail="Bad request") from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Bad request")

    if payload.get("type") == "url_verification":
        challenge = payload.get("challenge")
        if not isinstance(challenge, str):
            raise HTTPException(status_code=400, detail="Bad request")
        return SlackEventAck(challenge=challenge)
    if payload.get("type") != "event_callback":
        return SlackEventAck()

    channel_id = str(channel["id"])
    message = interpret(
        payload.get("event"), (channel.get("config") or {}).get("bot_user_id") or "",
    )
    if message is None:
        return SlackEventAck()

    try:
        if message.needs_pending and not await _has_pending_question(
            channel_id, message.sender_key,
        ):
            return SlackEventAck()

        p = message.event_payload
        dedup_key = f"slack:{channel_id}:{p['slack_channel']}:{p['ts']}"
        if not await event_dedup.claim(dedup_key):
            return SlackEventAck()
    except Exception as exc:
        # Redis or the database is unavailable: let Slack retry.
        logger.error("Slack event not accepted: channel=%s error=%s", channel_id, type(exc).__name__)
        raise HTTPException(status_code=503, detail="Temporarily unavailable") from None

    if message.bare_answer_hint:
        background_tasks.add_task(_send_hint, channel, message)
        return SlackEventAck()

    sender_info: dict[str, Any] = {
        "slack_channel": p["slack_channel"], "slack_user_id": p["slack_user_id"],
    }
    try:
        await queue_manager.enqueue_workflow_trigger(
            channel_id, "slack", message.text, sender_info, message.event_payload,
        )
    except RateLimitExceededError:
        return SlackEventAck()
    except Exception as exc:
        logger.error("Slack event not queued: channel=%s error=%s", channel_id, type(exc).__name__)
        try:
            await event_dedup.release(dedup_key)
        except Exception as release_exc:
            logger.error(
                "Slack dedup key not released: channel=%s error=%s",
                channel_id, type(release_exc).__name__,
            )
        raise HTTPException(status_code=503, detail="Temporarily unavailable") from None
    return SlackEventAck()
