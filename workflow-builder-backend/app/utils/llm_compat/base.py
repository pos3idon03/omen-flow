"""What every model has in common when it is called, and what a vendor may do differently."""

import os
import re
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.messages import AIMessage
from langchain_litellm import ChatLiteLLM

from app.utils.llm_compat.image_models import is_images_api_model
from app.utils.model_calls import CallCounter

# Of one request: of each read while a reply streams, of the whole reply otherwise. An agent's call also has a limit
# of idle time (``invoke``).
TIMEOUT_SECONDS = int(os.getenv("LLM_TIMEOUT_SECONDS", "300"))
LOCATION = re.compile(r"[a-z][a-z0-9-]+")  # of a cloud, such as europe-west1

# They repeat what the reply already says elsewhere, or are not for a reader.
_NOT_TEXT = frozenset({"thinking", "redacted_thinking", "reasoning", "tool_use", "tool_call", "function_call"})

# What can be wrong with the tool calls of a reply.
ToolCallProblem = Literal["malformed call", "unknown tool"]
MALFORMED_CALL: ToolCallProblem = "malformed call"
UNKNOWN_TOOL: ToolCallProblem = "unknown tool"


class VendorAdapter:
    """How to talk to a model. These defaults suit any vendor; a subclass changes only what its vendor needs.

    No method changes the messages it is given: another model may have to get them too.
    """

    asks_at_a_location = False  # what is entered as its address is a ``LOCATION``, and never an address of the web
    answers_decisions = False  # it has the System One API of TypeSafe, which answers typed questions, and cannot chat
    # For a vendor that also has chat models: who hosts that API for its models of type ``decision``, and the variable
    # with the key of this server for it.
    decisions_host: str | None = None
    decisions_key_variable = ""
    lists_media_models = False  # its public lists say what its image and video models offer (``openrouter_media``)

    def build_chat_model(
        self, model: str, *, temperature: float, api_key: str | None = None, api_base: str | None = None,
        max_tokens: int | None = None, model_kwargs: dict[str, Any] | None = None,
    ) -> Any:
        """The chat model of this LiteLLM name. ``llm_provider`` has checked the key and the address, and adds the guard."""
        connection = {key: value for key, value in (("api_key", api_key), ("api_base", api_base)) if value}
        extra = {**(model_kwargs or {}), **({"api_key": api_key} if api_key else {})}
        return ChatLiteLLM(
            model=model, temperature=temperature, max_tokens=max_tokens, request_timeout=TIMEOUT_SECONDS, max_retries=3,
            model_kwargs=extra, callbacks=[CallCounter(model)], **connection,
        )

    def bind_tools(self, llm: Any, tools: list[Any], *, must_call: bool = False) -> Any:
        """This model with these tools. With ``must_call`` it has to call one of them."""
        if not tools:
            return llm
        # The libraries of LangChain translate this word for each vendor.
        return llm.bind_tools(tools, tool_choice="any") if must_call else llm.bind_tools(tools)

    def litellm_model(self, model: str, api_key: str | None) -> str:
        """The name of this model for a call of LiteLLM with this key."""
        return model

    def draws_over_images_api(self, name: str, api_base: str | None) -> bool:
        """Whether this model draws at ``/v1/images/generations``, as at OpenAI.

        Only a server that somebody names can have the same way to draw. Without an address the key would go to OpenAI.
        """
        return bool(api_base) and is_images_api_model(name)

    def prepare_messages(self, messages: list[Any], tool_names: Collection[str] | None = None) -> list[Any]:
        """These messages as the vendor takes them. ``tool_names`` are the tools of the call, ``None`` when not known."""
        return [self.normalize_reply(m) if isinstance(m, AIMessage) else m for m in messages]

    def normalize_reply(self, reply: AIMessage) -> AIMessage:
        """This reply with its text as one string, and its images in ``additional_kwargs["images"]``.

        Thinking in the content is left out. What a vendor wants back of it in a tool loop, such as the signed
        ``thinking_blocks`` of Anthropic and the ``reasoning_items`` of OpenAI, is in ``additional_kwargs`` and stays.
        """
        if not isinstance(reply.content, list):
            return reply
        texts: list[str] = []
        images: list[dict[str, Any]] = []
        for part in reply.content:
            if isinstance(part, str):
                texts.append(part)
            elif part.get("type") in _NOT_TEXT:
                continue
            elif part.get("type") == "image_url":
                images.append(part)
            else:
                texts.append((part["text"] or "") if "text" in part else str(part))
        changes: dict[str, Any] = {"content": "".join(texts)}
        if images:
            extra = reply.additional_kwargs
            changes["additional_kwargs"] = {**extra, "images": [*(extra.get("images") or []), *images]}
        return reply.model_copy(update=changes)

    def tool_call_problem(self, reply: AIMessage) -> ToolCallProblem | None:
        """What the reply itself says is wrong with its tool calls. It does not know which tools there are."""
        return MALFORMED_CALL if reply.invalid_tool_calls and not reply.tool_calls else None

    def reply_in_error(self, exc: Exception) -> AIMessage | None:
        """The reply that this error stands for, when a library raises for a reply of the model."""
        return None


@dataclass(frozen=True)
class FallbackModel:
    """A model to ask when another one fails. It is built only then, with its tools bound."""

    llm_config: dict[str, Any] = field(repr=False)  # says which vendor it is; holds the key
    build: Callable[[], Awaitable[Any]] = field(repr=False)  # holds it too


class Fallbacks(list[FallbackModel]):
    """The models to ask in the place of the main one, in this order, for one run of an agent.

    The main model has several bindings in a run, so what is known of it is kept here: after it was silent once, the one
    of these that answered is asked first.
    """

    main_was_silent = False
    answered = 0  # which of them did last


class MalformedFunctionCallError(RuntimeError):
    """A model kept making tool calls that cannot be read. Another model often can, so the fallbacks are tried."""
