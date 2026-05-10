"""Communication-tool detection and trigger-reply instruction building."""

from typing import Any

_COMM_TOOL_KEYWORDS: dict[str, str] = {
    "telegram": "telegram",
    "nango_gmail": "gmail",
    "o365": "o365",
}


def has_explicit_recipients(tool_configs: dict[str, Any]) -> bool:
    """Return True when any per-tool config contains a non-empty recipients list.

    This signals the user explicitly configured send targets, so the LLM
    should be forced to call tools rather than respond with text.
    """
    for per_tool in tool_configs.values():
        if isinstance(per_tool, dict) and per_tool.get("recipients"):
            return True
    return False


def detect_comm_tool_types(tool_names: set[str]) -> set[str]:
    """Return the set of communication tool families available to this agent.

    Scans tool names for known prefixes/substrings to determine which
    messaging channels the agent can use (e.g. ``{"telegram", "gmail"}``).
    """
    found: set[str] = set()
    for name in tool_names:
        lower = name.lower()
        for keyword, family in _COMM_TOOL_KEYWORDS.items():
            if keyword in lower:
                found.add(family)
    return found


def build_trigger_reply_instructions(
    trigger_context: dict[str, Any],
    comm_tool_types: set[str],
) -> str:
    """Build dynamic instructions telling the LLM to reply to the sender.

    Only produces instructions when the agent actually has communication
    tools that match the trigger channel (e.g. Telegram tools for a
    Telegram trigger).  For email channels the actual sender address is
    unknown at trigger time so the instruction asks the agent to discover
    it from the email content.
    """
    parts: list[str] = []

    chat_id = trigger_context.get("chat_id")
    message_id = trigger_context.get("message_id")
    if chat_id and "telegram" in comm_tool_types:
        reply_part = (
            f" You MUST set the reply_to_message_id parameter to {message_id} so the "
            f"message appears as a reply to the original message."
            if message_id
            else ""
        )
        parts.append(
            f"IMPORTANT: You MUST also send your final response as a Telegram "
            f"message to chat ID '{chat_id}' using the nango_telegram_send_message "
            f"tool with '{chat_id}' as the chat_id parameter.{reply_part}"
        )

    if "gmail" in comm_tool_types and trigger_context.get("emailAddress"):
        sender_email = trigger_context.get("from", "")
        original_subject = trigger_context.get("subject", "")
        reply_subject = (
            f"Re: {original_subject}" if original_subject and not original_subject.startswith("Re:")
            else original_subject
        )

        if sender_email:
            parts.append(
                f"IMPORTANT: You MUST send your final response using the "
                f"nango_gmail_send_message tool. Set the 'to' field to '{sender_email}'"
                + (f" and the 'subject' field to '{reply_subject}'" if reply_subject else "")
                + ". Send the full analysis as the message body."
                " Format the body using HTML tags (h2, p, ul/li, br, b) for"
                " proper email rendering. Do NOT use markdown syntax."
            )
        else:
            parts.append(
                "IMPORTANT: After reading the incoming email, you MUST reply to "
                "the original sender using the nango_gmail_send_message tool addressed "
                "to the sender's email address."
                " Format the body using HTML tags (h2, p, ul/li, br, b) for"
                " proper email rendering. Do NOT use markdown syntax."
            )

    if "o365" in comm_tool_types and trigger_context.get("resource"):
        parts.append(
            "IMPORTANT: After reading the incoming email, you MUST reply to "
            "the original sender using the o365_send_message tool addressed "
            "to the sender's email address."
            " Format the body using HTML tags (h2, p, ul/li, br, b) for"
            " proper email rendering. Do NOT use markdown syntax."
        )

    return "\n\n".join(parts)
