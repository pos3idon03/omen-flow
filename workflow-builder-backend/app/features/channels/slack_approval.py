"""Approval messages with Approve and Reject buttons, sent by a shared Slack bot."""

import uuid
from datetime import datetime, timezone
from typing import Any

from app.features.approvals.approval_formatter import BLANK, TOOL_FAILURE, is_too_long, slack_content
from app.features.channels import channel_manager, slack_client
from app.features.channels.channel_replier import escape_slack
from app.features.channels.channel_secrets import get_secret
from app.utils.errors import ActionTooLongError, HiddenInSlackError, TooLongForSlackError
from app.utils.logger import get_logger

logger = get_logger(__name__)

# Button action id -> the decision its value must carry.
APPROVAL_ACTIONS = {"workflow_approve": "approved", "workflow_reject": "rejected"}
_VALUE_SEPARATOR = "|"

MAX_SECTION_LENGTH = 3000  # Slack refuses the whole message above this
SHORTENED_NOTE = "\n… (shortened; the app shows more)"
_MAX_NAME_LENGTH = 100
_DEFAULT_PROMPT = "Someone needs your approval."
_FENCE = "```"
# What ``reviewed_calls`` makes of the two answers about a failing tool.
_FAILURE_ANSWERS = (
    "Approve: the agent is told to try this tool again. Reject: the agent is told to go on without it."
)


def _encode_action_value(approval_id: str, decision: str) -> str:
    return f"{approval_id}{_VALUE_SEPARATOR}{decision}"


def decode_action_value(action_id: str, value: Any) -> tuple[str, str]:
    """``(approval_id, decision)`` from a clicked button; ValueError when malformed."""
    parts = value.split(_VALUE_SEPARATOR) if isinstance(value, str) else []
    if len(parts) != 2 or parts[1] != APPROVAL_ACTIONS.get(action_id):
        raise ValueError("malformed action value")
    return str(uuid.UUID(parts[0])), parts[1]


def _escape_within(raw: str, limit: int) -> tuple[str, bool]:
    """``raw`` escaped for Slack in at most ``limit`` characters, and whether it was cut.

    Cut before escaping, so the end never falls inside an entity such as ``&amp;``.
    """
    end = 0
    for char in raw:
        limit -= len(escape_slack(char))
        if limit < 0:
            return escape_slack(raw[:end]), True
        end += 1
    return escape_slack(raw), False


def shorten(raw: str, limit: int, note: str = SHORTENED_NOTE) -> str:
    """Escape ``raw`` in at most ``limit`` characters, ending with ``note`` when cut."""
    text, was_cut = _escape_within(raw, limit - len(note))
    return text + note if was_cut else text


def fits_in_section(raw: str) -> bool:
    """True when ``raw`` is shown whole, so nothing of it has to be looked up in the app."""
    return not _escape_within(raw, MAX_SECTION_LENGTH - len(SHORTENED_NOTE))[1]


def section(text: str) -> dict[str, Any]:
    # verbatim: Slack must not turn bare names such as @here into mentions.
    return {"type": "section", "text": {"type": "mrkdwn", "text": text, "verbatim": True}}


def content_section(content: str, note: str = SHORTENED_NOTE) -> tuple[dict[str, Any], bool]:
    """The block that shows ``content``, ending with ``note`` when it was cut, and whether it was."""
    intro = f"*Content for review:*\n{_FENCE}\n"
    outro = f"\n{_FENCE}"
    # A fence inside the text would end the code block early.
    unfenced = content.replace(_FENCE, "`​`​`")
    text, was_cut = _escape_within(
        unfenced, MAX_SECTION_LENGTH - len(intro + outro + note),
    )
    return section(intro + text + outro + (note if was_cut else "")), was_cut


def slack_prompt(asked: dict[str, Any], metadata: dict[str, Any] | None) -> str:
    """The question as Slack shows it: below its note, which comes first so that it is never cut."""
    metadata = metadata or {}
    answers = _FAILURE_ANSWERS if metadata.get("question") == TOOL_FAILURE else ""
    parts = (metadata.get("note"), asked.get("interrupt_prompt"), answers)
    return "\n\n".join(part for part in parts if part)


def why_not_approved(asked: dict[str, Any], metadata: dict[str, Any] | None) -> ActionTooLongError | None:
    """Why Slack may not approve this question. None when its message shows all of it.

    ``asked`` and ``metadata`` are those of the approval. The message and a click both ask here.
    """
    if is_too_long(metadata):
        return ActionTooLongError()
    content = slack_content(asked)
    if content.is_cut or content_section(content.text or "")[1] or not fits_in_section(slack_prompt(asked, metadata)):
        return TooLongForSlackError()
    return HiddenInSlackError() if content.hides else None


def from_to_block(sender: str | None, role: str | None, has_role: bool) -> dict[str, Any]:
    """Who asks whom, each on its own line and as plain text, so that a name cannot add to it or look like more.

    Never an email address, as a channel has many readers: of a name that is one, only the start.
    """
    def shown(name: str | None) -> str:
        line = " ".join("".join(char if char.isprintable() else " " for char in BLANK.sub(" ", name or "")).split())
        return line if len(line) <= _MAX_NAME_LENGTH else line[:_MAX_NAME_LENGTH - 1] + "…"

    to = shown(role) or ("The chosen role" if has_role else "Anyone with the Builder role")
    text = f"From: {shown((sender or '').partition('@')[0]) or 'Unknown sender'}\nTo: {to}"
    return {"type": "section", "text": {"type": "plain_text", "text": text, "emoji": False}}


def _deadline_section(expires_at: str) -> dict[str, Any]:
    """Until when it can be answered, in the time zone of each reader."""
    at = datetime.fromisoformat(expires_at).astimezone(timezone.utc)
    shown = f"<!date^{int(at.timestamp())}^{{date_short}} at {{time}}|{at:%Y-%m-%d %H:%M} UTC>"
    return section(f"Expires {shown}. Without an answer it counts as rejected.")


def _button(label: str, style: str, action_id: str, approval_id: str) -> dict[str, Any]:
    return {
        "type": "button",
        "text": {"type": "plain_text", "text": label},
        "style": style,
        "action_id": action_id,
        "value": _encode_action_value(approval_id, APPROVAL_ACTIONS[action_id]),
    }


def _build_blocks(
    from_to: dict[str, Any], prompt: str, content: str | None, approval_id: str, no_approval: str = "",
    expires_at: str | None = None,
) -> list[dict[str, Any]]:
    """``from_to`` is a block; ``prompt`` is already escaped and shortened; ``content`` is raw. ``no_approval`` takes the place of Approve."""
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": "Approval Required"}},
        from_to,
        section(prompt),
    ]
    if content and content.strip():
        blocks.append(content_section(content)[0])
    if expires_at:  # a block of its own, so it takes no room from what is approved
        blocks.append(_deadline_section(expires_at))
    buttons = [_button("Reject", "danger", "workflow_reject", approval_id)]
    if no_approval:
        blocks.append(section(no_approval))
    else:
        buttons.insert(0, _button("Approve", "primary", "workflow_approve", approval_id))
    blocks.append({"type": "divider"})
    blocks.append({"type": "actions", "elements": buttons})
    return blocks


async def send_approval_message(
    *,
    approval_id: str,
    slack_bot_id: str,
    slack_channel_id: str,
    from_to: dict[str, Any],
    prompt: str,
    content: str | None,
    no_approval: str = "",
    expires_at: str | None = None,
) -> bool:
    """Ask for an approval in a Slack channel. False (logged) when it was not sent.

    With ``no_approval``, the reason, it can only be rejected there (see ``why_not_approved``).
    """
    if not slack_bot_id or not slack_channel_id:
        logger.warning(
            "Slack approval not sent, no bot or channel chosen: approval=%s", approval_id,
        )
        return False

    bot = await channel_manager.get_shared_slack_bot(slack_bot_id)
    token = get_secret(bot, "bot_token") if bot else ""
    if not token:
        logger.warning(
            "Slack approval not sent, the bot is missing, inactive or not shared: "
            "approval=%s bot=%s",
            approval_id, slack_bot_id,
        )
        return False

    text = shorten(prompt if prompt.strip() else _DEFAULT_PROMPT, MAX_SECTION_LENGTH)
    try:
        await slack_client.post_message(
            token, slack_channel_id, text,
            blocks=_build_blocks(from_to, text, content, approval_id, no_approval, expires_at),
        )
    except slack_client.SlackError as exc:
        logger.error(
            "Slack approval not sent: approval=%s bot=%s code=%s",
            approval_id, slack_bot_id, exc.code,
        )
        return False
    logger.info("Slack approval sent: approval=%s bot=%s", approval_id, slack_bot_id)
    return True


async def send_out_of_date_notice(approval: dict[str, Any], reason: str) -> None:
    """Correct an "Approved by" message whose answer came too late to count, with the ``reason``."""
    asked = approval.get("interrupt_data") or {}
    bot = await channel_manager.get_shared_slack_bot(asked.get("slack_bot_id") or "")
    token = get_secret(bot, "bot_token") if bot else ""
    if not token:
        logger.warning("Out-of-date notice not sent, no bot: approval=%s", approval["id"])
        return
    title = shorten(approval.get("title") or "", 300, note="…")
    try:
        await slack_client.post_message(
            token, asked.get("slack_channel_id") or "", f"{reason} ({title})",
        )
    except slack_client.SlackError as exc:
        logger.error("Out-of-date notice not sent: approval=%s code=%s", approval["id"], exc.code)
