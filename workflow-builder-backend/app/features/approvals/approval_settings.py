"""Checks node and agent approval settings before they are saved."""

from typing import Any, Iterator

from app.features.approvals.approval_expiry import MAX_MINUTES, PERIOD_KEY, is_period
from app.features.channels import channel_manager
from app.features.workflow.pause_gate import GUARD_CHANNELS
from app.utils.errors import WorkflowBuilderError

_PERSON_CHANNELS = GUARD_CHANNELS | {"trigger"}  # of a human step


class InvalidApprovalBotError(WorkflowBuilderError):
    def __init__(self) -> None:
        super().__init__(
            "The Slack bot chosen for approvals is not a shared Slack bot. "
            "Choose one that was added under Channels.",
            status_code=400,
        )


class UnknownApprovalChannelError(WorkflowBuilderError):
    def __init__(self, known: frozenset[str]) -> None:
        super().__init__(
            f"The notification channel of an approval must be one of: {', '.join(sorted(known))}.", status_code=400,
        )


class InvalidApprovalPeriodError(WorkflowBuilderError):
    def __init__(self) -> None:
        super().__init__(
            f"The time an approval may wait must be a whole number of minutes from 1 to {MAX_MINUTES}, "
            "or empty when it never expires.",
            status_code=400,
        )


def _approval_blocks(config: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Every place in a node or agent config that can name a Slack bot."""
    per_skill = config.get("skill_approval_configs")
    candidates = [config, config.get("gate_config")]
    if isinstance(per_skill, dict):
        candidates.extend(per_skill.values())
    yield from (c for c in candidates if isinstance(c, dict))


def guarded_skills(config: dict[str, Any]) -> set[str]:
    """The skills, or the names of tools, that these settings put a reviewer in front of."""
    guarded: set[str] = set()
    per_skill = config.get("skill_approval_configs")
    if isinstance(per_skill, dict):
        guarded |= {skill for skill, c in per_skill.items() if isinstance(c, dict) and c.get("enabled")}
    deep = config.get("deep_agent_config")
    if isinstance(deep, dict) and isinstance(deep.get("interrupt_tools"), list):
        guarded |= {tool for tool in deep["interrupt_tools"] if isinstance(tool, str)}
    return guarded


async def validate_approval_settings(config: dict[str, Any]) -> None:
    """Raise a 400 for an unknown channel, a ``slack_bot_id`` that is no shared Slack bot, or a period that is none.

    A missing bot is allowed, because the editor saves unfinished settings. An
    inactive one is allowed too, so other settings can still be saved while it
    is switched off; the run checks again before sending.
    """
    if (period := config.get(PERIOD_KEY)) not in (None, "") and not is_period(period):
        raise InvalidApprovalPeriodError()
    for block in _approval_blocks(config):
        channel = block.get("notification_channel")
        known = _PERSON_CHANNELS if block is config else GUARD_CHANNELS
        if channel and (not isinstance(channel, str) or channel not in known):
            raise UnknownApprovalChannelError(known)
        bot_id = block.get("slack_bot_id")
        if not bot_id:
            continue
        if not isinstance(bot_id, str) or not await channel_manager.get_shared_slack_bot(
            bot_id, require_active=False,
        ):
            raise InvalidApprovalBotError()
