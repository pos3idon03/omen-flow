"""Inbound Slack events and button clicks for bot-token channels.

The events route only verifies the signature, filters, claims the event and
queues it, so it answers inside Slack's 3 seconds. A click is recorded and its
resume queued before the answer; the Slack message is updated afterwards.
Nothing Slack sent (text, tokens, the response URL, the signing secret, the
event key) is logged.
"""

import json
from typing import Any
from urllib.parse import parse_qs

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel

from app.dal import approval_dal, trigger_channel_dal
from app.features.approvals import approval_manager
from app.features.channels import event_dedup, pairing, rate_limit_notice, slack_client
from app.features.channels.channel_secrets import get_secret
from app.features.channels.pending_questions import has_pending_question
from app.features.channels.slack_approval import APPROVAL_ACTIONS, decode_action_value, shorten
from app.features.channels.slack_events import SlackMessage, interpret
from app.features.queue import queue_manager
from app.features.workflow import run_origin
from app.utils.answer_words import is_bare
from app.utils.errors import ActionTooLongError, ApprovalOutOfDateError, CodeNotApprovedError, RateLimitExceededError
from app.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()

MAX_BODY_BYTES = 1024 * 1024
# Short claim until the event is queued, then kept for an hour: a crash in
# between must not lose the message for a whole hour.
CLAIM_TTL_SECONDS = 60
QUEUED_TTL_SECONDS = 3600
BARE_ANSWER_HINT = (
    "Please reply in the thread under my question so I know which request you mean."
)
WAITS_HINT = f"{run_origin.WAITS_MESSAGE} If you meant another question, please reply in the thread under it."
ANSWER_NOT_SAVED = "Your answer could not be saved. Please click again in a moment."


class SlackEventAck(BaseModel):
    ok: bool = True
    challenge: str | None = None


class SlackInteractionAck(BaseModel):
    ok: bool = True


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


async def _send_hint(channel: dict, message: SlackMessage) -> None:
    token = get_secret(channel, "bot_token")
    if not token:
        return
    payload = message.event_payload
    try:
        any_thread = f"{payload['slack_channel']}:%:{payload['slack_user_id']}"
        waits = await run_origin.waits_for_reviewer(str(channel["id"]), any_thread)
    except Exception as exc:
        logger.warning("Slack hint, runs not checked: channel=%s error=%s", channel["id"], type(exc).__name__)
        waits = False
    try:
        await slack_client.post_message(
            token, payload["slack_channel"], WAITS_HINT if waits else BARE_ANSWER_HINT,
        )  # top-level: a threaded hint would make the next "yes" a new request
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
        if message.needs_pending and not (
            await has_pending_question(channel_id, message.sender_key)
            or is_bare(message.text) and await run_origin.waits_for_reviewer(channel_id, message.sender_key)
        ):
            return SlackEventAck()

        p = message.event_payload
        dedup_key = f"slack:{channel_id}:{p['slack_channel']}:{p['ts']}"
        if not await event_dedup.claim(dedup_key, CLAIM_TTL_SECONDS):
            if not await event_dedup.is_handled(dedup_key, CLAIM_TTL_SECONDS):
                raise ConnectionError("nobody knows yet whether it is queued")
            return SlackEventAck()
        if not await pairing.admit(channel, "slack", message.text, p, private=p["is_dm"]):
            await event_dedup.extend(dedup_key, QUEUED_TTL_SECONDS)
            return SlackEventAck()
    except Exception as exc:
        # Redis or the database is unavailable: let Slack retry.
        logger.error("Slack event not accepted: channel=%s error=%s", channel_id, type(exc).__name__)
        raise HTTPException(status_code=503, detail="Temporarily unavailable") from None

    if message.bare_answer_hint:
        await _keep(dedup_key, channel_id)
        background_tasks.add_task(_send_hint, channel, message)
        return SlackEventAck()

    sender_info: dict[str, Any] = {
        "slack_channel": p["slack_channel"], "slack_user_id": p["slack_user_id"],
    }
    try:
        await queue_manager.enqueue_workflow_trigger(
            channel_id, "slack", message.text, sender_info, message.event_payload,
            job_id=dedup_key, expects_pending=message.needs_pending,
        )
    except RateLimitExceededError:
        background_tasks.add_task(
            rate_limit_notice.tell_sender, channel, "slack", message.event_payload,
        )
        await _keep(dedup_key, channel_id)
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
    await _keep(dedup_key, channel_id)
    return SlackEventAck()


async def _keep(dedup_key: str, channel_id: str) -> None:
    """The event is done with. Never raises: the id of its job still blocks a second job."""
    try:
        await event_dedup.extend(dedup_key, QUEUED_TTL_SECONDS)
    except Exception as exc:
        logger.warning("Slack dedup key not extended: channel=%s error=%s", channel_id, type(exc).__name__)


def _parse_interaction(body: bytes) -> dict[str, Any]:
    """The JSON object in the form field ``payload``; 400 for anything else."""
    try:
        [raw] = parse_qs(body.decode("utf-8"), errors="strict", max_num_fields=10)["payload"]
        payload = json.loads(raw)
    except (KeyError, ValueError, RecursionError):
        raise HTTPException(status_code=400, detail="Bad request") from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Bad request")
    return payload


def _approval_action(payload: dict[str, Any]) -> dict[str, Any] | None:
    """The clicked Approve or Reject button, or None for any other interaction."""
    actions = payload.get("actions")
    if payload.get("type") != "block_actions" or not isinstance(actions, list):
        return None
    for action in actions:
        if isinstance(action, dict) and isinstance(action.get("action_id"), str):
            if action["action_id"] in APPROVAL_ACTIONS:
                return action
    return None


def _id_of(payload: dict[str, Any], field: str) -> str:
    value = payload.get(field)
    found = value.get("id") if isinstance(value, dict) else None
    if not isinstance(found, str) or not found:
        raise HTTPException(status_code=400, detail="Bad request")
    return found


def _was_sent_here(approval: dict[str, Any] | None, channel: dict[str, Any], slack_channel: str) -> bool:
    """True when this approval was asked by this bot in this Slack channel."""
    asked = (approval or {}).get("interrupt_data") or {}
    return (
        asked.get("slack_bot_id") == str(channel["id"])
        and asked.get("notification_channel") == "slack"
        and asked.get("slack_channel_id") == slack_channel
    )


async def _reply_to_click(
    channel_id: str, response_url: Any, text: str, *, replace_original: bool = False,
) -> None:
    try:
        await slack_client.post_response(response_url, text, replace_original=replace_original)
    except slack_client.SlackError as exc:
        logger.warning("Slack click not answered: channel=%s code=%s", channel_id, exc.code)


async def _record_answer(
    approval_id: str, decision: str, slack_user_id: str, channel_id: str,
) -> tuple[str, bool]:
    """Resolve the approval; returns the reply and whether it replaces the message."""
    try:
        row = await approval_manager.resolve_approval(
            approval_id, decision, None, resolved_via="slack", slack_user_id=slack_user_id,
        )
    except ApprovalOutOfDateError as exc:
        return exc.message, True
    except (ActionTooLongError, CodeNotApprovedError) as exc:
        return exc.message, False  # it stays open, and the message keeps its buttons
    except approval_manager.ApprovalAlreadyResolvedError as exc:
        # Answered in the app: the message still shows buttons, so take them away.
        # Answered in Slack: the message already says by whom.
        answered_in_slack = (exc.approval.get("metadata") or {}).get("resolved_via") == "slack"
        return exc.message, not answered_in_slack
    except Exception as exc:
        logger.error(
            "Slack approval click failed: channel=%s approval=%s error=%s",
            channel_id, approval_id, type(exc).__name__,
        )
        return ANSWER_NOT_SAVED, False
    title = shorten(row.get("title") or "", 300, note="…")
    return f"{decision.capitalize()} by <@{slack_user_id}>: {title}", True


@router.post("/slack/{event_key}/interactivity", response_model=SlackInteractionAck)
async def slack_interactivity(
    event_key: str, request: Request, background_tasks: BackgroundTasks,
) -> SlackInteractionAck:
    """Approve and Reject buttons of one shared bot. Other interactions are ignored."""
    channel, body = await load_verified_slack_channel(request, event_key)
    payload = _parse_interaction(body)
    action = _approval_action(payload)
    if action is None:
        return SlackInteractionAck()
    try:
        approval_id, decision = decode_action_value(action["action_id"], action.get("value"))
    except ValueError:
        raise HTTPException(status_code=400, detail="Bad request") from None
    slack_channel, slack_user_id = _id_of(payload, "channel"), _id_of(payload, "user")

    channel_id = str(channel["id"])
    if channel.get("user_id") is not None:
        logger.warning("Slack approval click refused, personal bot: channel=%s", channel_id)
        raise HTTPException(status_code=403, detail="Not allowed")
    try:
        approval = await approval_dal.get_approval(approval_id)
    except Exception as exc:
        logger.error("Slack click not handled: channel=%s error=%s", channel_id, type(exc).__name__)
        raise HTTPException(status_code=503, detail="Temporarily unavailable") from None
    if not _was_sent_here(approval, channel, slack_channel):
        logger.warning(
            "Slack approval click refused: channel=%s approval=%s", channel_id, approval_id,
        )
        raise HTTPException(status_code=403, detail="Not allowed")

    text, replace_original = await _record_answer(approval_id, decision, slack_user_id, channel_id)
    background_tasks.add_task(
        _reply_to_click, channel_id, payload.get("response_url"), text,
        replace_original=replace_original,
    )
    return SlackInteractionAck()
