"""LLM construction, fallback factories, and tool loading for agent nodes."""

from typing import Any

from app.features.tools.tool_manager import (
    get_tools_and_instructions_for_node,
    flatten_tools,
)
from app.features.settings.settings_manager import NON_CHAT_TYPES
from app.features.workflow.llm_provider import (
    build_llm_from_config_row,
    check_model_address,
    init_chat_llm_from_db,
    init_google_chat_llm,
    init_google_chat_llm_default,
    is_gemini_model,
    is_openai_image_api_model,
    key_for,
)
from app.graph.nodes.node_utils import resolve_fallback_llm_rows
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _is_non_chat_config(llm_config: dict[str, Any]) -> bool:
    """Return True when the resolved config is a non-chat model type."""
    model_type = (llm_config.get("type") or "").strip()
    return model_type in NON_CHAT_TYPES


async def build_llm(
    llm_config: dict[str, Any],
    *,
    use_library: bool = False,
    pii_guard_config: dict[str, Any] | None = None,
    is_image_model: bool = False,
) -> Any:
    from app.features.workflow.llm_provider import resolve_llm_config

    llm_config = await resolve_llm_config(llm_config)

    if llm_config and _is_non_chat_config(llm_config) and not is_image_model:
        model_name = llm_config.get("name") or llm_config.get("llm", {}).get("name", "unknown")
        model_type = llm_config.get("type", "unknown")
        logger.warning(
            "Agent LLM '%s' (type: %s) is not a chat model; "
            "falling back to system primary LLM",
            model_name, model_type,
        )
        llm_config = None
    elif llm_config and _is_non_chat_config(llm_config) and is_image_model:
        model_name = llm_config.get("name") or llm_config.get("llm", {}).get("name", "unknown")
        logger.info(
            "Agent LLM '%s' is an image-generation model — bypassing "
            "non-chat guard (agent is configured for image generation)",
            model_name,
        )

    if is_image_model and llm_config:
        cfg_name = (
            llm_config.get("name")
            or (llm_config.get("llm") or {}).get("name", "")
        )
        if is_openai_image_api_model(cfg_name):
            from app.utils.llm_compat.openai_image import OpenAIImageChatWrapper

            api_key = (
                llm_config.get("api_key")
                or (llm_config.get("llm") or {}).get("api_key")
            )
            api_base = (
                llm_config.get("base_url")
                or (llm_config.get("llm") or {}).get("base_url")
            )
            check_model_address(llm_config.get("vendor_name"), api_base)
            logger.info(
                "Agent LLM '%s' is an OpenAI image model — using "
                "OpenAIImageChatWrapper (Images API) instead of chat completions",
                cfg_name,
            )
            return OpenAIImageChatWrapper(
                model=cfg_name, api_key=key_for(api_base, api_key), api_base=api_base,
            )

    if use_library:
        if llm_config and is_gemini_model(llm_config):
            logger.info("Using ChatGoogleGenerativeAI for library tools")
            return init_google_chat_llm(llm_config, pii_guard_config=pii_guard_config)
        if not llm_config:
            logger.info("Using default ChatGoogleGenerativeAI for library tools")
            return init_google_chat_llm_default(pii_guard_config=pii_guard_config)
        logger.warning(
            "Library tools require a Gemini model; "
            "falling back to ChatGoogleGenerativeAI with default model"
        )
        return init_google_chat_llm_default(pii_guard_config=pii_guard_config)

    _skip_type_check = is_image_model and llm_config and _is_non_chat_config(llm_config)

    if not llm_config:
        from app.features.settings.settings_manager import get_system_llm_config
        system_row = await get_system_llm_config("primary")
        return init_chat_llm_from_db(system_row, pii_guard_config=pii_guard_config)
    return init_chat_llm_from_db(
        llm_config, pii_guard_config=pii_guard_config,
        skip_type_check=_skip_type_check,
    )


def build_fallback_factories(
    fallback_rows: list[dict[str, Any]],
    *,
    run_tool_map: dict[str, Any],
    library_tools: list[Any],
    use_library: bool = False,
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

    effective_tools: list[Any] = list(run_tool_map.values()) + library_tools
    factories: list[FallbackLLMFactory] = []
    for row in fallback_rows:
        async def _factory(r: dict[str, Any] = row) -> Any:
            base = await build_llm_from_config_row(
                r, use_library=use_library, pii_guard_config=pii_guard_config,
            )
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


async def resolve_fallback_rows(
    *,
    disable_cross_model_fallback: bool,
    node_name: str,
    exclude_vendor: str,
    exclude_name: str,
) -> list[dict[str, Any]]:
    """Resolve ordered fallback rows unless cross-model fallback is disabled."""
    return await resolve_fallback_llm_rows(
        exclude_vendor=exclude_vendor,
        exclude_name=exclude_name,
        node_name=node_name,
        enabled=not disable_cross_model_fallback,
        disable_reason=(
            "because Gemini-native library tools are enabled"
            if disable_cross_model_fallback
            else ""
        ),
    )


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
