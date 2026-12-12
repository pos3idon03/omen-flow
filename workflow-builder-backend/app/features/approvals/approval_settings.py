"""Checks node and agent approval settings before they are saved."""

import uuid
from typing import Any, Iterator

from app.dal import tool_dal
from app.features.channels import channel_manager
from app.features.tools.tool_manager import LIBRARY_TOOL_KEYS
from app.utils.errors import WorkflowBuilderError


class InvalidApprovalBotError(WorkflowBuilderError):
    def __init__(self) -> None:
        super().__init__(
            "The Slack bot chosen for approvals is not a shared Slack bot. "
            "Choose one that was added under Channels.",
            status_code=400,
        )


class ProviderToolGuardError(WorkflowBuilderError):
    def __init__(self, tool_name: str) -> None:
        super().__init__(
            f"'{tool_name}' runs at the model's provider, so it cannot wait for a reviewer. "
            "Turn off its approval, or remove the tool.",
            status_code=400,
        )


def _approval_blocks(config: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Every place in a node or agent config that can name a Slack bot."""
    per_skill = config.get("skill_approval_configs")
    candidates = [config, config.get("gate_config")]
    if isinstance(per_skill, dict):
        candidates.extend(per_skill.values())
    yield from (c for c in candidates if isinstance(c, dict))


def _guarded_skills(config: dict[str, Any]) -> set[str]:
    """The skills, or the names of tools, that these settings put a reviewer in front of."""
    guarded: set[str] = set()
    per_skill = config.get("skill_approval_configs")
    if isinstance(per_skill, dict):
        guarded |= {skill for skill, c in per_skill.items() if isinstance(c, dict) and c.get("enabled")}
    deep = config.get("deep_agent_config")
    if isinstance(deep, dict) and isinstance(deep.get("interrupt_tools"), list):
        guarded |= {tool for tool in deep["interrupt_tools"] if isinstance(tool, str)}
    return guarded


def _is_uuid(value: str) -> bool:
    try:
        return bool(uuid.UUID(value))
    except ValueError:
        return False


async def _refuse_provider_tools(config: dict[str, Any]) -> None:
    """The provider runs its own tools without telling us, so a guard on one would do nothing."""
    guarded = _guarded_skills(config)
    if by_name := guarded & LIBRARY_TOOL_KEYS:
        raise ProviderToolGuardError(min(by_name))
    inline = [s for s in config.get("skills") or [] if isinstance(s, dict) and s.get("id") in guarded]
    for tool in [*inline, *await tool_dal.get_tools_by_ids(sorted(filter(_is_uuid, guarded)))]:
        if tool.get("source_tool") in LIBRARY_TOOL_KEYS:
            raise ProviderToolGuardError(tool.get("name") or tool["source_tool"])


async def validate_approval_settings(config: dict[str, Any]) -> None:
    """Raise a 400 when a chosen ``slack_bot_id`` is not a shared Slack bot, or a guard cannot work.

    A missing bot is allowed, because the editor saves unfinished settings. An
    inactive one is allowed too, so other settings can still be saved while it
    is switched off; the run checks again before sending.
    """
    for block in _approval_blocks(config):
        bot_id = block.get("slack_bot_id")
        if not bot_id:
            continue
        if not isinstance(bot_id, str) or not await channel_manager.get_shared_slack_bot(
            bot_id, require_active=False,
        ):
            raise InvalidApprovalBotError()
    await _refuse_provider_tools(config)
