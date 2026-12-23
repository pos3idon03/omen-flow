"""Pricing helpers for LLM vendor catalog lookups.

Uses the ``llm_vendors`` DB table as the primary pricing source and
falls back to LiteLLM's community-maintained model catalog when no
DB entry exists. The form, which saves those entries, also reads the list
of OpenRouter. A run does not need it: OpenRouter says what each call has cost.
"""

import asyncio
import math
from functools import lru_cache
from typing import Any

from app.dal import llm_vendor_dal
from app.dtos.llm_vendor_dto import LLMVendorPriceResponse
from app.features.llm_vendor.openrouter_prices import (
    UNKNOWN,
    Costs,
    get_prices,
    names_to_suggest,
)
from app.features.llm_vendor.similar_name import similar_name
from app.features.llm_vendor.vendor_manager import (
    _normalize_required_text,
    _normalize_vendor_name,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

# Other names that LiteLLM's catalog has for the same vendor, next to "<vendor>-<kind of model>".
_OTHER_CATALOG_NAMES: dict[str, tuple[str, ...]] = {
    "ai21_chat": ("ai21",),
    "azure": ("azure_text",),
    "bedrock": ("bedrock_converse",),
    "cohere": ("cohere_chat",),
    "cohere_chat": ("cohere",),
    "ollama_chat": ("ollama",),
    "openai": ("text-completion-openai",),
}


# What a vendor has charged for a call in USD, and which part of that, from 0 to 1, was for the input, if it says so.
Charge = tuple[float, float | None]


def charge_of(vendor: str, reply_metadata: dict[str, Any]) -> Charge | None:
    """What OpenRouter says that it has charged for this reply. No other vendor says it."""
    if vendor != "openrouter":
        return None
    # A streamed reply has no "token_usage". Next to one without a cost, "response_cost" is an estimate of LiteLLM.
    usage = reply_metadata.get("token_usage")
    total = _amount(reply_metadata.get("response_cost") if usage is None else usage.get("cost"))
    if total is None:
        return None
    details = (usage or {}).get("cost_details") or {}
    given = _amount(details.get("upstream_inference_prompt_cost"))
    output = _amount(details.get("upstream_inference_completions_cost"))
    if given is None or output is None or not given + output:
        return total, None
    return total, given / (given + output)


def _amount(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and 0 <= value < math.inf else None


async def calculate_usage_cost(
    *,
    vendor_name: str = "",
    model_name: str = "",
    runtime_model_name: str = "",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cached_prompt_tokens: int = 0,
    charge: Charge | None = None,
    units: int = 0,
) -> dict[str, float | str]:
    """What a call has cost in USD: the ``charge``, or else by its price. ``cached_prompt_tokens`` are a part of
    ``prompt_tokens``. ``units`` is how many images or seconds of video it has made, for a model with a price for each."""
    resolved_vendor_name = vendor_name.strip().lower()
    resolved_model_name = model_name.strip().lower()

    runtime_vendor_name, runtime_model_only = _parse_runtime_model_name(runtime_model_name)
    if not resolved_vendor_name and runtime_vendor_name:
        resolved_vendor_name = runtime_vendor_name
    if not resolved_model_name and runtime_model_only:
        resolved_model_name = runtime_model_only
    if not resolved_model_name and runtime_model_name and "/" not in runtime_model_name:
        resolved_model_name = runtime_model_name.strip().lower()

    usage = resolved_vendor_name, resolved_model_name, prompt_tokens, completion_tokens, cached_prompt_tokens
    if charge:
        total, share = charge
        total_cost = round(total, 6)
        prompt_tokens_cost = round(total * (await _input_share(*usage) if share is None else share), 6)
        completion_tokens_cost = round(total_cost - prompt_tokens_cost, 6)
    elif (per_unit := await price_per_unit(resolved_vendor_name, resolved_model_name) if units else None) is not None:
        prompt_tokens_cost, total_cost = 0.0, round(units * per_unit, 6)
        completion_tokens_cost = total_cost
    else:
        prompt_tokens_cost, completion_tokens_cost = (round(cost, 6) for cost in await _cost_by_price(*usage))
        total_cost = round(prompt_tokens_cost + completion_tokens_cost, 6)
    return {
        "model_name": resolved_model_name,
        "prompt_tokens_cost": prompt_tokens_cost,
        "completion_tokens_cost": completion_tokens_cost,
        "total_cost": total_cost,
    }


async def _input_share(vendor: str, model: str, prompt_tokens: int, completion_tokens: int, cached_prompt_tokens: int) -> float:
    """Which part of a charge was for the input, from 0 to 1: as its price says, or else by the tokens."""
    try:
        given, output = await _cost_by_price(vendor, model, prompt_tokens, completion_tokens, cached_prompt_tokens)
    except Exception as exc:  # the charge itself is known
        logger.warning("Price to split a charge not read: %s", type(exc).__name__)
        given = output = 0.0
    if not given + output:
        given, output = prompt_tokens, completion_tokens
    return given / (given + output) if given + output else 0.0


async def entry_of(vendor: str, model: str) -> dict[str, Any] | None:
    """The entry of this model in the LLM vendors. Some are saved as "openai/gpt-4o"."""
    by_name = llm_vendor_dal.get_llm_vendor_by_name
    return await by_name(vendor, model) or await by_name(vendor, f"{vendor}/{model}")


async def price_per_unit(vendor: str, model: str) -> float | None:
    """The price that was entered for this model, for an image or a second of video. 0 is free, None is not known."""
    entry = await entry_of(vendor, model) or {}
    price = entry.get("price_per_unit") if entry.get("modality") in ("image", "video") else None
    return None if price is None else float(price)


async def _cost_by_price(
    resolved_vendor_name: str, resolved_model_name: str, prompt_tokens: int, completion_tokens: int, cached_prompt_tokens: int,
) -> tuple[float, float]:
    """The cost of the input and of the output in USD, each 0 when no price is known."""
    if (
        not resolved_vendor_name
        or not resolved_model_name
        or (prompt_tokens <= 0 and completion_tokens <= 0)
    ):
        logger.debug(
            "Pricing short-circuit: vendor=%r, model=%r, prompt_tokens=%d, completion_tokens=%d",
            resolved_vendor_name, resolved_model_name, prompt_tokens, completion_tokens,
        )
        return 0.0, 0.0

    pricing_row = await entry_of(resolved_vendor_name, resolved_model_name)

    if pricing_row:
        input_rate = float(pricing_row.get("input_cost_per_million_tokens") or 0.0)
        output_rate = float(pricing_row.get("output_cost_per_million_tokens") or 0.0)
        cached_rate = pricing_row.get("cached_input_cost_per_million_tokens")  # 0 is free, None is not known
    else:
        input_rate, output_rate, cached_rate = _litellm_rates(resolved_vendor_name, resolved_model_name)

    prompt_tokens = max(prompt_tokens, 0)
    cached_prompt_tokens = min(max(cached_prompt_tokens, 0), prompt_tokens)
    if cached_prompt_tokens and input_rate and cached_rate is None:
        listed = _litellm_rates(resolved_vendor_name, resolved_model_name)[2]
        cached_rate = input_rate if listed is None else min(listed, input_rate)
    cached_rate = input_rate if cached_rate is None else float(cached_rate)

    if input_rate == 0.0 and output_rate == 0.0 and cached_rate == 0.0:
        logger.debug(
            "Pricing zero rates: vendor=%r, model=%r (DB row found: %s, LiteLLM fallback used: %s)",
            resolved_vendor_name, resolved_model_name, bool(pricing_row), not bool(pricing_row),
        )
        return 0.0, 0.0

    return (
        ((prompt_tokens - cached_prompt_tokens) * input_rate + cached_prompt_tokens * cached_rate) / 1_000_000,
        max(completion_tokens, 0) * output_rate / 1_000_000,
    )


@lru_cache(maxsize=256)
def _litellm_rates(vendor: str, model: str) -> tuple[float, float, float | None]:
    """Resolve per-million-token rates from LiteLLM's model catalog.

    Returns ``(input_rate, output_rate, cached_input_rate)`` in cost-per-million-tokens,
    or ``(0.0, 0.0, None)`` if the model is not found. The cached one is None when this vendor does not say it.
    """
    import litellm

    if costs := _catalog_costs(vendor, model, _catalog()):
        given, output, cached = costs
        return (given or 0.0) * 1_000_000, (output or 0.0) * 1_000_000, None if cached is None else cached * 1_000_000
    # An estimate, also from other vendors: better than a run that seems free. The form saves a price, so it gets none.
    candidates = [
        f"{vendor}/{model}" if vendor else model,
        model,
    ]
    for name in candidates:
        try:
            info = litellm.get_model_info(name)
            input_cpt = float(info.get("input_cost_per_token") or 0.0)
            output_cpt = float(info.get("output_cost_per_token") or 0.0)
            if input_cpt > 0 or output_cpt > 0:
                return (input_cpt * 1_000_000, output_cpt * 1_000_000, None)
        except Exception:
            continue
    return (0.0, 0.0, None)


async def get_model_price(vendor_name: str, model_name: str) -> LLMVendorPriceResponse:
    """The price that this vendor has for this model, and never that of another vendor.

    For OpenRouter it is taken from its own list, and for the others, or without that list, from LiteLLM's catalog.
    """
    vendor, model = _normalize_vendor_name(vendor_name), _normalize_required_text(model_name, "model_name")
    model = model.removeprefix(f"{vendor}/")  # once, as llm_provider does before it asks the model
    openrouter = await get_prices() if vendor == "openrouter" else {}
    return await asyncio.to_thread(_find_price, vendor, model, openrouter)


def _find_price(vendor: str, model: str, openrouter: dict[str, Costs]) -> LLMVendorPriceResponse:
    catalog = _catalog()
    if model in openrouter:  # also without a price: LiteLLM does not know better that it varies
        costs = openrouter[model]
    else:
        costs = _catalog_costs(vendor, model, catalog) or UNKNOWN
    # Rounded to the step of the form, which also removes the noise of floats.
    input_rate, output_rate, cached_rate = (None if cost is None else round(cost * 1_000_000, 6) for cost in costs)
    return LLMVendorPriceResponse(
        input_cost_per_million_tokens=input_rate, output_cost_per_million_tokens=output_rate,
        cached_input_cost_per_million_tokens=cached_rate,
        suggested_model=_suggest(vendor, model, openrouter, catalog) if costs == UNKNOWN else None,
    )


def _suggest(
    vendor: str, model: str, openrouter: dict[str, Costs], catalog: dict[str, dict[str, Any]],
) -> str | None:
    """A very similar name with a price, which can be saved and called as it is."""
    import litellm

    known = openrouter or _catalog_names(vendor, catalog)
    if model in known:  # the name is right
        return None
    priced = names_to_suggest(openrouter) if openrouter else [
        name for name, key in known.items()
        # It is saved in small letters, and sent without the vendor.
        if key in litellm.model_cost and not name.startswith(f"{vendor}/") and _catalog_costs(vendor, name, catalog)
    ]
    return similar_name(model, priced, with_maker=vendor == "openrouter")


def _catalog() -> dict[str, dict[str, Any]]:
    """LiteLLM's catalog by small letters, as some names have capitals."""
    import litellm

    # A copy, because LiteLLM renews the catalog from a thread of its own.
    return {name.lower(): entry for name, entry in litellm.model_cost.copy().items()}


def _names_of(vendor: str) -> tuple[str, ...]:
    return vendor, *_OTHER_CATALOG_NAMES.get(vendor, ())


def _is_of_vendor(entry: dict[str, Any], vendor: str) -> bool:
    provider = entry.get("litellm_provider") or ""
    return provider in _names_of(vendor) or provider.startswith(f"{vendor}-")


def _catalog_names(vendor: str, catalog: dict[str, dict[str, Any]]) -> dict[str, str]:
    """The models of this vendor as a person types them, without the vendor, and their names in the catalog."""
    prefixes = tuple(f"{name}/" for name in _names_of(vendor))
    return {
        key.split("/", 1)[1] if key.startswith(prefixes) else key: key
        for key, entry in catalog.items() if _is_of_vendor(entry, vendor)
    }


def _catalog_costs(
    vendor: str, model: str, catalog: dict[str, dict[str, Any]],
) -> Costs | None:
    """The costs per token of this model at this vendor, or None when no price is known.

    Reads the catalog itself: ``litellm.get_model_info`` gives 0 for a price that is missing, and
    asks the server of Ollama.
    """
    free = None
    for key in (*(f"{name}/{model}" for name in _names_of(vendor)), model):
        entry = catalog.get(key, {})
        if not _is_of_vendor(entry, vendor):
            continue
        costs = entry.get("input_cost_per_token"), entry.get("output_cost_per_token"), entry.get("cache_read_input_token_cost")
        # Without a cost for tokens it is free, unless it is paid per image, second, query...
        paid_otherwise = not any(costs[:2]) and any("cost" in name and cost for name, cost in entry.items())
        if costs[:2] == (None, None) or paid_otherwise:
            continue
        if any(costs[:2]):
            return costs
        free = costs  # unless the vendor has it at a price under its other name
    return free


def output_limit(vendor: str, model: str) -> int | None:
    """The most tokens that this model can give in one answer at this vendor, or None when LiteLLM's catalog does not say."""
    return _limit(vendor, model, "max_output_tokens")


def input_limit(vendor: str, model: str) -> int | None:
    """The most tokens that this model can read at once, known as in ``output_limit``."""
    return _limit(vendor, model, "max_input_tokens")


def _limit(vendor: str, model: str, kind: str) -> int | None:
    vendor = vendor.lower()
    model = model.lower().removeprefix(f"{vendor}/")
    catalog = _catalog()
    for key in (*(f"{name}/{model}" for name in _names_of(vendor)), model):
        entry = catalog.get(key, {})
        if _is_of_vendor(entry, vendor) and isinstance(limit := entry.get(kind), int) and limit > 0:
            return limit
    return None


def _parse_runtime_model_name(runtime_model_name: str) -> tuple[str, str]:
    value = runtime_model_name.strip().lower()
    if not value:
        return "", ""
    if "/" not in value:
        return "", value

    vendor_name, model_name = value.split("/", 1)
    return vendor_name.strip(), model_name.strip()
