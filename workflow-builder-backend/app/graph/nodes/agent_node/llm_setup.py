"""LLM construction and tool loading for agent nodes."""

import functools
from typing import Any

from app.features.llm_vendor import openrouter_media
from app.features.templates import for_media
from app.features.tools.tool_manager import (
    get_tools_and_instructions_for_node,
    flatten_tools,
)
from app.features.workflow.llm_provider import (
    check_model_address,
    guarded,
    init_chat_llm_from_db,
    key_for,
    makes_videos,
    media_options_of,
    vendor_and_name,
)
from app.features.workflow.video_jobs import OpenRouterVideoModel
from app.utils.errors import VideoModelError
from app.utils.llm_compat import adapter_for
from app.utils.llm_compat.openai_image import OpenAIImageChatWrapper
from app.utils.llm_compat.openrouter_image import OpenRouterImageModel
from app.utils.logger import get_logger

logger = get_logger(__name__)


async def build_llm(
    llm_config: dict[str, Any],
    *,
    pii_guard_config: dict[str, Any] | None = None,
    makes_media: bool = False,
    cheapest: bool = False,
) -> Any:
    """The model of a config that comes from ``model_in_use``.

    A model that only draws has ``only_draws``, and is given to nobody who would ask it twice. ``cheapest`` is for a
    sample: the least costly image that the model can make.
    """
    if not makes_media:
        return init_chat_llm_from_db(llm_config, pii_guard_config=pii_guard_config)
    name, api_base = llm_config.get("name") or "", (llm_config.get("base_url") or "").rstrip("/") or None
    # By the vendor alone: without one, OpenAI is asked to draw, whatever the name begins with.
    adapter, chosen = adapter_for({"vendor_name": llm_config.get("vendor_name")}), media_options_of(llm_config)
    if makes_videos(llm_config):
        if not adapter.lists_media_models:  # the only vendor whose way to make videos is known here
            raise VideoModelError()
        name = vendor_and_name(llm_config)[1]
        check_model_address(llm_config["vendor_name"], api_base)
        return guarded(OpenRouterVideoModel(
            name, api_key=key_for(api_base, llm_config.get("api_key")), api_base=api_base,
            config_id=str(llm_config.get("config_id") or ""),
            options=functools.partial(openrouter_media.video_options_to_send, name, chosen),
            with_image=functools.partial(openrouter_media.with_first_frame, name, chosen, for_media.image_parts),
        ), pii_guard_config)
    if adapter.lists_media_models:
        name = vendor_and_name(llm_config)[1]
        listed = (await openrouter_media.image_models()).get(name.lower())
        if not listed.writes_text if listed else llm_config.get("type") == "image_generation":
            check_model_address(llm_config["vendor_name"], api_base)
            logger.info("Agent LLM '%s' only draws: it is asked at the Images API of its vendor", name)
            return guarded(OpenRouterImageModel(
                name, api_key=key_for(api_base, llm_config.get("api_key")), api_base=api_base,
                options=functools.partial(openrouter_media.image_options, name, chosen, for_media.image_parts),
            ), pii_guard_config)
        if listed:
            openrouter_media.refuse_unknown(name, listed, chosen)
            chosen = {option.name: option.default for option in listed.options} if cheapest else chosen
        return init_chat_llm_from_db(
            llm_config, pii_guard_config=pii_guard_config, skip_type_check=True, model_kwargs=_drawn_in_chat(chosen),
        )

    openrouter_media.refuse_unknown(name, None, chosen)
    if adapter.draws_over_images_api(name, api_base):
        check_model_address(name, api_base)
        logger.info(
            "Agent LLM '%s' is an OpenAI image model — using "
            "OpenAIImageChatWrapper (Images API) instead of chat completions",
            name,
        )
        llm = OpenAIImageChatWrapper(
            model=name, api_key=key_for(api_base, llm_config.get("api_key")), api_base=api_base,
            quality="low" if cheapest else None,
        )
        return guarded(llm, pii_guard_config)
    return init_chat_llm_from_db(llm_config, pii_guard_config=pii_guard_config, skip_type_check=True)


async def with_images(messages: list[Any], llm_config: dict[str, Any]) -> list[Any]:
    """These messages for a model that draws in its chat, with the images of the agent in the last one when it is known to take them."""
    if not adapter_for({"vendor_name": llm_config.get("vendor_name")}).lists_media_models:
        return messages
    listed = (await openrouter_media.image_models()).get(vendor_and_name(llm_config)[1].lower())
    parts = await for_media.image_parts(listed.takes if listed else None)
    if not parts:
        return messages
    *before, last = messages
    content = [{"type": "text", "text": last.content}] if isinstance(last.content, str) else last.content
    return [*before, last.model_copy(update={"content": [*content, *parts]})]


def _drawn_in_chat(options: dict[str, Any]) -> dict[str, Any] | None:
    """The options as the chat of OpenRouter takes them. It has none for the format of the file, and "auto" is its default."""
    names = {"resolution": "image_size", "aspect_ratio": "aspect_ratio", "quality": "quality"}
    sent = {names[name]: value for name, value in options.items() if name in names and value != "auto"}
    return {"extra_body": {"image_config": sent}} if sent else None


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
