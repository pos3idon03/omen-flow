"""What kind of model an entry of the LLM vendors is, which types its configs may have, and what its provider says of it."""

import asyncio
from typing import Any, Literal

from app.dtos.llm_vendor_dto import LLMVendorModelInfoResponse, Modality
from app.features.llm_vendor import openrouter_media, pricing_manager
from app.features.llm_vendor.openrouter_prices import get_prices
from app.features.llm_vendor.similar_name import similar_name
from app.features.llm_vendor.vendor_manager import _normalize_required_text, _normalize_vendor_name
from app.features.workflow.llm_provider import vendor_and_name
from app.utils.errors import WorkflowBuilderError
from app.utils.llm_compat import adapter_for
from app.utils.logger import get_logger

logger = get_logger(__name__)

_CHAT_TYPES = ["read_only", "reasoning", "vision", "code", "action"]
# The first is the default. A model of type "ocr" is asked at an API of its own, so no chat model has it.
_TYPES: dict[str, list[str]] = {
    "chat": _CHAT_TYPES, "image": ["image_generation"],
    **{kind: [kind] for kind in ("video", "embedding", "audio", "ocr", "decision")},
}


async def allowed_types(entry: dict[str, Any]) -> list[str]:
    """The types that an LLM config of this entry of the LLM vendors may have."""
    modality = entry.get("modality") or "chat"
    if modality != "image" or not adapter_for(entry).lists_media_models:
        return _TYPES[modality]
    return _types_of(modality, await _can_chat_too(entry["vendor_name"], entry["model_name"]))


async def _can_chat_too(vendor: str, name: str) -> bool | None:
    """Whether this image model, of a vendor with a list, also writes. None while nobody knows: the list cannot be read
    now, or does not have the model."""
    model = (await openrouter_media.image_models()).get(_name_at_provider(vendor, name))
    return model.writes_text if model else None


def _name_at_provider(vendor: str, name: str) -> str:
    return vendor_and_name({"vendor_name": vendor, "name": name})[1].lower()


async def check_type(entry: dict[str, Any], kind: str) -> None:
    allowed = await allowed_types(entry)
    if kind not in allowed:
        raise WorkflowBuilderError(
            f"'{entry['model_name']}' has the modality '{entry.get('modality') or 'chat'}' in LLM Vendors, so its type can only be "
            f"{' or '.join(allowed)}, and not {kind}. If the modality is wrong, please correct it in LLM Vendors.",
            status_code=422,
        )


async def media_kind(config: dict[str, Any]) -> Literal["image", "video"] | None:
    """What the model of an LLM config makes, when it cannot chat: by the type, and for a type of a chat model, which an
    older config can have, by the LLM vendors."""
    kind = config.get("type") or _CHAT_TYPES[0]
    if kind not in _CHAT_TYPES:
        return {"image_generation": "image", "video": "video"}.get(kind)
    vendor, name = config.get("vendor_name") or "", config.get("name") or ""
    if not vendor or not name:
        return None
    try:
        entry = await pricing_manager.entry_of(vendor.lower(), _name_at_provider(vendor, name)) or {}
    except Exception as exc:  # as without an entry
        logger.warning("The modality of a model was not read: %s", type(exc).__name__)
        return None
    if entry.get("modality") == "video":
        return "video"
    if entry.get("modality") == "image" and adapter_for(entry).lists_media_models:
        return "image" if await _can_chat_too(vendor, name) is False else None
    return None


def _types_of(modality: str, can_chat_too: bool | None) -> list[str]:
    """What nobody knows of an image model is not refused."""
    return _TYPES[modality] + (_CHAT_TYPES if modality == "image" and can_chat_too is not False else [])


async def get_model_info(vendor_name: str, modality: Modality, model_name: str) -> LLMVendorModelInfoResponse:
    """What the form fills in for this model. A model that is not of the ``modality`` that was chosen says what it is."""
    vendor, model = _normalize_vendor_name(vendor_name), _normalize_required_text(model_name, "model_name")
    price = await pricing_manager.get_model_price(vendor, model) if modality in ("chat", "embedding") else None
    if not adapter_for({"vendor_name": vendor}).lists_media_models:
        return _info(None, None, modality, has_list=False, price=price)

    name = _name_at_provider(vendor, model)
    images, videos, chats = await asyncio.gather(
        openrouter_media.image_models(), openrouter_media.video_models(), get_prices(),
    )
    lists = {"image": images, "video": videos, "chat": chats}
    kinds = [kind for kind, models in lists.items() if name in models]
    if "image" in kinds and "chat" not in kinds and images[name].writes_text:
        kinds.append("chat")
    if not kinds:
        # Its models for embeddings, audio and so on are in none of the three.
        is_known = modality in lists and all(lists.values())
        info = _info(False if is_known else None, None, modality, price=price)
        if modality in ("image", "video"):
            info.suggested_model = similar_name(name, lists[modality], with_maker=True)
        return info

    actual = modality if modality in kinds else kinds[0]
    if actual == "chat":
        return _info(True, actual, actual, price=price or await pricing_manager.get_model_price(vendor, model))
    found = lists[actual][name]
    info = _info(True, actual, actual, found)
    info.prices = await openrouter_media.image_prices(name, found) if actual == "image" else list(found.prices)
    return info


def _info(
    found: bool | None, actual: Modality | None, modality: Modality, model: openrouter_media.MediaModel | None = None,
    *, has_list: bool = True, price: Any = None,
) -> LLMVendorModelInfoResponse:
    return LLMVendorModelInfoResponse(
        has_list=has_list, found=found, actual_modality=actual,
        allowed_types=_types_of(modality, (model.writes_text if model else None) if has_list else False),
        options=list(model.options) if model else [], **(price.model_dump() if price else {}),
    )
