"""What only Gemini needs, with a key of Google AI Studio or through Vertex AI."""

import os
from collections.abc import Collection
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.utils.llm_compat.base import LOCATION, MALFORMED_CALL, TIMEOUT_SECONDS, UNKNOWN_TOOL, ToolCallProblem, VendorAdapter
from app.utils.llm_compat.shared import joined_content
from app.utils.llm_content import extract_text_content
from app.utils.logger import get_logger
from app.utils.model_calls import CallCounter
from app.utils.tool_outcome import is_unknown_tool_answer

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Monkey-patch: preserve ``images`` from LiteLLM image-generation responses.
#
# ``langchain-litellm`` (0.12 too) does not read the ``images`` key that LiteLLM
# attaches to the assistant message dict for Gemini image-generation models.
# We wrap the internal converter so that when ``images`` is present it is
# carried through in ``AIMessage.additional_kwargs["images"]``.
# ---------------------------------------------------------------------------

def _patch_convert_dict_to_message() -> None:
    """One-shot patch applied at import time."""
    try:
        import langchain_litellm.chat_models.litellm as _llm_mod
    except ImportError:
        return

    _original = getattr(_llm_mod, "_convert_dict_to_message", None)
    if _original is None or getattr(_original, "_images_patched", False):
        return

    def _patched(d: Any) -> Any:
        msg = _original(d)
        images = d.get("images") if hasattr(d, "get") else None
        if images and isinstance(msg, AIMessage):
            msg.additional_kwargs["images"] = images
        return msg

    _patched._images_patched = True  # type: ignore[attr-defined]
    _llm_mod._convert_dict_to_message = _patched
    logger.debug("Patched _convert_dict_to_message to preserve images field")


_patch_convert_dict_to_message()


_PROBLEM_OF_FINISH_REASON: dict[str, ToolCallProblem] = {
    "MALFORMED_FUNCTION_CALL": MALFORMED_CALL,
    "UNEXPECTED_TOOL_CALL": UNKNOWN_TOOL,
}


class GeminiAdapter(VendorAdapter):
    """Gemini takes only text in a reply of its own, calls of tools it is given, and user and model in turns."""

    def build_chat_model(self, model: str, **options: Any) -> Any:
        """The model of LiteLLM, which streams no reply with tools: a stream says "stop" for a malformed call."""
        return super().build_chat_model(model, **options).model_copy(update={"disable_streaming": "tool_calling"})

    def bind_tools(self, llm: Any, tools: list[Any], *, must_call: bool = False) -> Any:
        """Without the library of Google carrying out the calls itself: it cannot, and the reply then has none."""
        from google.genai.types import AutomaticFunctionCallingConfig

        bound = super().bind_tools(llm, tools, must_call=must_call)
        return bound.bind(automatic_function_calling=AutomaticFunctionCallingConfig(disable=True)) if tools else bound

    def prepare_messages(self, messages: list[Any], tool_names: Collection[str] | None = None) -> list[Any]:
        messages = with_plain_content(messages, self)
        if tool_names is not None:
            messages = without_foreign_tool_messages(messages, tool_names)
        if tool_names:
            messages = with_image_addresses(messages)
        return merged_turns(messages)

    def normalize_reply(self, reply: AIMessage) -> AIMessage:
        """Like any reply, but never empty beside a tool call, as Gemini does not take that back."""
        reply = super().normalize_reply(reply)
        return reply.model_copy(update={"content": "\u200b"}) if reply.tool_calls and not reply.content else reply

    def tool_call_problem(self, reply: AIMessage) -> ToolCallProblem | None:
        """The finish reasons tell it too. Such a reply is empty, so it would look like the end of the work."""
        finish_reason = (reply.response_metadata or {}).get("finish_reason")
        return _PROBLEM_OF_FINISH_REASON.get(finish_reason) or super().tool_call_problem(reply)

    def reply_in_error(self, exc: Exception) -> AIMessage | None:
        """LiteLLM makes a server error of a malformed call, so it would be asked for again without a word about it."""
        reason = "MALFORMED_FUNCTION_CALL"
        return AIMessage("", response_metadata={"finish_reason": reason}) if reason in str(exc) else None


_MAX_TOKENS = 16384
_THINKING_BUDGET = 8192


class VertexAdapter(GeminiAdapter):
    """Gemini through Vertex AI. With a key it is asked at Google AI Studio, as Vertex AI takes none."""

    asks_at_a_location = True

    def build_chat_model(
        self, model: str, *, temperature: float, api_key: str | None = None, api_base: str | None = None,
        max_tokens: int | None = None, model_kwargs: dict[str, Any] | None = None,
    ) -> Any:
        """The model of Google's own library, or that of LiteLLM when it cannot be built."""
        name = model.split("/", 1)[1]
        max_tokens = int(max_tokens or (model_kwargs or {}).get("max_tokens") or _MAX_TOKENS)
        location = _location(api_base)
        try:
            return _google_model(model, temperature, api_key, location, max_tokens)
        except Exception as exc:
            logger.warning("The model '%s' of Google's library failed (%s), using LiteLLM", name, type(exc).__name__)
        llm = super().build_chat_model(
            self.litellm_model(model, api_key), temperature=temperature, api_key=api_key, max_tokens=max_tokens,
            model_kwargs=None if api_key else {"vertex_location": location},
        )
        return llm.model_copy(update={"callbacks": [CallCounter(model)]})  # its price is saved under Vertex AI

    def litellm_model(self, model: str, api_key: str | None) -> str:
        return f"gemini/{model.split('/', 1)[1]}" if api_key and "/" in model else model


def _location(entered: str | None) -> str:
    """Where Vertex AI is asked. All models are at ``global``, and some, such as those that make images, only there."""
    entered = (entered or "").strip()
    return entered if LOCATION.fullmatch(entered) else os.environ.get("VERTEXAI_LOCATION", "global")


def _google_model(model: str, temperature: float, api_key: str | None, location: str, max_tokens: int) -> Any:
    from langchain_google_genai import ChatGoogleGenerativeAI

    name = model.split("/", 1)[1]
    settings: dict[str, Any] = {"google_api_key": api_key}
    if not api_key:
        project = os.environ.get("VERTEXAI_PROJECT")
        settings = {"vertexai": True} | ({"project": project} if project else {}) | ({"location": location} if location else {})
    if _thinks(name):
        settings["thinking_budget"] = _THINKING_BUDGET
        max_tokens = max(max_tokens, _MAX_TOKENS)
    return ChatGoogleGenerativeAI(
        model=name, temperature=temperature, max_tokens=max_tokens, timeout=TIMEOUT_SECONDS,
        callbacks=[CallCounter(model)], **settings,
    )


def _thinks(name: str) -> bool:
    """Those that make images have the same beginning, and refuse a budget for thinking."""
    name = name.lower()
    return not name.endswith("-image") and ("gemini-2.5" in name or "thinking" in name)


def _has_image(content: Any) -> bool:
    return isinstance(content, list) and any(isinstance(part, dict) and part.get("type") == "image_url" for part in content)


def with_plain_content(messages: list[Any], adapter: VendorAdapter) -> list[Any]:
    """These messages with text as their content. Only those of the user may hold an image."""
    plain: list[Any] = []
    for msg in messages:
        if isinstance(msg, AIMessage):
            msg = adapter.normalize_reply(msg)
        elif isinstance(getattr(msg, "content", None), list) and not (isinstance(msg, HumanMessage) and _has_image(msg.content)):
            texts = [part if isinstance(part, str) else part.get("text") or "" for part in msg.content]
            msg = msg.model_copy(update={"content": "".join(texts)})
        plain.append(msg)
    return plain


def with_image_addresses(messages: list[Any]) -> list[Any]:
    """These messages with the address of each image in the text, where a tool that takes one can be given it.

    With images beside tools, Gemini often makes no valid tool call. The guard for personal data knows this text.
    """
    flat: list[Any] = []
    for msg in messages:
        if isinstance(msg, HumanMessage) and _has_image(msg.content):
            texts: list[str] = []
            for part in msg.content:
                if isinstance(part, str):
                    texts.append(part)
                elif part.get("type") == "text":
                    texts.append(part.get("text", ""))
                elif part.get("type") == "image_url":
                    url = (part.get("image_url") or {}).get("url", "")
                    texts.append(f"\n[Attached image URL: {url}]" if url else "")
                else:
                    texts.append(str(part))
            msg = msg.model_copy(update={"content": "\n".join(filter(None, texts))})
        flat.append(msg)
    return flat


def without_foreign_tool_messages(messages: list[Any], known_tool_names: Collection[str]) -> list[Any]:
    """These messages without the calls and results of tools that this agent does not have.

    Gemini requires a declaration for every call in the conversation. What the app has told this agent about a tool that
    does not exist becomes a message of the user, after the results beside it: else the agent would call it again and again.
    No answer of a tool does, as it must not have the weight of the user's word.
    """
    told: list[Any] = []
    foreign_call_ids: set[str] = set()
    filtered: list[Any] = []
    for msg in messages:
        if told and not isinstance(msg, ToolMessage):
            filtered += told
            told = []
        if isinstance(msg, AIMessage) and msg.tool_calls:
            own = [call for call in msg.tool_calls if call["name"] in known_tool_names]
            foreign_call_ids.update(call["id"] or "" for call in msg.tool_calls if call["name"] not in known_tool_names)
            if own:
                filtered.append(msg.model_copy(update={"tool_calls": own, "content": msg.content or "\u200b"}))
            elif known_tool_names and str(msg.content).strip(" \n\u200b"):
                # The calls are also there as the vendor sent them, and would be sent again.
                extra = {key: value for key, value in msg.additional_kwargs.items() if key not in ("tool_calls", "function_call")}
                filtered.append(msg.model_copy(update={"tool_calls": [], "additional_kwargs": extra}))
            continue
        if isinstance(msg, ToolMessage) and (
            not known_tool_names or msg.tool_call_id in foreign_call_ids or msg.name and msg.name not in known_tool_names
        ):
            if is_unknown_tool_answer(msg):
                told.append(HumanMessage(content=msg.content))
            continue
        filtered.append(msg)
    return filtered + told


def merged_turns(messages: list[Any]) -> list[Any]:
    """These messages with neighbours of the same role as one, as Gemini wants user and model in turns.

    A message with tool calls stays alone, so that its results still follow it.
    """
    if not messages:
        return messages

    merged: list = []
    for msg in messages:
        if not merged:
            merged.append(msg)
            continue

        prev = merged[-1]

        if isinstance(msg, HumanMessage) and isinstance(prev, HumanMessage):
            merged[-1] = prev.model_copy(update={"content": joined_content(prev.content, msg.content)})
            continue

        if (
            isinstance(msg, AIMessage)
            and isinstance(prev, AIMessage)
            and not getattr(msg, "tool_calls", None)
            and not getattr(prev, "tool_calls", None)
        ):
            prev_text = extract_text_content(prev.content)
            msg_text = extract_text_content(msg.content)
            merged[-1] = prev.model_copy(update={"content": f"{prev_text}\n\n{msg_text}"})
            continue

        merged.append(msg)

    return merged
