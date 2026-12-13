"""An action that the sender of a request approves or rejects by replying in Slack or Telegram.

It is shown whole in one message. When that has no room for it, it can only be rejected there.
"""

from dataclasses import dataclass
from typing import Any

from app.features.approvals.approval_formatter import SHORTENED, ChannelContent, slack_content
from app.features.channels.slack_approval import (
    MAX_SECTION_LENGTH,
    content_section,
    fits_in_section,
    section,
    shorten,
    slack_prompt,
)
from app.utils.errors import ActionTooLongError, HiddenInChannelError, TooLongForChannelError

# Telegram refuses a text above 4096 characters. An emoji can count as two, as it does here.
_TELEGRAM_LENGTH = 4000
_REPLY_ROOM = 130  # of that for what to reply, always the same, so that a code does not decide what fits
_CUT = f"\n{SHORTENED}"


@dataclass(frozen=True)
class ActionMessage:
    action: str  # what will run, whole, to compare it with what was shown
    refusal: ActionTooLongError | None  # why it cannot be approved there. None when the message shows all of it
    text: str
    blocks: list[dict[str, Any]] | None = None  # for Slack, which shows them in the place of ``text``


def is_action(question: dict[str, Any]) -> bool:
    """Whether a yes to this question lets a tool run."""
    return question.get("interrupt_type") == "guard" and bool(question.get("tool_name"))


def render(channel_type: str, question: dict[str, Any], note: str = "", code: str = "") -> ActionMessage:
    """The message that asks about ``question``. ``note`` comes first, so it is never cut.

    ``code`` names the question when more than one waits for the sender. It does not decide what fits.
    """
    content = slack_content(question)
    arguments = content.text or "No arguments."
    title = (question.get("interrupt_prompt") or "", f"Tool: {question['tool_name']}", content.hidden_line)
    prompt = "\n".join(line for line in title if line)
    head = slack_prompt({"interrupt_prompt": prompt}, {"note": note})
    action = f"{prompt}\n\n{arguments}"
    if channel_type == "slack":
        shown, was_cut = content_section(arguments, _CUT)
        refusal = _refusal(content, fits_in_section(head) and not was_cut, code)
        text = shorten(head, MAX_SECTION_LENGTH, _CUT)
        return ActionMessage(action, refusal, text, [section(text), shown, section(_reply(refusal, code))])
    text = f"{head}\n\n{arguments}"
    refusal = _refusal(content, _length(text) <= _TELEGRAM_LENGTH - _REPLY_ROOM, code)
    end = f"\n\n{_reply(refusal, code)}"
    if _length(text + end) > _TELEGRAM_LENGTH:
        end = _CUT + end
    return ActionMessage(action, refusal, _first(text, _TELEGRAM_LENGTH - _length(end)) + end)


def _refusal(content: ChannelContent, fits: bool, code: str) -> ActionTooLongError | None:
    no = f"no {code}".strip()
    if content.is_cut or not fits:
        return TooLongForChannelError(no)
    return HiddenInChannelError(no) if content.hides_group else None


def _reply(refusal: ActionTooLongError | None, code: str) -> str:
    """What the sender can answer. ``reviewed_calls`` decides what counts as a yes."""
    if refusal:
        return refusal.message
    if code:
        return f'Reply "yes {code}" to approve this one. Reply "no {code}" to reject it.'
    return 'Reply "yes" to approve. Any other answer rejects it.'


def _length(text: str) -> int:
    return len(text.encode("utf-16-le", "replace")) // 2


def _first(text: str, length: int) -> str:
    return text.encode("utf-16-le", "replace")[: length * 2].decode("utf-16-le", "ignore")
