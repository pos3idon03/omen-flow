"""The bot's own name in a group message: "@thebot yes" is a yes."""

import re
from typing import Any

from app.features.channels import channel_manager

_MENTION = re.compile(r"(?<!\w)@\w+[,:]?")
_SHORT = 3  # words


def has_mention(tg_message: dict[str, Any]) -> bool:
    entities = tg_message.get("entities") or tg_message.get("caption_entities") or []
    return any(entity.get("type") == "mention" for entity in entities)


async def without_bot_name(channel: dict[str, Any], text: str) -> str | None:
    """``text`` without the mentions of this bot. None when its name is not known now."""
    name = await channel_manager.telegram_bot_name(channel)
    if not name:
        return None
    return re.sub(rf"(?<!\w)@{re.escape(name)}(?!\w)[,:]?", "", text, flags=re.IGNORECASE).strip()


def may_be_short_answer(text: str) -> bool:
    """Whether ``text`` could be a yes or a no, were it not for the mentions in it."""
    return len(_MENTION.sub("", text).split()) <= _SHORT
