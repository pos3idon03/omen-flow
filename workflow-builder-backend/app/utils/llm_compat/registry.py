"""Which vendor a model is of, and the adapter for it."""

from typing import Any

from app.utils.llm_compat.base import VendorAdapter
from app.utils.llm_compat.gemini_adapter import GeminiAdapter, VertexAdapter
from app.utils.llm_compat.openai_adapter import OpenAIAdapter, OpenRouterAdapter
from app.utils.llm_compat.typesafe_adapter import TypeSafeAdapter

_DEFAULT = VendorAdapter()
_OPENAI = OpenAIAdapter()
_VERTEX = VertexAdapter()
# Only vendors that need something special. Any other one gets the default adapter.
_ADAPTERS = {
    "": _OPENAI, "openai": _OPENAI, "openrouter": OpenRouterAdapter(),
    "gemini": GeminiAdapter(), "vertex_ai": _VERTEX, "vertex_ai_beta": _VERTEX, "typesafe": TypeSafeAdapter(),
}
# What LangChain calls a vendor, where LiteLLM has another name for it.
_LANGCHAIN = {"gemini": "google_genai", "vertex_ai": "google_vertexai"}


def detect_vendor(llm_config: dict[str, Any] | None) -> str:
    """Determine the LLM vendor from a node's ``llm_config`` dict.

    Supports both the inline frontend format
    (``{"llm": {"vendor_name": ..., "name": ...}}``) and the flat DB row
    format (``{"vendor_name": ..., "name": ...}``).

    Returns a lowercase vendor string: ``"gemini"``, ``"vertex_ai"``,
    ``"openai"``, ``"anthropic"``, ``"ollama"``, etc.  Without a vendor it
    is the one that the name begins with (``"openai/gpt-4o"``), ``"gemini"``
    for ``"gemini-..."``, and ``""`` when nothing tells it: what only Gemini
    accepts must not go to another vendor.
    """
    llm_config = llm_config or {}
    llm_ref = llm_config.get("llm")
    model = llm_ref if isinstance(llm_ref, dict) and llm_ref else llm_config

    if vendor := (model.get("vendor_name") or "").strip().lower():
        return vendor

    prefix, slash, _ = (model.get("name") or "").strip().lower().partition("/")
    if slash:
        return prefix
    return "gemini" if prefix.startswith("gemini-") else ""


def adapter_for(llm_config: dict[str, Any] | None) -> VendorAdapter:
    """The adapter for the model of this config, which is the one that is called, in any shape ``detect_vendor`` reads."""
    return _ADAPTERS.get(detect_vendor(llm_config), _DEFAULT)


def langchain_model(model: str) -> str:
    """The name for ``init_chat_model`` of LangChain of the model with this LiteLLM name."""
    vendor, slash, name = model.partition("/")
    return f"{_LANGCHAIN.get(vendor.lower(), vendor.lower())}:{name}" if slash and name else model
