"""Vendor-aware LLM compatibility layer.

Provides normalizers and invoke strategies that handle vendor-specific
API quirks (e.g. Gemini's list-content responses, alternating-role
requirements) so node logic stays vendor-agnostic.
"""

from app.utils.llm_compat.registry import (
    detect_vendor,
    forced_tool_bind_choice,
    get_invoke_strategy,
    get_normalizer,
)
from app.utils.llm_compat.shared import extract_last_ai_text, has_tool_calls

__all__ = [
    "detect_vendor",
    "forced_tool_bind_choice",
    "get_normalizer",
    "get_invoke_strategy",
    "has_tool_calls",
    "extract_last_ai_text",
]
