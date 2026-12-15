"""Everything that depends on the vendor of a model, so that the callers need not know which one it is.

``adapter_for`` gives the adapter for a model, and ``invoke_model`` asks the model, and others when it fails.
"""

from app.utils.llm_compat.base import FallbackModel, MalformedFunctionCallError, VendorAdapter
from app.utils.llm_compat.image_models import is_image_generation_model
from app.utils.llm_compat.invoke import invoke_model
from app.utils.llm_compat.registry import adapter_for, detect_vendor, langchain_model
from app.utils.llm_compat.shared import (
    extract_last_ai_text,
    has_tool_calls,
    unknown_tool_answer,
    without_thinking_marks,
)

__all__ = [
    "FallbackModel",
    "MalformedFunctionCallError",
    "VendorAdapter",
    "adapter_for",
    "detect_vendor",
    "extract_last_ai_text",
    "has_tool_calls",
    "invoke_model",
    "is_image_generation_model",
    "langchain_model",
    "unknown_tool_answer",
    "without_thinking_marks",
]
