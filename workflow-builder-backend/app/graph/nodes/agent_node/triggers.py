"""Recipient detection and trigger-reply instruction building."""

from typing import Any


def has_explicit_recipients(tool_configs: dict[str, Any]) -> bool:
    """Return True when any per-tool config contains a non-empty recipients list.

    This signals the user explicitly configured send targets, so the LLM
    should be forced to call tools rather than respond with text.
    """
    for per_tool in tool_configs.values():
        if isinstance(per_tool, dict) and per_tool.get("recipients"):
            return True
    return False


def build_trigger_reply_instructions(trigger_context: dict[str, Any]) -> str:
    """Build instructions for agents running from a channel trigger.

    A Telegram or Slack reply is delivered to the sender automatically from
    the workflow's final response, so the agent is told not to send it itself.
    Returns an empty string for any other trigger.
    """
    if trigger_context.get("chat_id"):
        service = "Telegram sender"
    elif trigger_context.get("slack_channel"):
        service = "Slack thread"
    else:
        return ""
    return (
        f"Your final response is delivered to the {service} "
        "automatically. Write it as the reply itself and do not try to send "
        "it yourself."
    )
