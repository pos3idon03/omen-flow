"""LLM construction and tool loading for agent nodes."""

from typing import Any

from app.features.tools.tool_manager import (
    get_tools_and_instructions_for_node,
    flatten_tools,
)
from app.features.workflow.llm_provider import (
    check_model_address,
    guarded,
    init_chat_llm_from_db,
    key_for,
)
from app.utils.llm_compat import adapter_for
from app.utils.llm_compat.openai_image import OpenAIImageChatWrapper
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def build_llm(
    llm_config: dict[str, Any],
    *,
    pii_guard_config: dict[str, Any] | None = None,
    is_image_model: bool = False,
) -> Any:
    """The model of a config that comes from ``model_in_use``."""
    name, api_base = llm_config.get("name") or "", llm_config.get("base_url")
    # By the vendor alone: without one, OpenAI is asked to draw, whatever the name begins with.
    adapter = adapter_for({"vendor_name": llm_config.get("vendor_name")})
    if is_image_model and adapter.draws_over_images_api(name, api_base):
        check_model_address(name, api_base)
        logger.info(
            "Agent LLM '%s' is an OpenAI image model — using "
            "OpenAIImageChatWrapper (Images API) instead of chat completions",
            name,
        )
        llm = OpenAIImageChatWrapper(
            model=name, api_key=key_for(api_base, llm_config.get("api_key")), api_base=api_base,
        )
        return guarded(llm, pii_guard_config)
    return init_chat_llm_from_db(
        llm_config, pii_guard_config=pii_guard_config, skip_type_check=is_image_model,
    )


async def load_tools_and_instructions(
    skills_config: list[dict[str, Any]],
    *,
    workflow_id: str = "",
    node_name: str = "",
    user_id: str,
    reuse: dict[str, Any] | None = None,
) -> tuple[list[Any], list[str], list[dict[str, str]], dict[str, str], list[str]]:
    if not skills_config:
        return [], [], [], {}, []
    raw_tools, instructions, tool_metadata, tool_name_to_skill_id, failed_sources = (
        await get_tools_and_instructions_for_node(
            skills_config,
            workflow_id=workflow_id,
            node_name=node_name,
            user_id=user_id,
            reuse=reuse,
        )
    )
    return flatten_tools(raw_tools), instructions, tool_metadata, tool_name_to_skill_id, failed_sources
