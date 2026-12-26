"""What every config of a standalone agent or a step must follow before it is saved, also one that comes back from the history."""

from typing import Any

from app.features.approvals.approval_settings import validate_approval_settings
from app.features.rag.conversation_stores import check_connection
from app.features.templates.placement import validate_artifacts
from app.features.workflow.llm_provider import validate_model_address
from app.models.prompt import prompt_of


async def check_agent_config(config: dict[str, Any]) -> None:
    prompt_of(config)
    await validate_approval_settings(config)
    await validate_artifacts(config)
    await check_connection(config)
    await validate_model_address(config)
