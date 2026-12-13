"""An action that the sender of a request approves or rejects by replying in Slack or Telegram.

It is shown whole in one message. When that has no room for it, it can only be rejected there.
"""

from dataclasses import dataclass
from typing import Any

from app.features.approvals.approval_formatter import SHORTENED, slack_content
from app.features.channels.slack_approval import (
    MAX_SECTION_LENGTH,
    content_section,
    fits_in_section,
    section,
    shorten,
    slack_prompt,
)
from app.utils.errors import TooLongForChannelError

# Telegram refuses a text above 4096 characters. An emoji can count as two, as it does here.
_TELEGRAM_LENGTH = 4000
_CUT = f"\n{SHORTENED}"


@dataclass(frozen=True)
class ActionMessage:
    action: str  # what will run, whole, to compare it with what was shown
    is_whole: bool  # whether the message shows all of it
    text: str
    blocks: list[dict[str, Any]] | None = None  # for Slack, which shows them in the place of ``text``


def is_action(question: dict[str, Any]) -> bool:
    """Whether a yes to this question lets a tool run."""
    return question.get("interrupt_type") == "guard" and bool(question.get("tool_name"))


def render(channel_type: str, question: dict[str, Any], note: str = "") -> ActionMessage:
    """The message that asks about ``question``. ``note`` comes first, so it is never cut."""
    arguments, is_cut = slack_content(question)
    arguments = arguments or "No arguments."
    title = f"{question.get('interrupt_prompt') or ''}\nTool: {question['tool_name']}".strip()
    head = slack_prompt({"interrupt_prompt": title}, {"note": note})
    action = f"{title}\n\n{arguments}"
    if channel_type == "slack":
        shown, was_cut = content_section(arguments, _CUT)
        is_whole = fits_in_section(head) and not is_cut and not was_cut
        text = shorten(head, MAX_SECTION_LENGTH, _CUT)
        blocks = [section(text), shown, *([] if is_whole else [section(TooLongForChannelError().message)])]
        return ActionMessage(action, is_whole, text, blocks)
    text = f"{head}\n\n{arguments}"
    is_whole = not is_cut and _length(text) <= _TELEGRAM_LENGTH
    if not is_whole:
        end = f"{_CUT}\n\n{TooLongForChannelError().message}"
        text = _first(text, _TELEGRAM_LENGTH - _length(end)) + end
    return ActionMessage(action, is_whole, text)


def _length(text: str) -> int:
    return len(text.encode("utf-16-le", "replace")) // 2


def _first(text: str, length: int) -> str:
    return text.encode("utf-16-le", "replace")[: length * 2].decode("utf-16-le", "ignore")
