"""Centralised model resolution for the RAG pipeline.

Every RAG stage calls one of these helpers to turn an *optional* store-level
model string into a concrete litellm model identifier.  The fallback chain
is:

    store config value  ->  system settings (primary -> secondary -> …)

If nothing is configured anywhere a ``ConfigurationError`` is raised so
the caller gets a clear signal rather than silently using a hardcoded
default.

Model strings are always normalised to ``vendor/name`` format via
:func:`ensure_vendor_prefix` so that LiteLLM receives a valid provider
identifier.
"""

from __future__ import annotations

from typing import Optional

from app.features.settings.settings_manager import (
    get_system_llm_model_string,
    get_system_embedding_model_string,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)


class ConfigurationError(Exception):
    """Raised when no model can be resolved from store or system config."""


async def ensure_vendor_prefix(model_string: str) -> str:
    """Guarantee *model_string* has a ``vendor/`` prefix.

    If the string already contains a ``/`` it is returned as-is.
    Otherwise the model is looked up in ``llm_configs`` by name and the
    stored ``vendor_name`` is prepended.  When no DB match is found the
    original string is returned unchanged (LiteLLM will raise its own
    error if the provider is truly missing).
    """
    if "/" in model_string:
        return model_string

    from app.dal import llm_dal

    row = await llm_dal.get_llm_config_by_name(model_string)
    if row:
        vendor = (row.get("vendor_name") or "").strip().lower()
        if vendor:
            resolved = f"{vendor}/{model_string}"
            logger.info(
                "ensure_vendor_prefix: '%s' -> '%s' (from llm_configs)",
                model_string,
                resolved,
            )
            return resolved

    logger.warning(
        "ensure_vendor_prefix: no vendor found for '%s'; passing as-is",
        model_string,
    )
    return model_string


async def resolve_rag_llm_model(store_model: str | None) -> str:
    """Return *store_model* if set, otherwise the system primary LLM.

    Falls through primary -> secondary -> tertiary system LLM settings.
    Raises :class:`ConfigurationError` when nothing is configured.
    """
    if store_model:
        return await ensure_vendor_prefix(store_model)

    for priority in ("primary", "secondary", "tertiary"):
        try:
            resolved = await get_system_llm_model_string(priority)
            if resolved:
                logger.info("RAG LLM resolved via system %s: %s", priority, resolved)
                return await ensure_vendor_prefix(resolved)
        except Exception as exc:
            logger.warning("System LLM resolution (%s) failed: %s", priority, type(exc).__name__)

    raise ConfigurationError(
        "No LLM model configured. Set a model on the RAG store or "
        "configure a system LLM in Settings."
    )


async def resolve_rag_embedding_model(store_model: str | None) -> str:
    """Return *store_model* if set, otherwise the system primary embedding.

    Falls through primary -> secondary system embedding settings.
    Raises :class:`ConfigurationError` when nothing is configured.
    """
    if store_model:
        return await ensure_vendor_prefix(store_model)

    for priority in ("primary", "secondary"):
        try:
            resolved = await get_system_embedding_model_string(priority)
            if resolved:
                logger.info("RAG embedding resolved via system %s: %s", priority, resolved)
                return await ensure_vendor_prefix(resolved)
        except Exception as exc:
            logger.warning("System embedding resolution (%s) failed: %s", priority, type(exc).__name__)

    raise ConfigurationError(
        "No embedding model configured. Set an embedding model on the "
        "RAG store or configure a system embedding model in Settings."
    )
