"""LLM construction, fallback factories, and tool loading for agent nodes."""

from typing import Any

from app.features.tools.tool_manager import (
    get_tools_and_instructions_for_node,
    flatten_tools,
)
from app.features.workflow.llm_provider import (
    build_llm_from_config_row,
    check_model_address,
    guarded,
    init_chat_llm_from_db,
    is_gemini_model,
    is_openai_image_api_model,
    key_for,
)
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
    vendor = (llm_config.get("vendor_name") or "").strip().lower()
    # Without an address the key goes to OpenAI. At one, such as that of Azure, others draw in the same way, but not OpenRouter.
    draws_like_openai = vendor in ("", "openai") or (api_base and vendor != "openrouter")
    if is_image_model and is_openai_image_api_model(name) and draws_like_openai:
        from app.utils.llm_compat.openai_image import OpenAIImageChatWrapper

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


def build_fallback_factories(
    fallback_rows: list[dict[str, Any]],
    *,
    run_tool_map: dict[str, Any],
    pii_guard_config: dict[str, Any] | None = None,
) -> list[Any]:
    """Create lazy async factories that produce tool-bound fallback LLMs.

    Each factory builds an LLM from a system-settings config row, then
    binds the current tool list so it can replace the primary LLM inside
    ``invoke_with_retry``.

    For Gemini-family fallback models, AFC (Automatic Function Calling) is
    disabled so the google-genai SDK does not intercept tool call responses.
    """
    from app.utils.llm_compat.base import FallbackLLMFactory

    effective_tools: list[Any] = list(run_tool_map.values())
    factories: list[FallbackLLMFactory] = []
    for row in fallback_rows:
        async def _factory(r: dict[str, Any] = row) -> Any:
            base = await build_llm_from_config_row(r, pii_guard_config=pii_guard_config)
            if effective_tools:
                bound = base.bind_tools(effective_tools)
                if is_gemini_model(r):
                    bound = _disable_afc(bound)
                return bound
            return base
        factories.append(_factory)
    return factories


def _disable_afc(bound_model: Any) -> Any:
    """Chain an AFC-disable binding onto a tool-bound Gemini model.

    The google-genai SDK enables Automatic Function Calling by default,
    causing it to intercept tool call responses and attempt local execution.
    LangChain tools are not plain Python callables, so AFC silently fails
    and the model returns text instead of tool calls.
    """
    try:
        from google.genai.types import AutomaticFunctionCallingConfig
        return bound_model.bind(
            automatic_function_calling=AutomaticFunctionCallingConfig(disable=True),
        )
    except ImportError:
        return bound_model


async def load_tools_and_instructions(
    skills_config: list[dict[str, Any]],
    *,
    workflow_id: str = "",
    node_name: str = "",
) -> tuple[list[Any], list[str], list[dict[str, str]], dict[str, str], list[str]]:
    if not skills_config:
        return [], [], [], {}, []
    raw_tools, instructions, tool_metadata, tool_name_to_skill_id, failed_sources = (
        await get_tools_and_instructions_for_node(
            skills_config,
            workflow_id=workflow_id,
            node_name=node_name,
        )
    )
    return flatten_tools(raw_tools), instructions, tool_metadata, tool_name_to_skill_id, failed_sources
