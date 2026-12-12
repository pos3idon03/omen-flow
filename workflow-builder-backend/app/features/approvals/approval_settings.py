"""Checks the Slack bot chosen in node and agent approval settings."""

from typing import Any, Iterator

from app.features.channels import channel_manager
from app.utils.errors import WorkflowBuilderError


class InvalidApprovalBotError(WorkflowBuilderError):
    def __init__(self) -> None:
        super().__init__(
            "The Slack bot chosen for approvals is not a shared Slack bot. "
            "Choose one that was added under Channels.",
            status_code=400,
        )


def _approval_blocks(config: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Every place in a node or agent config that can name a Slack bot."""
    per_skill = config.get("skill_approval_configs")
    candidates = [config, config.get("gate_config")]
    if isinstance(per_skill, dict):
        candidates.extend(per_skill.values())
    yield from (c for c in candidates if isinstance(c, dict))


async def validate_approval_settings(config: dict[str, Any]) -> None:
    """Raise a 400 when a chosen ``slack_bot_id`` is not a shared Slack bot.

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
