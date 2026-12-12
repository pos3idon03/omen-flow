"""Decide what a Slack ``event_callback`` means for a bot-token channel.

Pure functions: no I/O. Everything in the event is untrusted. The result only
ever carries the five Slack identifiers and the text; a message cannot add
keys to the payload or choose a workflow, user or channel.
"""

import re
from dataclasses import dataclass
from typing import Any

from app.features.channels.channel_replier import extract_sender_key

# Slack ids and timestamps. Strict so a value can never contain the ":" that
# separates the parts of a sender key.
_ID = re.compile(r"[A-Z0-9]{1,32}")
_TS = re.compile(r"\d{1,12}\.\d{1,12}")

# An unmentioned thread message that opens by addressing someone else is not for the bot.
_ADDRESSES_SOMEONE = re.compile(
    r"\s*<(?:@[A-Z0-9]+|!subteam\^[A-Z0-9]+|!here|!channel|!everyone)(?:\|[^<>]*)?>"
)

_ALLOWED_SUBTYPES = frozenset({"file_share", "thread_broadcast"})
_EVENT_TYPES = frozenset({"message", "app_mention"})

# A top-level DM that is only one of these is an answer meant for an open question.
BARE_ANSWERS = frozenset({
    "yes", "y", "ok", "accept", "sure", "go", "no", "n", "reject", "cancel", "1", "2", "3",
})


@dataclass(frozen=True)
class SlackMessage:
    text: str
    event_payload: dict[str, Any]
    # An unmentioned reply in a channel thread: only valid with a pending question.
    needs_pending: bool = False
    # A new top-level DM that is just a bare answer: hint instead of running.
    bare_answer_hint: bool = False

    @property
    def sender_key(self) -> str:
        return extract_sender_key("slack", self.event_payload)


def decode_entities(text: str) -> str:
    """Decode the three escapes Slack applies to message text (``&amp;`` last)."""
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def _valid(pattern: re.Pattern[str], value: Any) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def interpret(event: Any, bot_user_id: str) -> SlackMessage | None:
    """Return what to do with ``event``, or None to ignore it."""
    if not isinstance(event, dict) or not bot_user_id:
        return None
    event_type = event.get("type")
    if event_type not in _EVENT_TYPES:
        return None
    if event.get("bot_id") or event.get("edited") or event.get("user") == bot_user_id:
        return None
    if event.get("subtype") not in (None, *_ALLOWED_SUBTYPES):
        return None

    channel, ts, user = event.get("channel"), event.get("ts"), event.get("user")
    if not (_valid(_ID, channel) and _valid(_TS, ts) and _valid(_ID, user)):
        return None
    raw_thread = event.get("thread_ts")
    if raw_thread is not None and not _valid(_TS, raw_thread):
        return None
    raw_text = event.get("text")
    if not isinstance(raw_text, str):
        return None

    mention = re.compile(rf"<@{re.escape(bot_user_id)}(?:\|[^<>]*)?>")
    mentioned = mention.search(raw_text) is not None
    text = decode_entities(mention.sub("", raw_text)).strip()
    if not text:
        return None

    is_dm = event.get("channel_type") == "im"
    in_thread = raw_thread is not None and raw_thread != ts
    explicit = event_type == "app_mention" or mentioned

    if not (is_dm or explicit or in_thread):
        return None  # a channel message that is not for the bot
    if not is_dm and not explicit and _ADDRESSES_SOMEONE.match(text):
        return None

    payload = {
        "slack_channel": channel,
        "thread_ts": raw_thread or ts,
        "ts": ts,
        "slack_user_id": user,
        "text": text,
        "is_dm": is_dm,
    }
    return SlackMessage(
        text=text,
        event_payload=payload,
        needs_pending=not is_dm and not explicit,
        bare_answer_hint=is_dm and not in_thread and text.lower() in BARE_ANSWERS,
    )
