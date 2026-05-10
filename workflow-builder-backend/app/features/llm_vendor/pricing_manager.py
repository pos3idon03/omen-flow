"""Pricing helpers for LLM vendor catalog lookups.

Uses the ``llm_vendors`` DB table as the primary pricing source and
falls back to LiteLLM's community-maintained model catalog when no
DB entry exists.
"""

from functools import lru_cache

from app.dal import llm_vendor_dal
from app.utils.logger import get_logger

logger = get_logger(__name__)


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


def _parse_runtime_model_name(runtime_model_name: str) -> tuple[str, str]:
    value = runtime_model_name.strip().lower()
    if not value:
        return "", ""
    if "/" not in value:
        return "", value

    vendor_name, model_name = value.split("/", 1)
    return vendor_name.strip(), model_name.strip()
