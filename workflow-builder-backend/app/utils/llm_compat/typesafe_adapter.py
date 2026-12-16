"""Jev and the other System One models of TypeSafe answer typed questions at their own API, wherever it is hosted."""

from typing import Any

from app.utils.llm_compat.base import VendorAdapter


class TypeSafeAdapter(VendorAdapter):
    """``app/features/decisions`` asks it. As a chat model it would only fail later, with a less clear error."""

    answers_decisions = True

    def build_chat_model(self, model: str, **_: Any) -> Any:
        raise ValueError(f"'{model}' answers decisions and cannot chat. Choose it as a decision model in the settings.")
