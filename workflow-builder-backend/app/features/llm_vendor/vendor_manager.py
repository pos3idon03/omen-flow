"""Core business logic for LLM vendor pricing."""

import uuid
from datetime import UTC, datetime

from app.dal import llm_vendor_dal
from app.dtos.llm_vendor_dto import (
    NOT_PAID_BY_TOKEN,
    CreateLLMVendorRequest,
    LLMVendorResponse,
    Modality,
    UpdateLLMVendorRequest,
)
from app.utils.errors import WorkflowBuilderError
from app.utils.llm_compat import adapter_for

KNOWN_LITELLM_PROVIDERS: set[str] = {
    "openai",
    "anthropic",
    "gemini",
    "azure",
    "azure_ai",
    "cohere",
    "mistral",
    "groq",
    "deepseek",
    "fireworks_ai",
    "together_ai",
    "perplexity",
    "anyscale",
    "replicate",
    "bedrock",
    "sagemaker",
    "vertex_ai",
    "huggingface",
    "ollama",
    "openrouter",
    "ai21",
    "cloudflare",
    "databricks",
    "xai",
    "codestral",
    "cohere_chat",
    "deepinfra",
    "cerebras",
    "sambanova",
    "nvidia_nim",
    "watsonx",
    "dashscope",
    "moonshot",
    "ai21_chat",
    "ollama_chat",
    "lm_studio",
    "hosted_vllm",
    "litellm_proxy",
    "openai_like",
    "typesafe",  # not of LiteLLM: its System One API answers decisions (app/features/decisions)
}

_VENDOR_TYPO_MAP: dict[str, str] = {
    "antropic": "anthropic",
    "antrhopic": "anthropic",
    "anthropik": "anthropic",
    "opanai": "openai",
    "openai": "openai",
    "open_ai": "openai",
    "googel": "gemini",
    "google": "gemini",
    "goole": "gemini",
    "mistal": "mistral",
    "mistrel": "mistral",
    "deep_seek": "deepseek",
    "deep-seek": "deepseek",
    "togetherai": "together_ai",
    "together": "together_ai",
    "fireworks": "fireworks_ai",
    "open_router": "openrouter",
    "open-router": "openrouter",
}


async def create_vendor(request: CreateLLMVendorRequest) -> LLMVendorResponse:
    vendor_name = _normalize_vendor_name(request.vendor_name)
    model_name = _normalize_required_text(request.model_name, "model_name")
    _ensure_token_prices(request, request.modality)
    await _ensure_vendor_model_is_unique(vendor_name, model_name)

    row = await llm_vendor_dal.create_llm_vendor(
        {
            "id": str(uuid.uuid4()),
            "vendor_name": vendor_name,
            "model_name": model_name,
            "input_cost_per_million_tokens": request.input_cost_per_million_tokens or 0.0,
            "output_cost_per_million_tokens": request.output_cost_per_million_tokens or 0.0,
            "cached_input_cost_per_million_tokens": request.cached_input_cost_per_million_tokens,
            "modality": request.modality,
            "price_per_unit": request.price_per_unit,
        }
    )
    return await _to_response(row)


def _ensure_token_prices(request: CreateLLMVendorRequest | UpdateLLMVendorRequest, modality: Modality) -> None:
    if modality not in NOT_PAID_BY_TOKEN and None in (
        request.input_cost_per_million_tokens, request.output_cost_per_million_tokens,
    ):
        raise WorkflowBuilderError(
            f"The input and the output cost per million tokens are required for a model with the modality '{modality}'.",
            status_code=422,
        )


async def list_vendors() -> list[LLMVendorResponse]:
    rows = await llm_vendor_dal.list_llm_vendors()
    return [await _to_response(row) for row in rows]


async def get_vendor(vendor_id: str) -> LLMVendorResponse:
    row = await llm_vendor_dal.get_llm_vendor(vendor_id)
    if not row:
        raise WorkflowBuilderError(f"LLM vendor '{vendor_id}' not found", status_code=404)
    return await _to_response(row)


async def update_vendor(
    vendor_id: str,
    request: UpdateLLMVendorRequest,
) -> LLMVendorResponse:
    existing = await llm_vendor_dal.get_llm_vendor(vendor_id)
    if not existing:
        raise WorkflowBuilderError(f"LLM vendor '{vendor_id}' not found", status_code=404)

    modality = request.modality or existing.get("modality") or "chat"
    if existing.get("modality") in NOT_PAID_BY_TOKEN and modality not in NOT_PAID_BY_TOKEN:
        _ensure_token_prices(request, modality)

    updates = request.model_dump(exclude_none=True)
    for name in ("cached_input_cost_per_million_tokens", "price_per_unit"):  # null clears them
        if name in request.model_fields_set:
            updates[name] = getattr(request, name)
    if "vendor_name" in updates:
        updates["vendor_name"] = _normalize_vendor_name(updates["vendor_name"])
    if "model_name" in updates:
        updates["model_name"] = _normalize_required_text(updates["model_name"], "model_name")

    next_vendor_name = updates.get("vendor_name", existing["vendor_name"])
    next_model_name = updates.get("model_name", existing["model_name"])
    await _ensure_vendor_model_is_unique(next_vendor_name, next_model_name, exclude_id=vendor_id)

    updates["updated_at"] = datetime.now(UTC).isoformat()
    row = await llm_vendor_dal.update_llm_vendor(vendor_id, updates)
    if not row:
        raise WorkflowBuilderError(f"LLM vendor '{vendor_id}' not found", status_code=404)
    return await _to_response(row)


async def delete_vendor(vendor_id: str) -> None:
    deleted = await llm_vendor_dal.delete_llm_vendor(vendor_id)
    if not deleted:
        raise WorkflowBuilderError(f"LLM vendor '{vendor_id}' not found", status_code=404)


async def _ensure_vendor_model_is_unique(
    vendor_name: str,
    model_name: str,
    exclude_id: str | None = None,
) -> None:
    existing = await llm_vendor_dal.get_llm_vendor_by_name(vendor_name, model_name)
    if existing and existing.get("id") != exclude_id:
        raise WorkflowBuilderError(
            f"LLM vendor '{vendor_name} / {model_name}' already exists",
            status_code=409,
        )


def _normalize_required_text(value: str, field_name: str) -> str:
    normalized = value.strip().lower()
    if not normalized:
        raise WorkflowBuilderError(f"'{field_name}' cannot be empty", status_code=400)
    return normalized


def _normalize_vendor_name(raw: str) -> str:
    """Normalize a vendor name, auto-correcting known typos and validating
    against the set of LiteLLM-supported providers."""
    normalized = raw.strip().lower()
    if not normalized:
        raise WorkflowBuilderError("'vendor_name' cannot be empty", status_code=400)

    corrected = _VENDOR_TYPO_MAP.get(normalized, normalized)
    if corrected not in KNOWN_LITELLM_PROVIDERS:
        raise WorkflowBuilderError(
            f"Unknown LLM provider '{raw}'. "
            f"Supported providers: {', '.join(sorted(KNOWN_LITELLM_PROVIDERS))}",
            status_code=400,
        )
    return corrected


async def _to_response(row: dict) -> LLMVendorResponse:
    from app.features.llm_vendor.model_info import allowed_types  # which needs this module

    return LLMVendorResponse(
        id=row["id"],
        vendor_name=row["vendor_name"],
        model_name=row["model_name"],
        input_cost_per_million_tokens=row["input_cost_per_million_tokens"],
        output_cost_per_million_tokens=row["output_cost_per_million_tokens"],
        cached_input_cost_per_million_tokens=row.get("cached_input_cost_per_million_tokens"),
        modality=row.get("modality") or "chat",
        price_per_unit=row.get("price_per_unit"),
        allowed_types=await allowed_types(row),
        free_test=row.get("modality") in NOT_PAID_BY_TOKEN and adapter_for(row).lists_media_models,
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
    )
