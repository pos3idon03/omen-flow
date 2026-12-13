"""Pricing helpers for LLM vendor catalog lookups.

Uses the ``llm_vendors`` DB table as the primary pricing source and
falls back to LiteLLM's community-maintained model catalog when no
DB entry exists. The form, which saves those entries, also reads the list
of OpenRouter. A run does not: it must not wait for a request, and its cost
would depend on whether its process happens to have that list.
"""

import asyncio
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


async def calculate_usage_cost(
    *,
    vendor_name: str = "",
    model_name: str = "",
    runtime_model_name: str = "",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
) -> dict[str, float | str]:
    resolved_vendor_name = vendor_name.strip().lower()
    resolved_model_name = model_name.strip().lower()

    runtime_vendor_name, runtime_model_only = _parse_runtime_model_name(runtime_model_name)
    if not resolved_vendor_name and runtime_vendor_name:
        resolved_vendor_name = runtime_vendor_name
    if not resolved_model_name and runtime_model_only:
        resolved_model_name = runtime_model_only
    if not resolved_model_name and runtime_model_name and "/" not in runtime_model_name:
        resolved_model_name = runtime_model_name.strip().lower()

    _zero_cost = {
        "vendor_name": resolved_vendor_name,
        "model_name": resolved_model_name,
        "prompt_tokens_cost": 0.0,
        "completion_tokens_cost": 0.0,
        "total_cost": 0.0,
    }

    if (
        not resolved_vendor_name
        or not resolved_model_name
        or (prompt_tokens <= 0 and completion_tokens <= 0)
    ):
        logger.debug(
            "Pricing short-circuit: vendor=%r, model=%r, prompt_tokens=%d, completion_tokens=%d",
            resolved_vendor_name, resolved_model_name, prompt_tokens, completion_tokens,
        )
        return _zero_cost

    pricing_row = await llm_vendor_dal.get_llm_vendor_by_name(
        resolved_vendor_name,
        resolved_model_name,
    )

    if pricing_row:
        input_rate = float(pricing_row.get("input_cost_per_million_tokens") or 0.0)
        output_rate = float(pricing_row.get("output_cost_per_million_tokens") or 0.0)
    else:
        input_rate, output_rate = _litellm_rates(resolved_vendor_name, resolved_model_name)

    if input_rate == 0.0 and output_rate == 0.0:
        logger.debug(
            "Pricing zero rates: vendor=%r, model=%r (DB row found: %s, LiteLLM fallback used: %s)",
            resolved_vendor_name, resolved_model_name, bool(pricing_row), not bool(pricing_row),
        )
        return _zero_cost

    prompt_tokens_cost = round((max(prompt_tokens, 0) / 1_000_000) * input_rate, 6)
    completion_tokens_cost = round((max(completion_tokens, 0) / 1_000_000) * output_rate, 6)
    return {
        "vendor_name": resolved_vendor_name,
        "model_name": resolved_model_name,
        "prompt_tokens_cost": prompt_tokens_cost,
        "completion_tokens_cost": completion_tokens_cost,
        "total_cost": round(prompt_tokens_cost + completion_tokens_cost, 6),
    }


@lru_cache(maxsize=256)
def _litellm_rates(vendor: str, model: str) -> tuple[float, float]:
    """Resolve per-million-token rates from LiteLLM's model catalog.

    Returns ``(input_rate, output_rate)`` in cost-per-million-tokens,
    or ``(0.0, 0.0)`` if the model is not found.
    """
    import litellm

    if costs := _catalog_costs(vendor, model, _catalog()):
        return tuple((cost or 0.0) * 1_000_000 for cost in costs)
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
                return (input_cpt * 1_000_000, output_cpt * 1_000_000)
        except Exception:
            continue
    return (0.0, 0.0)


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
    input_rate, output_rate = (None if cost is None else round(cost * 1_000_000, 6) for cost in costs)
    return LLMVendorPriceResponse(
        input_cost_per_million_tokens=input_rate, output_cost_per_million_tokens=output_rate,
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
    """The input and output cost per token of this model at this vendor, or None when no price is known.

    Reads the catalog itself: ``litellm.get_model_info`` gives 0 for a price that is missing, and
    asks the server of Ollama.
    """
    free = None
    for key in (*(f"{name}/{model}" for name in _names_of(vendor)), model):
        entry = catalog.get(key, {})
        if not _is_of_vendor(entry, vendor):
            continue
        costs = entry.get("input_cost_per_token"), entry.get("output_cost_per_token")
        # Without a cost for tokens it is free, unless it is paid per image, second, query...
        paid_otherwise = not any(costs) and any("cost" in name and cost for name, cost in entry.items())
        if costs == (None, None) or paid_otherwise:
            continue
        if any(costs):
            return costs
        free = costs  # unless the vendor has it at a price under its other name
    return free


def _parse_runtime_model_name(runtime_model_name: str) -> tuple[str, str]:
    value = runtime_model_name.strip().lower()
    if not value:
        return "", ""
    if "/" not in value:
        return "", value

    vendor_name, model_name = value.split("/", 1)
    return vendor_name.strip(), model_name.strip()
