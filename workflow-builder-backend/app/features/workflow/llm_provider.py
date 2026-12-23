"""LLM abstraction: initialise chat models and test connections."""

import functools
import os
import time
import uuid
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlsplit

import litellm
from langchain_core.messages import HumanMessage
from pydantic import ValidationError

from app.features.tracing.tracing_projects import get_llm_ping_project_name, project_scope
from app.models.llm import MediaOptions
from app.utils.config import get_model_servers
from app.utils.errors import (
    AddressNotAllowedError,
    KeyForAnotherAddressError,
    KeyNamesAVariableError,
    LLMConnectionError,
    VideoModelError,
    WorkflowBuilderError,
)
from app.utils.llm_compat import FallbackModel, adapter_for, is_image_generation_model
from app.utils.llm_compat.base import Fallbacks
from app.utils.llm_compat.base import LOCATION
from app.utils.logger import get_logger
from app.utils.model_calls import counted_answer, counted_as
from app.utils.url_validator import check_service_url

logger = get_logger(__name__)

from app.features.settings.settings_manager import NON_CHAT_TYPES

# LiteLLM sends these a credential of this server, even when it is given a key. Where whoever runs the app sets the address.
_ADDRESS_OF_THE_SERVER = {
    "databricks": "DATABRICKS_API_BASE", "databricks_agent": "DATABRICKS_API_BASE", "gigachat": "GIGACHAT_API_BASE",
    "watsonx": "WATSONX_API_BASE", "watsonx_text": "WATSONX_API_BASE",
}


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

    llm_ref = llm_config.get("llm", {})
    # A key of its own goes to the address of its own, so nothing of a saved one is added.
    if llm_config.get("api_key") or (isinstance(llm_ref, dict) and llm_ref.get("api_key")):
        return llm_config

    row = None
    base_url = _extract_base_url(llm_config)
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
        if row.get("base_url") and not base_url:
            enriched["base_url"] = row["base_url"]
        if row.get("type") and not enriched.get("type"):
            enriched["type"] = row["type"]
        return enriched

    return llm_config


async def model_in_use(llm_config: dict[str, Any] | None, *, may_make_media: bool = False) -> dict[str, Any]:
    """The config of the model that is really asked, with its key: the one place that decides this.

    Without a model, or with one that cannot chat, it is the primary one of the settings. An agent may be
    there to make images or videos (``may_make_media``), and then keeps a model for that. Whatever shape came in,
    the vendor, the name, the address and the key are at the top of what is returned.

    Raises ``VideoModelError`` for a video model where words are needed: another model could not do its work.
    """
    config = _at_the_top(await resolve_llm_config(llm_config or {}))
    name, kind = (config.get("name") or "").strip(), (config.get("type") or "").strip()
    if name:
        from app.features.llm_vendor.model_info import media_kind

        makes = await media_kind(config)
        if makes == "video":
            if not may_make_media:
                raise VideoModelError()
            return {**config, "type": "video"}
        if makes == "image":
            kind = "image_generation"
            config = {**config, "type": kind}
    if name and (kind not in NON_CHAT_TYPES or (may_make_media and makes_images(config))):
        return config
    if name:
        logger.warning("'%s' (type: %s) is not a chat model; using the system primary LLM", name, kind)

    from app.features.settings.settings_manager import get_system_llm_config

    return _at_the_top(await get_system_llm_config("primary"))


def makes_images(config: dict[str, Any]) -> bool:
    """Whether the model of a config from ``model_in_use`` makes images, in its chat or otherwise."""
    return config.get("type") == "image_generation" or is_image_generation_model(config.get("name") or "")


def makes_videos(config: dict[str, Any]) -> bool:
    """As ``makes_images``. Such a model never chats."""
    return config.get("type") == "video"


def _at_the_top(config: dict[str, Any]) -> dict[str, Any]:
    """An inline config in the shape of a row."""
    model = config.get("llm")
    if not isinstance(model, dict) or not model:
        return config
    return {
        **{key: value for key, value in config.items() if key != "llm"},
        "vendor_name": model.get("vendor_name") or "", "name": model.get("name") or "",
        **{key: config.get(key) or model.get(key) for key in ("base_url", "api_key") if config.get(key) or model.get(key)},
    }


def check_model_address(model: str | None, base_url: str | None) -> None:
    """Raise ``AddressNotAllowedError`` for an address in the app's own network (``check_service_url``), and for
    any that would get a credential of this server.

    ``model`` is the model string that LiteLLM gets, or the vendor alone.
    """
    address = (base_url or "").strip()
    if not address:
        return
    vendor = vendor_of(model or "")
    at_a_location = adapter_for({"vendor_name": vendor}).asks_at_a_location
    if (at_a_location and LOCATION.fullmatch(address)) or _is_our_model_server(address):
        return
    if at_a_location:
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


def vendor_of(model: str) -> str:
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


def media_options_of(llm_config: dict[str, Any]) -> dict[str, Any]:
    """The options for images or videos that were chosen in this config. Raises for what is none."""
    try:
        return MediaOptions.model_validate(llm_config.get("media_options") or {}).model_dump(exclude_none=True)
    except ValidationError as exc:
        wrong = ", ".join(dict.fromkeys(str(error["loc"][0])[:50] for error in exc.errors() if error["loc"]))
        raise WorkflowBuilderError(
            f"The image options of the model cannot be read{f' ({wrong})' if wrong else ''}. Please choose them again.",
            status_code=422,
        ) from None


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
        media_options_of(llm_config)
        resolved = await resolve_llm_config(llm_config)
        check_model_key(resolved.get("api_key"))
        check_model_address(_extract_model_string(resolved), _extract_base_url(resolved))


def guarded(
    llm: Any,
    pii_override: dict[str, Any] | None = None,
) -> Any:
    """Conditionally wrap an LLM with PII guardrails.

    When *pii_override* (per-workflow config from the DB) is provided it
    takes precedence over the global env-var config, except that it cannot
    allow images which that one holds back.
    """
    from app.features.guardrails.pii_guardrails import guard_in_use, wrap_with_pii_guard

    return wrap_with_pii_guard(llm, guard_in_use(pii_override))


def init_chat_llm(
    config: dict[str, Any],
    pii_guard_config: dict[str, Any] | None = None,
) -> Any:
    """Create a chat LLM instance from a configuration dict, whose key and address have been checked.

    Expected keys: model, temperature, and optionally model_kwargs
    (top_p, max_tokens) and api_base for self-hosted providers like Ollama.
    """
    from app.utils.config import DEFAULT_LLM_MODEL

    model = config.get("model", DEFAULT_LLM_MODEL)

    llm = adapter_for({"name": model}).build_chat_model(
        model, temperature=config.get("temperature", 0.0), api_key=config.get("api_key"),
        api_base=config.get("api_base"), model_kwargs=config.get("model_kwargs"),
    )
    return guarded(llm, pii_override=pii_guard_config)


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


def vendor_and_name(row: dict[str, Any]) -> tuple[str, str]:
    """The vendor of a config, and its model as the vendor knows it: also when the name was saved as "openai/gpt-4o"."""
    vendor, slash, name = _extract_model_string(row).partition("/")
    return (vendor, name) if slash and (row.get("vendor_name") or "") else ("", _extract_model_string(row))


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
    if model_type == "video":
        raise VideoModelError()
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
    model_kwargs: dict[str, Any] | None = None,
) -> Any:
    """Create a chat LLM from a DB row or an inline frontend config.

    Whatever its vendor is, its key and its address are checked here, and the guard is put around it.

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

    base_url = _extract_base_url(row)
    check_model_address(model_string, base_url)
    llm = adapter_for(row).build_chat_model(
        model_string, temperature=row.get("temperature", 0.0), api_key=key_for(base_url, row.get("api_key")),
        api_base=base_url, max_tokens=row.get("max_tokens", 16384), model_kwargs=model_kwargs,
    )
    return guarded(llm, pii_override=pii_guard_config)


async def build_llm_from_config_row(
    row: dict[str, Any] | None,
    *,
    pii_guard_config: dict[str, Any] | None = None,
) -> Any:
    """The chat model of this config, or what stands in for it (``model_in_use``)."""
    return init_chat_llm_from_db(await model_in_use(row), pii_guard_config=pii_guard_config)


def fallback_models(
    rows: list[dict[str, Any]], tools: Sequence[Any] = (), *, pii_guard_config: dict[str, Any] | None = None,
) -> Fallbacks:
    """The models of these rows of the settings, to ask in this order. Each gets the tools when it is built."""
    async def build(row: dict[str, Any]) -> Any:
        llm = await build_llm_from_config_row(row, pii_guard_config=pii_guard_config)
        return adapter_for(row).bind_tools(llm, list(tools))

    return Fallbacks(FallbackModel(row, functools.partial(build, row)) for row in rows)


@counted_as("connection_test")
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


@counted_as("connection_test")
async def test_image_generation_connection(config: dict[str, Any]) -> dict[str, Any]:
    """Send a lightweight probe to an image-generation model via LiteLLM.

    Uses ``litellm.aimage_generation`` which routes to the correct
    ``/v1/images/generations`` endpoint rather than ``/chat/completions``.
    Returns dict with status, message, and latency_ms.
    """
    import asyncio

    from litellm import aimage_generation

    try:
        model = config["model"]
        kwargs: dict[str, Any] = {}
        if config.get("api_base"):
            kwargs["api_base"] = config["api_base"]
        if config.get("api_key"):
            kwargs["api_key"] = config["api_key"]
        start = time.perf_counter()
        with project_scope(get_llm_ping_project_name()):
            response = await counted_answer(model, asyncio.wait_for(
                aimage_generation(
                    model=model,
                    prompt="A single white pixel on a black background",
                    size="1024x1024",
                    n=1,
                    quality="low",
                    **kwargs,
                ),
                timeout=60,
            ))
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


@counted_as("connection_test")
async def test_embedding_connection(config: dict[str, Any]) -> dict[str, Any]:
    """Send a lightweight probe to an embedding model via LiteLLM.

    Returns dict with status, message, and latency_ms.
    """
    from litellm import aembedding

    try:
        model = config["model"]
        kwargs: dict[str, Any] = {}
        if config.get("api_base"):
            kwargs["api_base"] = config["api_base"]
        if config.get("api_key"):
            kwargs["api_key"] = config["api_key"]
        start = time.perf_counter()
        with project_scope(get_llm_ping_project_name()):
            response = await counted_answer(model, aembedding(model=model, input=["connection test"], **kwargs))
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
