"""Vendor detection and handler factory for LLM compatibility."""

from typing import Any, Literal

from app.utils.llm_compat.base import InvokeStrategy, MessageNormalizer
from app.utils.llm_compat.default import DefaultInvokeStrategy, DefaultNormalizer
from app.utils.llm_compat.gemini import GeminiInvokeStrategy, GeminiNormalizer

_GEMINI_VENDORS = {"gemini", "vertex_ai"}

_normalizer_cache: dict[str, MessageNormalizer] = {}
_invoker_cache: dict[str, InvokeStrategy] = {}


def _is_gemini_vendor(vendor: str) -> bool:
    return vendor in _GEMINI_VENDORS


def forced_tool_bind_choice(vendor: str) -> Literal["any", "required"]:
    """``bind_tools(..., tool_choice=...)`` when the model must invoke a tool.

    OpenAI-compatible stacks accept ``tool_choice=\"required\"``. LangChain's
    Vertex/Gemini stack maps unknown string values to a single allowed function
    name, so ``\"required\"`` is sent as ``allowed_function_names=[\"required\"]``
    and the API rejects the request. Gemini uses ``\"any\"`` (ANY mode) for the
    same intent.
    """
    if _is_gemini_vendor(vendor.lower()):
        return "any"
    return "required"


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


def get_normalizer(vendor: str) -> MessageNormalizer:
    """Return a cached normalizer instance for *vendor*."""
    vendor = vendor.lower()
    if vendor not in _normalizer_cache:
        if _is_gemini_vendor(vendor):
            _normalizer_cache[vendor] = GeminiNormalizer()
        else:
            _normalizer_cache[vendor] = DefaultNormalizer()
    return _normalizer_cache[vendor]


def get_invoke_strategy(vendor: str) -> InvokeStrategy:
    """Return a cached invoke strategy instance for *vendor*."""
    vendor = vendor.lower()
    if vendor not in _invoker_cache:
        if _is_gemini_vendor(vendor):
            _invoker_cache[vendor] = GeminiInvokeStrategy()
        else:
            _invoker_cache[vendor] = DefaultInvokeStrategy()
    return _invoker_cache[vendor]
