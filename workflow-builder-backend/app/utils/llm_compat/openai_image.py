"""Chat-model-compatible wrapper for OpenAI image generation models.

OpenAI image models (``gpt-image-*``, ``dall-e-*``) use the dedicated
``/v1/images/generations`` endpoint rather than ``/chat/completions``.
This module provides ``OpenAIImageChatWrapper`` which exposes an
``ainvoke(messages) -> AIMessage`` interface identical to LangChain chat
models, but internally routes through ``litellm.aimage_generation()``.

The returned ``AIMessage`` carries image data in
``additional_kwargs["images"]`` using the same block format that
``extract_and_upload_images()`` already handles, so the rest of the
agent pipeline (upload, signed-URL injection, nudge retries) works
without modification.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.utils.errors import IMAGE_LATE, IMAGE_REFUSED, ImageNotMadeError
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.model_calls import count_call
from app.utils.model_errors import SENTENCES, is_filtered, name_for_logs, sentence_about

logger = get_logger(__name__)

_IMAGE_GEN_TIMEOUT = 120

_OPENAI_PROVIDER_PREFIX = "openai/"

DRAW_NOW = "Draw this now:\n"  # before the request, in a prompt that also says other things


def _ensure_provider_prefix(model: str) -> str:
    """Ensure the model string has the ``openai/`` prefix required by LiteLLM."""
    if "/" in model:
        return model
    return f"{_OPENAI_PROVIDER_PREFIX}{model}"


class OpenAIImageChatWrapper:
    """Drop-in replacement for ``ChatLiteLLM`` that routes to the Images API.

    Supports ``ainvoke``, ``bind_tools``, and ``bind`` so it can be used
    anywhere the agent pipeline expects a LangChain-style chat model.
    """

    only_draws = True

    def __init__(
        self,
        model: str,
        *,
        api_key: str | None = None,
        api_base: str | None = None,
        quality: str | None = None,
    ) -> None:
        self.model = _ensure_provider_prefix(model)
        self.api_key = api_key
        self.api_base = api_base
        self.quality = quality

    def bind_tools(self, tools: Any, **kwargs: Any) -> "OpenAIImageChatWrapper":
        return self

    def bind(self, **kwargs: Any) -> "OpenAIImageChatWrapper":
        return self

    async def ainvoke(
        self, messages: list[Any], **kwargs: Any
    ) -> AIMessage:
        from litellm import BadRequestError, Timeout, aimage_generation

        prompt = image_prompt(messages)
        logger.info(
            "OpenAIImageChatWrapper: generating image with model=%s, prompt of %d chars",
            self.model, len(prompt),
        )

        gen_kwargs: dict[str, Any] = {
            "model": self.model,
            "prompt": prompt,
            "n": 1,
            "size": "1024x1024",
            "max_retries": 0,  # after a timeout the first image may be paid already
        }
        if self.api_key:
            gen_kwargs["api_key"] = self.api_key
        if self.api_base:
            gen_kwargs["api_base"] = self.api_base

        base = self.model.lower().split("/")[-1]
        if not base.startswith("gpt-image"):
            gen_kwargs["response_format"] = "b64_json"
        elif self.quality:
            gen_kwargs["quality"] = self.quality

        began = datetime.now(UTC)
        try:
            response = await asyncio.wait_for(
                aimage_generation(**gen_kwargs),
                timeout=_IMAGE_GEN_TIMEOUT,
            )
        except (TimeoutError, Timeout):
            raise ImageNotMadeError(IMAGE_LATE) from None
        except BadRequestError as exc:
            if sentence_about(exc):
                raise
            logger.warning("OpenAI drew no image: %s", name_for_logs(exc))
            said = str(exc).lower()
            raise ImageNotMadeError(
                SENTENCES["too long"] if "string too long" in said else SENTENCES["content filter"] if is_filtered(said) else IMAGE_REFUSED
            ) from None
        reply = _image_response_to_ai_message(response, prompt)
        await count_call(reply, self.model, began)  # no callback of LangChain sees this call
        return reply


def image_prompt(messages: list[Any]) -> str:
    """What to draw: the last request of these messages, which is the task of the agent.

    Not a "SYSTEM ERROR:" that follows it, which is how an agent sends its model back. Without a request, the system message.
    """
    texts = [
        extract_text_content(m.content).removeprefix("[Supervisor Task] ").strip() for m in reversed(messages)
        if isinstance(m, HumanMessage)
    ] + [extract_text_content(m.content) for m in reversed(messages) if isinstance(m, SystemMessage)]
    return next((text for text in texts if text and not text.startswith("SYSTEM ERROR:")), "Generate an image")


def caption(prompt: str) -> str:
    """What stands beside the image: the request, without the rules and the notes before it."""
    return f"Generated image for: {prompt.rpartition(DRAW_NOW)[2][:200]}"


def _image_response_to_ai_message(response: Any, prompt: str) -> AIMessage:
    """Convert a LiteLLM ``ImageResponse`` to an ``AIMessage``.

    Places image data in ``additional_kwargs["images"]`` using the
    ``{"image_url": {"url": ...}}`` block format that
    ``_upload_image_blocks()`` in ``image_upload.py`` expects.
    """
    images: list[dict[str, Any]] = []
    for item in response.data:
        b64 = getattr(item, "b64_json", None)
        url = getattr(item, "url", None)
        if b64:
            images.append({"image_url": {"url": f"data:image/png;base64,{b64}"}})
        elif url:
            images.append({"image_url": {"url": url}})

    revised = (
        getattr(response.data[0], "revised_prompt", None)
        if response.data
        else None
    )
    text = revised or caption(prompt)

    usage = getattr(response, "usage", None)
    return AIMessage(
        content=text,
        additional_kwargs={"images": images} if images else {},
        usage_metadata={
            "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens, "total_tokens": usage.total_tokens,
        } if usage else None,
    )
