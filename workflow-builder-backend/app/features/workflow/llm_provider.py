"""LLM abstraction: initialise chat models and test connections."""

import os
import re
import time
import uuid
from typing import Any
from urllib.parse import urlsplit

import litellm
from langchain_core.messages import HumanMessage
from langchain_litellm import ChatLiteLLM

from app.features.tracing.tracing_projects import get_llm_ping_project_name, project_scope
from app.utils.config import get_model_servers
from app.utils.errors import (
    AddressNotAllowedError,
    KeyForAnotherAddressError,
    KeyNamesAVariableError,
    LLMConnectionError,
)
from app.utils.logger import get_logger
from app.utils.url_validator import check_service_url

logger = get_logger(__name__)

from app.features.settings.settings_manager import NON_CHAT_TYPES

_VERTEX_VENDORS = {"vertex_ai", "vertex_ai_beta"}

# LiteLLM sends these a credential of this server, even when it is given a key. Where whoever runs the app sets the address.
_ADDRESS_OF_THE_SERVER = {
    "databricks": "DATABRICKS_API_BASE", "databricks_agent": "DATABRICKS_API_BASE", "gigachat": "GIGACHAT_API_BASE",
    "watsonx": "WATSONX_API_BASE", "watsonx_text": "WATSONX_API_BASE",
}


def _is_vertex_model(model_string: str) -> bool:
    """Return True when the LiteLLM model string targets Vertex AI."""
    return model_string.lower().startswith("vertex_ai/")


def _extract_vendor(data: dict[str, Any]) -> str:
    """Extract a normalised vendor name from a config dict."""
    llm_ref = data.get("llm", {})
    if isinstance(llm_ref, dict) and llm_ref:
        return (llm_ref.get("vendor_name") or "").strip().lower()
    return (data.get("vendor_name") or "").strip().lower()


def _is_vertex_config(llm_config: dict[str, Any]) -> bool:
    """Check if a config dict is for Vertex AI (by vendor or model string)."""
    if _extract_vendor(llm_config) in _VERTEX_VENDORS:
        return True
    return _is_vertex_model(_extract_model_string(llm_config))


_GCP_LOCATION_RE = re.compile(r"^[a-z][a-z0-9-]+$")


def _resolve_vertex_location(llm_config: dict[str, Any]) -> str:
    """Determine the Vertex AI location for a model request.

    Defaults to the ``global`` endpoint which supports all Vertex AI models
    and provides higher availability than regional endpoints.  Some models
    (e.g. ``gemini-3-pro-image-preview``) are *only* available at the
    ``global`` endpoint and return 404 from regional endpoints.

    Override order:
    1. ``base_url`` / ``api_base`` in the model config (when the value is a
       bare GCP location string like ``"us-central1"`` rather than a full URL)
    2. ``VERTEXAI_LOCATION`` environment variable
    3. ``"global"`` (default)
    """
    raw = (
        llm_config.get("api_base")
        or llm_config.get("base_url")
        or ""
    ).strip()
    if raw and _GCP_LOCATION_RE.fullmatch(raw):
        return raw
    return os.environ.get("VERTEXAI_LOCATION", "global")



def key_fits(row: dict[str, Any], vendor_name: str | None, base_url: str | None) -> bool:
    """Whether the key saved in ``row`` is for this vendor at this address.

    Whoever runs the address gets the key. Without an address it is the vendor's own.
    """
    def place(vendor: str | None, address: str | None) -> tuple[str, str]:
        return (vendor or "").strip().lower(), (address or "").strip().rstrip("/")

    return place(row.get("vendor_name"), row.get("base_url")) == place(vendor_name, base_url)


_FROM_THE_ROW = {"llm", "vendor_name", "name", "model", "model_name", "type", "base_url", "api_base", "api_key"}


def _is_uuid(value: str) -> bool:
    try:
        return bool(uuid.UUID(value))
    except ValueError:
        return False


async def resolve_llm_config(llm_config: dict[str, Any]) -> dict[str, Any]:
    """Enrich an inline LLM config with the API key from the llm_configs table.

    Agent/workflow configs store only the model reference (vendor_name + name)
    without the API key.  This function looks up the matching row in
    ``llm_configs`` so that downstream init functions receive complete
    credentials.

    1. With a ``config_id``, the model, its address and its key are those of that
       row. What was copied from it into the config may be out of date and is not used.
    2. Without one, or when that row is gone, the row is found by ``vendor_name`` +
       ``name``, and by address when one is given. ``KeyForAnotherAddressError``
       is raised when the config names another vendor or address than the one
       the saved key is for.
    """
    if not llm_config:
        return llm_config

    from app.dal import llm_dal

    config_id = str(llm_config.get("config_id") or "")
    # An error here is raised: the copied address may be an old one.
    saved = await llm_dal.get_llm_config(config_id) if _is_uuid(config_id) else None
    if saved:
        resolved = {k: v for k, v in llm_config.items() if k not in _FROM_THE_ROW}
        resolved["llm"] = {"vendor_name": saved["vendor_name"], "name": saved["name"]}
        return resolved | {k: saved[k] for k in ("type", "base_url", "api_key") if saved.get(k)}

    if llm_config.get("api_key"):
        return llm_config

    row = None
    base_url = _extract_base_url(llm_config)
    llm_ref = llm_config.get("llm", {})
    if isinstance(llm_ref, dict) and llm_ref:
        vendor = llm_ref.get("vendor_name", "")
        name = llm_ref.get("name", "")
    else:
        vendor = llm_config.get("vendor_name", "")
        name = llm_config.get("name", "")

    if vendor and name:
        try:
            rows = await llm_dal.list_llm_configs_by_model(vendor, name)
            row = next((r for r in rows if key_fits(r, vendor, base_url)), rows[0] if rows else None)
        except Exception as exc:
            logger.warning("Failed to resolve API key for %s/%s: %s", vendor, name, exc)

    if row:
        enriched = {**llm_config}
        if row.get("api_key"):
            if not key_fits(row, vendor, base_url or row.get("base_url")):
                raise KeyForAnotherAddressError()
            enriched["api_key"] = row["api_key"]
        if row.get("base_url") and not enriched.get("base_url"):
            enriched["base_url"] = row["base_url"]
        if row.get("type") and not enriched.get("type"):
            enriched["type"] = row["type"]
        return enriched

    return llm_config


def check_model_address(model: str | None, base_url: str | None) -> None:
    """Raise ``AddressNotAllowedError`` for an address in the app's own network (``check_service_url``), and for
    any that would get a credential of this server.

    ``model`` is the model string that LiteLLM gets, or the vendor alone.
    """
    address = (base_url or "").strip()
    if not address:
        return
    vendor = _vendor_of(model or "")
    if (vendor in _VERTEX_VENDORS and _GCP_LOCATION_RE.fullmatch(address)) or _is_our_model_server(address):
        return
    if vendor in _VERTEX_VENDORS:
        raise AddressNotAllowedError(
            "Vertex AI takes no web address here. Please enter a Google location, such as europe-west1, as the base "
            "URL, or leave it empty.",
        )
    # Databricks gets the credential only when the server has both of these.
    own_databricks = vendor == "databricks" and not (
        os.getenv("DATABRICKS_CLIENT_ID") and os.getenv("DATABRICKS_CLIENT_SECRET")
    )
    if vendor in _ADDRESS_OF_THE_SERVER and not own_databricks:
        raise AddressNotAllowedError(
            f"The address for {vendor} is set on the server, so it cannot be entered here. Please leave the base URL "
            f"empty. Whoever runs the app sets it as {_ADDRESS_OF_THE_SERVER[vendor]}.",
        )
    check_service_url(address)


def _vendor_of(model: str) -> str:
    """The vendor that LiteLLM asks for this model. It knows some names without one, like those of Vertex AI."""
    vendor, slash, _ = model.partition("/")
    if not slash:
        try:
            return litellm.get_llm_provider(model.strip())[1]
        except litellm.BadRequestError:  # a name that it does not know, or the vendor alone
            pass
    return vendor.strip().lower()


def _is_our_model_server(address: str) -> bool:
    return urlsplit(address)[:2] in [urlsplit(server)[:2] for server in get_model_servers()]


def check_model_key(api_key: Any) -> None:
    """Raise ``KeyNamesAVariableError`` for ``os.environ/NAME``: LiteLLM sends the value of that variable instead."""
    if str(api_key or "").strip().lower().startswith("os.environ/"):
        raise KeyNamesAVariableError()


def check_keys_of_config(llm_config: dict[str, Any]) -> None:
    """``check_model_key`` for both places in which an agent or a node can have a key."""
    for place in (llm_config, llm_config.get("llm")):
        if isinstance(place, dict):
            check_model_key(place.get("api_key"))


NO_KEY = "none"


def key_for(base_url: str | None, api_key: str | None) -> str | None:
    """The key to give to LiteLLM for a model at this address.

    LiteLLM takes one from the environment of this server when it is given none. Whoever
    runs an address that somebody entered must not get that, so it is told that there is none.
    """
    check_model_key(api_key)
    address = (base_url or "").strip()
    is_ours = "://" not in address or _is_our_model_server(address)  # none, or a location of Vertex AI
    return api_key or (None if is_ours else NO_KEY)


async def validate_model_address(config: dict[str, Any]) -> None:
    """Refuse to save an agent or a node whose model is at an address that it may not use, or not with the saved key."""
    llm_config = config.get("llm_config")
    if isinstance(llm_config, dict):
        check_keys_of_config(llm_config)
        resolved = await resolve_llm_config(llm_config)
        check_model_key(resolved.get("api_key"))
        check_model_address(_extract_model_string(resolved), _extract_base_url(resolved))


def _maybe_wrap_pii(
    llm: Any,
    pii_override: dict[str, Any] | None = None,
) -> Any:
    """Conditionally wrap an LLM with PII guardrails.

    When *pii_override* (per-workflow config from the DB) is provided it
    takes precedence over the global env-var config.
    """
    from app.features.guardrails.pii_guardrails import wrap_with_pii_guard

    if pii_override is not None:
        if not pii_override.get("enabled"):
            return llm
        return wrap_with_pii_guard(llm, pii_override)

    from app.utils.config import get_pii_guard_config

    cfg = get_pii_guard_config()
    if not cfg.get("enabled"):
        return llm
    return wrap_with_pii_guard(llm, cfg)


def init_chat_llm(
    config: dict[str, Any],
    pii_guard_config: dict[str, Any] | None = None,
) -> Any:
    """Create a chat LLM instance from a configuration dict.

    For Vertex AI models, uses ``ChatGoogleGenerativeAI`` with the Vertex
    backend as the primary path with a ``ChatLiteLLM`` REST fallback.
    All other providers use ``ChatLiteLLM`` (REST).

    Expected keys: model, temperature, and optionally model_kwargs
    (top_p, max_tokens) and api_base for self-hosted providers like Ollama.
    """
    from app.utils.config import DEFAULT_LLM_MODEL

    model = config.get("model", DEFAULT_LLM_MODEL)

    if _is_vertex_model(model):
        gemini_model = _strip_litellm_vendor_prefix(model)
        return _init_vertex_chat_llm(
            gemini_model, config, pii_guard_config=pii_guard_config,
        )

    model_kwargs = dict(config.get("model_kwargs", {}))
    kwargs: dict[str, Any] = {}

    if config.get("api_base"):
        kwargs["api_base"] = config["api_base"]
    if config.get("api_key"):
        kwargs["api_key"] = config["api_key"]
        model_kwargs["api_key"] = config["api_key"]

    llm = ChatLiteLLM(
        model=model,
        temperature=config.get("temperature", 0.0),
        timeout=_GOOGLE_NATIVE_TIMEOUT,
        max_retries=3,
        model_kwargs=model_kwargs,
        **kwargs,
    )
    return _maybe_wrap_pii(llm, pii_override=pii_guard_config)


def _extract_model_string(data: dict[str, Any]) -> str:
    """Build a LiteLLM model string from either format.

    Flat DB row:     {"vendor_name": "gemini", "name": "gemini-2.5-flash", ...}
    Inline frontend: {"llm": {"vendor_name": "gemini", "name": "gemini-2.5-flash"}, ...}
    """
    llm_ref = data.get("llm", {})
    if isinstance(llm_ref, dict) and llm_ref:
        vendor = llm_ref.get("vendor_name") or ""
        name = llm_ref.get("name") or ""
    else:
        vendor = data.get("vendor_name") or ""
        name = data.get("name") or ""
    vendor = vendor.lower()
    if vendor and name.lower().startswith(f"{vendor}/"):
        return f"{vendor}/{name.split('/', 1)[1]}"
    return f"{vendor}/{name}" if vendor else name


def _extract_base_url(data: dict[str, Any]) -> str | None:
    """Extract base_url from either a flat DB row or an inline frontend config."""
    base_url = data.get("base_url")
    if not base_url:
        llm_ref = data.get("llm")
        if isinstance(llm_ref, dict):
            base_url = llm_ref.get("base_url")
    return base_url.rstrip("/") if base_url else None


def _raise_if_non_chat(row: dict[str, Any]) -> None:
    """Raise ``ValueError`` when the config row refers to a non-chat model.

    OCR, embedding, image-generation and audio models require dedicated
    API endpoints and cannot be routed through ``/chat/completions``.
    """
    model_type = row.get("type") or ""
    if model_type in NON_CHAT_TYPES:
        name = row.get("name") or _extract_model_string(row)
        raise ValueError(
            f"Model '{name}' (type: {model_type}) is not a chat model. "
            f"Types {', '.join(sorted(NON_CHAT_TYPES))} cannot be used "
            f"for chat completions."
        )


def init_chat_llm_from_db(
    row: dict[str, Any],
    pii_guard_config: dict[str, Any] | None = None,
    *,
    skip_type_check: bool = False,
) -> Any:
    """Create a chat LLM from a DB row or an inline frontend config.

    For Vertex AI models, uses ``ChatGoogleGenerativeAI`` with the Vertex
    backend as the primary path with a ``ChatLiteLLM`` REST fallback.
    All other providers use ``ChatLiteLLM`` (REST).

    Raises ``ValueError`` if the config row refers to a non-chat model
    (OCR, embedding, image-generation, audio) unless *skip_type_check*
    is True.  Callers set *skip_type_check* when the model is a
    chat-capable image-generation variant (e.g. ``gemini-3-pro-image-preview``)
    that generates images inline within a conversation.
    """
    check_model_key(row.get("api_key"))
    if not skip_type_check:
        _raise_if_non_chat(row)
    model_string = _extract_model_string(row)
    if not model_string:
        logger.warning("Empty model string; falling back to env default")
        from app.utils.config import get_llm_config
        return init_chat_llm(get_llm_config(), pii_guard_config=pii_guard_config)

    if _is_vertex_model(model_string):
        gemini_model = _strip_litellm_vendor_prefix(model_string)
        return _init_vertex_chat_llm(
            gemini_model, row, pii_guard_config=pii_guard_config,
        )

    kwargs: dict[str, Any] = {}
    model_kwargs: dict[str, Any] = {}
    base_url = _extract_base_url(row)
    if base_url:
        check_model_address(model_string, base_url)
        kwargs["api_base"] = base_url
    if api_key := key_for(base_url, row.get("api_key")):
        kwargs["api_key"] = api_key
        model_kwargs["api_key"] = api_key

    llm = ChatLiteLLM(
        model=model_string,
        temperature=row.get("temperature", 0.0),
        max_tokens=row.get("max_tokens", 16384),
        timeout=_GOOGLE_NATIVE_TIMEOUT,
        max_retries=3,
        model_kwargs=model_kwargs or None,
        **kwargs,
    )
    return _maybe_wrap_pii(llm, pii_override=pii_guard_config)


def _strip_litellm_vendor_prefix(model_string: str) -> str:
    """Convert a LiteLLM model string to a bare Gemini model name.

    ``"gemini/gemini-2.5-flash"`` -> ``"gemini-2.5-flash"``
    """
    if "/" in model_string:
        return model_string.split("/", 1)[1]
    return model_string


def is_gemini_model(llm_config: dict[str, Any]) -> bool:
    """Return True if the configured model is a Google Gemini model.

    Matches both Google AI Studio (``gemini/``) and Vertex AI
    (``vertex_ai/``) prefixes.
    """
    model_string = _extract_model_string(llm_config)
    lower = model_string.lower()
    return (
        lower.startswith("gemini/")
        or lower.startswith("gemini-")
        or lower.startswith("vertex_ai/")
    )


_IMAGE_MODEL_PATTERNS = ("image-preview", "image-generation")
_IMAGE_MODEL_SUFFIXES = ("-image",)
_IMAGE_MODEL_PREFIXES = ("gpt-image-", "dall-e-", "dall-e", "imagen-")


def is_image_generation_model(model_name: str) -> bool:
    """Return True when the model is an image-generation variant.

    Matches Gemini image SKUs (``gemini-3-pro-image-preview``,
    ``gemini-2.5-flash-image``), OpenAI image models (``gpt-image-1``,
    ``gpt-image-2``, ``dall-e-3``), and Google Imagen models
    (``imagen-4.0-generate-001``) regardless of vendor prefix.
    """
    base = model_name.lower().split("/")[-1]
    if any(base.startswith(p) for p in _IMAGE_MODEL_PREFIXES):
        return True
    if any(base.endswith(s) for s in _IMAGE_MODEL_SUFFIXES):
        return True
    return any(p in base for p in _IMAGE_MODEL_PATTERNS)


_OPENAI_IMAGE_API_PREFIXES = ("gpt-image-", "dall-e-", "dall-e")


def is_openai_image_api_model(model_name: str) -> bool:
    """Return True for image models that require the OpenAI Images API.

    These models (``gpt-image-*``, ``dall-e-*``) cannot be called through
    ``/chat/completions`` and must use ``/v1/images/generations`` via
    ``litellm.aimage_generation()``.

    Gemini image models (which work through the chat API) return False.
    """
    base = model_name.lower().split("/")[-1]
    return any(base.startswith(p) for p in _OPENAI_IMAGE_API_PREFIXES)


def init_google_chat_llm(
    llm_config: dict[str, Any],
    pii_guard_config: dict[str, Any] | None = None,
) -> Any:
    """Create a native Google chat model from a DB-style llm_config.

    Uses ``ChatGoogleGenerativeAI`` with the Vertex backend when the
    config targets Vertex AI, and falls back to Google AI Studio otherwise.

    Used when an agent node requires Gemini-native tools (Google Search,
    Google Maps, URL Context, Code Execution).
    """
    check_model_key(llm_config.get("api_key"))
    model_string = _extract_model_string(llm_config)
    gemini_model = _strip_litellm_vendor_prefix(model_string)

    if _is_vertex_config(llm_config):
        return _init_vertex_chat_llm(
            gemini_model, llm_config, pii_guard_config=pii_guard_config,
        )

    from langchain_google_genai import ChatGoogleGenerativeAI

    kwargs: dict[str, Any] = {}
    if llm_config.get("api_key"):
        kwargs["google_api_key"] = llm_config["api_key"]

    max_tokens = llm_config.get("max_tokens", 16384)
    thinking_kw = _thinking_kwargs(gemini_model)
    if thinking_kw:
        max_tokens = max(max_tokens, _THINKING_MODEL_MAX_TOKENS)

    llm = ChatGoogleGenerativeAI(
        model=gemini_model,
        temperature=llm_config.get("temperature", 0.0),
        max_tokens=max_tokens,
        timeout=_GOOGLE_NATIVE_TIMEOUT,
        **thinking_kw,
        **kwargs,
    )
    return _maybe_wrap_pii(llm, pii_override=pii_guard_config)


def _init_vertex_chat_llm(
    model_name: str,
    llm_config: dict[str, Any],
    *,
    pii_guard_config: dict[str, Any] | None = None,
) -> Any:
    """Create a Vertex AI chat model via ``ChatGoogleGenerativeAI``.

    Tries ``ChatGoogleGenerativeAI`` with ``vertexai=True`` first.  If that
    fails (e.g. missing dependencies or credential issues), falls back to
    ``ChatLiteLLM`` with the ``vertex_ai/`` prefix (REST).
    """
    try:
        llm = _build_vertex_native_llm(model_name, llm_config)
        return _maybe_wrap_pii(llm, pii_override=pii_guard_config)
    except Exception as exc:
        logger.warning(
            "ChatGoogleGenerativeAI (Vertex) init failed for %s; "
            "falling back to ChatLiteLLM (REST): %s",
            model_name, exc,
        )

    llm = _build_vertex_rest_llm(model_name, llm_config)
    return _maybe_wrap_pii(llm, pii_override=pii_guard_config)


def _extract_max_tokens(llm_config: dict[str, Any]) -> int:
    """Extract max_tokens from either top-level or nested model_kwargs."""
    if llm_config.get("max_tokens"):
        return int(llm_config["max_tokens"])
    model_kwargs = llm_config.get("model_kwargs", {})
    if isinstance(model_kwargs, dict) and model_kwargs.get("max_tokens"):
        return int(model_kwargs["max_tokens"])
    return 16384


_DEFAULT_THINKING_BUDGET = 8192
_THINKING_MODEL_MAX_TOKENS = 16384
_GOOGLE_NATIVE_TIMEOUT = int(os.getenv("LLM_TIMEOUT_SECONDS", "300"))


_NON_THINKING_SUFFIXES = ("-image",)


def _is_thinking_model(model_name: str) -> bool:
    """Return True for Gemini models that use internal chain-of-thought.

    Excludes specialised variants (e.g. ``gemini-2.5-flash-image``) that
    share the ``gemini-2.5`` prefix but do not support thinking budgets.
    """
    lower = model_name.lower()
    base = lower.split("/")[-1]
    if any(base.endswith(suffix) for suffix in _NON_THINKING_SUFFIXES):
        return False
    return "gemini-2.5" in lower or "thinking" in lower


def _thinking_kwargs(model_name: str) -> dict[str, Any]:
    """Return LLM constructor kwargs for thinking-capable models."""
    if not _is_thinking_model(model_name):
        return {}
    return {"thinking_budget": _DEFAULT_THINKING_BUDGET}


def _build_vertex_native_llm(
    model_name: str,
    llm_config: dict[str, Any],
) -> Any:
    """Construct a ``ChatGoogleGenerativeAI`` instance for Vertex AI models.

    When an API key is provided, uses the Google Generative Language API
    directly (no ``vertexai=True``).  Without an API key, enables the
    Vertex backend so the SDK can authenticate via ADC.
    """
    from langchain_google_genai import ChatGoogleGenerativeAI

    kwargs: dict[str, Any] = {}
    api_key = llm_config.get("api_key")
    if api_key:
        kwargs["google_api_key"] = api_key
    else:
        kwargs["vertexai"] = True
        project = os.environ.get("VERTEXAI_PROJECT", "")
        location = _resolve_vertex_location(llm_config)
        if project:
            kwargs["project"] = project
        if location:
            kwargs["location"] = location

    max_tokens = _extract_max_tokens(llm_config)
    thinking_kw = _thinking_kwargs(model_name)
    if thinking_kw:
        max_tokens = max(max_tokens, _THINKING_MODEL_MAX_TOKENS)

    return ChatGoogleGenerativeAI(
        model=model_name,
        temperature=llm_config.get("temperature", 0.0),
        max_tokens=max_tokens,
        timeout=_GOOGLE_NATIVE_TIMEOUT,
        **thinking_kw,
        **kwargs,
    )


def _build_vertex_rest_llm(
    model_name: str,
    llm_config: dict[str, Any],
) -> Any:
    """Construct a ``ChatLiteLLM`` instance for Vertex AI models over REST.

    When an API key is provided, uses the ``gemini/`` LiteLLM prefix which
    routes through Google's Generative Language API (accepts API keys).
    Without an API key, uses the ``vertex_ai/`` prefix which relies on ADC.
    """
    model_kwargs: dict[str, Any] = {}
    kwargs: dict[str, Any] = {}
    api_key = llm_config.get("api_key")
    if api_key:
        kwargs["api_key"] = api_key
        model_kwargs["api_key"] = api_key
        model_prefix = "gemini"
    else:
        location = _resolve_vertex_location(llm_config)
        if location:
            model_kwargs["vertex_location"] = location
        model_prefix = "vertex_ai"
    return ChatLiteLLM(
        model=f"{model_prefix}/{model_name}",
        temperature=llm_config.get("temperature", 0.0),
        max_tokens=_extract_max_tokens(llm_config),
        model_kwargs=model_kwargs or None,
        timeout=_GOOGLE_NATIVE_TIMEOUT,
        max_retries=3,
        **kwargs,
    )


def init_google_chat_llm_default(
    pii_guard_config: dict[str, Any] | None = None,
) -> Any:
    """Create a native Google chat model with env-default settings.

    Uses ``ChatGoogleGenerativeAI`` with the Vertex backend when
    ``VERTEXAI_PROJECT`` is set, otherwise uses Google AI Studio.
    """
    from langchain_google_genai import ChatGoogleGenerativeAI

    if os.environ.get("VERTEXAI_PROJECT"):
        kwargs: dict[str, Any] = {
            "project": os.environ["VERTEXAI_PROJECT"],
            "location": os.environ.get("VERTEXAI_LOCATION", "global"),
            "vertexai": True,
        }
        llm = ChatGoogleGenerativeAI(
            model="gemini-2.5-flash",
            temperature=0.0,
            max_tokens=_THINKING_MODEL_MAX_TOKENS,
            timeout=_GOOGLE_NATIVE_TIMEOUT,
            thinking_budget=_DEFAULT_THINKING_BUDGET,
            **kwargs,
        )
        return _maybe_wrap_pii(llm, pii_override=pii_guard_config)

    llm = ChatGoogleGenerativeAI(
        model="gemini-2.5-flash",
        temperature=0.3,
        max_tokens=_THINKING_MODEL_MAX_TOKENS,
        timeout=_GOOGLE_NATIVE_TIMEOUT,
        thinking_budget=_DEFAULT_THINKING_BUDGET,
    )
    return _maybe_wrap_pii(llm, pii_override=pii_guard_config)


async def build_llm_from_config_row(
    row: dict[str, Any],
    *,
    use_library: bool = False,
    pii_guard_config: dict[str, Any] | None = None,
) -> Any:
    """Build a fully-resolved LLM from a DB config row.

    Centralises the library-tool / Gemini detection so that callers
    (e.g. fallback factories) do not need to duplicate the decision logic
    in ``_build_llm`` helpers scattered across node modules.

    Non-chat model types (OCR, embedding, etc.) are silently replaced
    with the system primary LLM.
    """
    row = await resolve_llm_config(row)

    if row and (row.get("type") or "") in NON_CHAT_TYPES:
        name = row.get("name") or _extract_model_string(row)
        logger.warning(
            "build_llm_from_config_row: '%s' (type: %s) is not a chat model; "
            "falling back to system primary LLM",
            name, row.get("type"),
        )
        row = None

    if use_library:
        if row and is_gemini_model(row):
            return init_google_chat_llm(row, pii_guard_config=pii_guard_config)
        if not row:
            return init_google_chat_llm_default(pii_guard_config=pii_guard_config)
        logger.warning(
            "Library tools require a Gemini model; "
            "falling back to ChatGoogleGenerativeAI with default model"
        )
        return init_google_chat_llm_default(pii_guard_config=pii_guard_config)

    if not row:
        from app.features.settings.settings_manager import get_system_llm_config
        system_row = await get_system_llm_config("primary")
        return init_chat_llm_from_db(system_row, pii_guard_config=pii_guard_config)
    return init_chat_llm_from_db(row, pii_guard_config=pii_guard_config)


async def test_connection(config: dict[str, Any]) -> dict[str, Any]:
    """Send a lightweight probe to the LLM to verify the API key works.

    Returns dict with status, message, and latency_ms.
    """
    import asyncio

    try:
        llm = init_chat_llm(config)
        start = time.perf_counter()
        with project_scope(get_llm_ping_project_name()):
            response = await asyncio.wait_for(
                llm.ainvoke([HumanMessage(content="ping")]),
                timeout=30,
            )
        latency_ms = (time.perf_counter() - start) * 1000
        content = getattr(response, "content", "")
        return {
            "status": "ok",
            "message": f"LLM responded ({len(content)} chars)",
            "latency_ms": round(latency_ms, 1),
        }
    except asyncio.TimeoutError:
        logger.error("LLM connection test timed out after 30s")
        raise LLMConnectionError("Connection test timed out after 30 seconds")
    except Exception as e:
        logger.error("LLM connection test failed: %s", e)
        raise LLMConnectionError(str(e))


async def test_image_generation_connection(config: dict[str, Any]) -> dict[str, Any]:
    """Send a lightweight probe to an image-generation model via LiteLLM.

    Uses ``litellm.aimage_generation`` which routes to the correct
    ``/v1/images/generations`` endpoint rather than ``/chat/completions``.
    Returns dict with status, message, and latency_ms.
    """
    import asyncio

    from litellm import aimage_generation

    try:
        model = config.get("model", "dall-e-3")
        kwargs: dict[str, Any] = {}
        if config.get("api_base"):
            kwargs["api_base"] = config["api_base"]
        if config.get("api_key"):
            kwargs["api_key"] = config["api_key"]
        start = time.perf_counter()
        with project_scope(get_llm_ping_project_name()):
            response = await asyncio.wait_for(
                aimage_generation(
                    model=model,
                    prompt="A single white pixel on a black background",
                    size="1024x1024",
                    n=1,
                    quality="low",
                    **kwargs,
                ),
                timeout=60,
            )
        latency_ms = (time.perf_counter() - start) * 1000
        count = len(response.data) if hasattr(response, "data") else 0
        return {
            "status": "ok",
            "message": f"Image generation OK ({count} image(s))",
            "latency_ms": round(latency_ms, 1),
        }
    except asyncio.TimeoutError:
        logger.error("Image generation connection test timed out after 60s")
        raise LLMConnectionError("Image generation test timed out after 60 seconds")
    except Exception as e:
        logger.error("Image generation connection test failed: %s", e)
        raise LLMConnectionError(str(e))


_OCR_PROBE_IMAGE_URL = (
    "https://raw.githubusercontent.com/mistralai/cookbook"
    "/refs/heads/main/mistral/ocr/receipt.png"
)


async def test_ocr_connection(config: dict[str, Any]) -> dict[str, Any]:
    """Send a lightweight probe to a dedicated OCR endpoint (e.g. Mistral /v1/ocr).

    Calls the vendor's OCR API directly via httpx because LiteLLM does not
    support the ``/v1/ocr`` route.  Uses a small public image URL from
    Mistral's own cookbook as the test document.

    Returns dict with status, message, and latency_ms.
    """
    import asyncio

    import httpx

    model = config.get("model", "mistral-ocr-latest")
    model_name = model.split("/", 1)[-1] if "/" in model else model
    base_url = (config.get("api_base") or "https://api.mistral.ai").rstrip("/")
    api_key = config.get("api_key", "")

    url = f"{base_url}/v1/ocr"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model_name,
        "document": {
            "type": "image_url",
            "image_url": _OCR_PROBE_IMAGE_URL,
        },
    }

    try:
        start = time.perf_counter()
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await asyncio.wait_for(
                client.post(url, json=payload, headers=headers),
                timeout=30,
            )
            resp.raise_for_status()
        latency_ms = (time.perf_counter() - start) * 1000
        data = resp.json()
        pages = len(data.get("pages", []))
        return {
            "status": "ok",
            "message": f"OCR responded ({pages} page(s) extracted)",
            "latency_ms": round(latency_ms, 1),
        }
    except asyncio.TimeoutError:
        logger.error("OCR connection test timed out after 30s")
        raise LLMConnectionError("OCR connection test timed out after 30 seconds")
    except httpx.HTTPStatusError as e:
        body = e.response.text[:300]
        logger.error("OCR connection test failed (%s): %s", e.response.status_code, body)
        raise LLMConnectionError(
            f"OCR endpoint returned {e.response.status_code}: {body}"
        )
    except Exception as e:
        logger.error("OCR connection test failed: %s", e)
        raise LLMConnectionError(str(e))


async def test_embedding_connection(config: dict[str, Any]) -> dict[str, Any]:
    """Send a lightweight probe to an embedding model via LiteLLM.

    Returns dict with status, message, and latency_ms.
    """
    from litellm import aembedding

    try:
        model = config.get("model", "text-embedding-3-small")
        kwargs: dict[str, Any] = {}
        if config.get("api_base"):
            kwargs["api_base"] = config["api_base"]
        if config.get("api_key"):
            kwargs["api_key"] = config["api_key"]
        start = time.perf_counter()
        with project_scope(get_llm_ping_project_name()):
            response = await aembedding(model=model, input=["connection test"], **kwargs)
        latency_ms = (time.perf_counter() - start) * 1000
        dim = len(response.data[0]["embedding"]) if response.data else 0
        return {
            "status": "ok",
            "message": f"Embedding OK ({dim}-dim vector)",
            "latency_ms": round(latency_ms, 1),
        }
    except Exception as e:
        logger.error("Embedding connection test failed: %s", e)
        raise LLMConnectionError(str(e))
