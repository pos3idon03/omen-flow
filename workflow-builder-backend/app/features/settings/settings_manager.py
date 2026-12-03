"""Business logic for system-wide settings.

Provides helpers for reading/writing global LLM and embedding preferences
and the SOUL description, plus resolution functions that walk the
priority chains (primary -> secondary -> tertiary for LLMs,
primary -> secondary for embeddings).
"""

from __future__ import annotations

from typing import Any, Optional

from app.dal import llm_dal
from app.dal import settings_dal
from app.utils.config import get_llm_config
from app.utils.logger import get_logger

logger = get_logger(__name__)

NON_CHAT_TYPES = frozenset({"embedding", "image_generation", "ocr", "audio"})


def _is_chat_compatible(row: dict[str, Any]) -> bool:
    """Return True when the LLM config row can be used for chat completions."""
    return (row.get("type") or "read_only") not in NON_CHAT_TYPES

_PRIORITY_FIELDS = [
    "primary_llm_config_id",
    "secondary_llm_config_id",
    "tertiary_llm_config_id",
]

_EMBEDDING_PRIORITY_FIELDS = [
    "primary_embedding_config_id",
    "secondary_embedding_config_id",
]

_OCR_PRIORITY_FIELDS = [
    "primary_ocr_llm_config_id",
    "secondary_ocr_llm_config_id",
]

OCR_COMPATIBLE_TYPES = frozenset({"ocr", "vision"})


async def get_system_settings() -> Optional[dict[str, Any]]:
    """Return the current system settings row (may be None)."""
    return await settings_dal.get_settings()


async def update_system_settings(data: dict[str, Any]) -> dict[str, Any]:
    """Create or update system settings and return the persisted row.

    Validates that any LLM config IDs assigned to system LLM slots
    (primary/secondary/tertiary) reference chat-compatible models, and
    that OCR slots reference OCR-capable models.
    """
    await _validate_llm_slot_types(data)
    await _validate_ocr_slot_types(data)
    return await settings_dal.upsert_settings(data)


async def _validate_llm_slot_types(data: dict[str, Any]) -> None:
    """Raise if a system LLM slot points to a non-chat model."""
    from app.utils.errors import WorkflowBuilderError

    for field in _PRIORITY_FIELDS:
        config_id = data.get(field)
        if not config_id:
            continue
        row = await llm_dal.get_llm_config(str(config_id))
        if not row:
            continue
        if not _is_chat_compatible(row):
            model_type = row.get("type", "unknown")
            model_name = row.get("name", config_id)
            raise WorkflowBuilderError(
                f"Cannot assign '{model_name}' (type: {model_type}) as a system LLM. "
                f"System LLM slots only accept chat-compatible models. "
                f"Models of type {', '.join(sorted(NON_CHAT_TYPES))} cannot be used "
                f"for chat completions.",
                status_code=400,
            )


async def _validate_ocr_slot_types(data: dict[str, Any]) -> None:
    """Raise if an OCR LLM slot points to a model that is not OCR-capable."""
    from app.utils.errors import WorkflowBuilderError

    for field in _OCR_PRIORITY_FIELDS:
        config_id = data.get(field)
        if not config_id:
            continue
        row = await llm_dal.get_llm_config(str(config_id))
        if not row:
            continue
        model_type = (row.get("type") or "").strip().lower()
        if model_type != "ocr":
            model_name = row.get("name", config_id)
            raise WorkflowBuilderError(
                f"Cannot assign '{model_name}' (type: {model_type or 'unknown'}) "
                f"as a system OCR LLM. System OCR LLM slots only accept models "
                f"with type 'ocr'.",
                status_code=400,
            )


async def get_system_llm_config(
    priority: str = "primary",
) -> dict[str, Any]:
    """Resolve the system LLM configuration for non-workflow services.

    Walks the priority chain starting from *priority* (primary, secondary,
    or tertiary).  Falls back to the next level when the current one is
    not configured, and ultimately falls back to ``get_llm_config()``
    (environment variables).

    Returns a DB row suitable for ``init_chat_llm_from_db()``.
    """
    settings = await settings_dal.get_settings()
    if not settings:
        logger.info("No system settings row; using env-based LLM config")
        return _env_fallback_row()

    start_idx = 0
    for idx, field in enumerate(_PRIORITY_FIELDS):
        if field.startswith(priority):
            start_idx = idx
            break

    for field in _PRIORITY_FIELDS[start_idx:]:
        config_id = settings.get(field)
        if not config_id:
            continue
        row = await llm_dal.get_llm_config(str(config_id))
        if not row:
            continue
        if not _is_chat_compatible(row):
            logger.warning(
                "System LLM %s (config %s) has type '%s' which is not "
                "chat-compatible; skipping to next priority",
                field, config_id, row.get("type"),
            )
            continue
        logger.info("System LLM resolved via %s -> config %s", field, config_id)
        return row

    logger.info("No system LLM configs set; using env-based LLM config")
    return _env_fallback_row()


async def get_system_embedding_config(
    priority: str = "primary",
) -> Optional[dict[str, Any]]:
    """Resolve the system embedding configuration.

    Walks ``primary_embedding_config_id`` -> ``secondary_embedding_config_id``
    starting from *priority*.  Returns ``None`` when nothing is configured.
    """
    settings = await settings_dal.get_settings()
    if not settings:
        return None

    start_idx = 0
    for idx, field in enumerate(_EMBEDDING_PRIORITY_FIELDS):
        if field.startswith(priority):
            start_idx = idx
            break

    for field in _EMBEDDING_PRIORITY_FIELDS[start_idx:]:
        config_id = settings.get(field)
        if not config_id:
            continue
        row = await llm_dal.get_llm_config(str(config_id))
        if row:
            logger.info("System embedding resolved via %s -> config %s", field, config_id)
            return row

    return None


async def get_system_embedding_model_string(
    priority: str = "primary",
) -> Optional[str]:
    """Resolve the system embedding model as a litellm-compatible string.

    Returns ``None`` when no embedding model is configured at the system
    level.
    """
    try:
        row = await get_system_embedding_config(priority)
        if row:
            model = _model_string_from_row(row)
            if model:
                return model
    except Exception as exc:
        logger.warning("Failed to resolve system embedding model string: %s", exc)
    return None


async def get_system_ocr_llm_config(
    priority: str = "primary",
) -> Optional[dict[str, Any]]:
    """Resolve the system OCR LLM configuration.

    Walks ``primary_ocr_llm_config_id`` -> ``secondary_ocr_llm_config_id``
    starting from *priority*.  Returns ``None`` when nothing is configured.
    """
    settings = await settings_dal.get_settings()
    if not settings:
        return None

    start_idx = 0
    for idx, field in enumerate(_OCR_PRIORITY_FIELDS):
        if field.startswith(priority):
            start_idx = idx
            break

    for field in _OCR_PRIORITY_FIELDS[start_idx:]:
        config_id = settings.get(field)
        if not config_id:
            continue
        row = await llm_dal.get_llm_config(str(config_id))
        if row:
            logger.info("System OCR LLM resolved via %s -> config %s", field, config_id)
            return row

    return None


async def get_fallback_llm_configs(
    exclude_vendor: str = "",
    exclude_name: str = "",
) -> list[dict[str, Any]]:
    """Return an ordered list of system LLM configs for model fallback.

    Walks primary -> secondary -> tertiary from ``system_settings`` and
    returns all resolved config rows **except** the one matching
    (*exclude_vendor*, *exclude_name*), which is typically the agent's
    currently-configured model.

    Returns an empty list when no settings exist or no fallback models
    are configured.  Failures are swallowed so callers degrade gracefully.
    """
    try:
        settings = await settings_dal.get_settings()
    except Exception as exc:
        logger.warning("Failed to load system settings for fallback: %s", exc)
        return []

    if not settings:
        return []

    exclude_vendor_lower = (exclude_vendor or "").strip().lower()
    exclude_name_lower = (exclude_name or "").strip().lower()

    rows: list[dict[str, Any]] = []
    for field in _PRIORITY_FIELDS:
        config_id = settings.get(field)
        if not config_id:
            continue
        try:
            row = await llm_dal.get_llm_config(str(config_id))
        except Exception as exc:
            logger.warning("Failed to load fallback LLM config %s: %s", config_id, exc)
            continue
        if not row:
            continue
        if not _is_chat_compatible(row):
            logger.warning(
                "Fallback LLM config %s has type '%s' which is not "
                "chat-compatible; excluding from fallback chain",
                config_id, row.get("type"),
            )
            continue
        row_vendor = (row.get("vendor_name") or "").strip().lower()
        row_name = (row.get("name") or "").strip().lower()
        if row_vendor == exclude_vendor_lower and row_name == exclude_name_lower:
            continue
        rows.append(row)

    return rows


_SOUL_FIELDS = [
    "soul_north_star",
    "soul_entity_profile",
    "soul_voice_tone_style",
    "soul_operational_logic",
    "soul_cultural_values",
]

_SOUL_HEADINGS = {
    "soul_north_star": "North Star (Vision & Mission)",
    "soul_entity_profile": "Entity Profile",
    "soul_voice_tone_style": "Voice, Tone, and Style",
    "soul_operational_logic": "Operational Logic & Workflows",
    "soul_cultural_values": "Cultural Context & Values",
}


async def get_soul_description() -> Optional[str]:
    """Return the full SOUL description assembled from individual fields."""
    settings = await settings_dal.get_settings()
    if not settings:
        return None

    sections: list[str] = []
    for idx, field in enumerate(_SOUL_FIELDS, start=1):
        content = settings.get(field)
        if content:
            heading = _SOUL_HEADINGS[field]
            sections.append(f"## {idx}. {heading}\n{content}")

    return "\n\n".join(sections) if sections else None


def _model_string_from_row(row: dict[str, Any]) -> str:
    """Build a ``vendor/name`` model string from a DB config row."""
    vendor = (row.get("vendor_name") or "").strip().lower()
    name = (row.get("name") or "").strip()
    if vendor and name.lower().startswith(f"{vendor}/"):
        return f"{vendor}/{name.split('/', 1)[1]}"
    return f"{vendor}/{name}" if vendor else name


def _litellm_completion_model_from_chat_row(row: dict[str, Any]) -> str:
    """Model id for ``litellm.acompletion`` from a chat LLM config row.

    Matches ``llm_provider._build_vertex_rest_llm``: a stored API key with
    vendor ``vertex_ai`` means Google AI Studio (Generative Language API),
    which LiteLLM exposes as ``gemini/<model>`` with ``api_key``.  Without a
    key, ``vertex_ai/<model>`` requires Application Default Credentials.
    """
    model = _model_string_from_row(row)
    vendor = (row.get("vendor_name") or "").strip().lower()
    if (
        vendor == "vertex_ai"
        and row.get("api_key")
        and model.lower().startswith("vertex_ai/")
    ):
        return "gemini/" + model.split("/", 1)[1]
    return model


async def get_system_llm_model_string(priority: str = "primary") -> str:
    """Resolve the system LLM model as a litellm-compatible model string.

    Used by services that call ``litellm.acompletion`` directly (judges,
    semantic router, etc.) and need a ``vendor/model-name`` string rather
    than a full DB row.  ``vertex_ai`` plus ``api_key`` resolves to
    ``gemini/…`` (see ``_litellm_completion_model_from_chat_row``).

    Falls back to ``get_llm_config()["model"]`` when no DB setting is
    configured.
    """
    try:
        row = await get_system_llm_config(priority)
        model = _litellm_completion_model_from_chat_row(row)
        if model:
            return model
    except Exception as exc:
        logger.warning(
            "Failed to resolve system LLM model string: %s", exc,
        )
    return get_llm_config()["model"]


async def get_ordered_system_llm_model_strings() -> list[dict[str, Any]]:
    """Return all configured system LLM tiers as an ordered list.

    Each entry contains ``model`` (litellm string) and ``api_key``
    (if present).  Used by judges to iterate primary -> secondary ->
    tertiary without duplicating the resolution logic.

    For ``vertex_ai`` rows with an ``api_key``, ``model`` uses the
    ``gemini/`` prefix so ``litellm.acompletion`` authenticates like
    ``llm_provider._build_vertex_rest_llm``; without a key, ``vertex_ai/``
    requires ADC.

    Falls back to ``get_llm_config()["model"]`` when no DB settings exist.
    """
    try:
        settings = await settings_dal.get_settings()
    except Exception as exc:
        logger.warning("Failed to load system settings for model list: %s", exc)
        return [{"model": get_llm_config()["model"]}]

    if not settings:
        return [{"model": get_llm_config()["model"]}]

    entries: list[dict[str, Any]] = []
    for field in _PRIORITY_FIELDS:
        config_id = settings.get(field)
        if not config_id:
            continue
        try:
            row = await llm_dal.get_llm_config(str(config_id))
        except Exception:
            continue
        if not row:
            continue
        if not _is_chat_compatible(row):
            continue
        model = _litellm_completion_model_from_chat_row(row)
        if not model:
            continue
        entry: dict[str, Any] = {"model": model}
        if row.get("api_key"):
            entry["api_key"] = row["api_key"]
        entries.append(entry)

    if not entries:
        return [{"model": get_llm_config()["model"]}]
    return entries


def _env_fallback_row() -> dict[str, Any]:
    """Build a pseudo DB-row from env config so callers can use
    ``init_chat_llm_from_db()`` uniformly."""
    cfg = get_llm_config()
    model_str = cfg["model"]
    parts = model_str.split("/", 1)
    vendor = parts[0] if len(parts) == 2 else ""
    name = parts[1] if len(parts) == 2 else model_str
    row: dict[str, Any] = {
        "vendor_name": vendor,
        "name": name,
        "temperature": cfg.get("temperature", 0.0),
        "max_tokens": cfg.get("model_kwargs", {}).get("max_tokens", 16384),
    }
    if cfg.get("api_base"):
        row["base_url"] = cfg["api_base"]
    return row
