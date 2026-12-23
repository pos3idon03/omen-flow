"""The free test of an image or a video model, and one image as a sample."""

import time
from typing import Any

from langchain_core.messages import HumanMessage

from app.features.llm_vendor import openrouter_media
from app.features.llm_vendor.model_info import media_kind
from app.features.llm_vendor.pricing_manager import charge_of, price_per_image
from app.features.observability.activity_manager import extract_usage_details
from app.features.workflow.llm_provider import vendor_and_name
from app.graph.nodes.agent_node.llm_setup import build_llm
from app.utils.errors import IMAGE_UNUSABLE, ImageNotMadeError, LLMConnectionError, WorkflowBuilderError
from app.utils.llm_compat import adapter_for
from app.utils.llm_compat.openrouter_image import check_key
from app.utils.logger import get_logger
from app.utils.model_calls import counted_as
from app.utils.model_errors import name_for_logs, sentence_about

logger = get_logger(__name__)

_SAMPLE = "A red bicycle on a white background"


async def test_without_drawing(row: dict[str, Any]) -> dict[str, Any] | None:
    """Whether the key works and the model exists. None for a model that this cannot be told of: it is no image or video
    model, or its vendor has no lists of them."""
    kind = await media_kind(row)
    if not kind or not adapter_for(row).lists_media_models:
        return None
    start = time.perf_counter()
    try:
        await check_key(row.get("api_key"), row.get("base_url"))
    except WorkflowBuilderError as exc:
        raise LLMConnectionError(exc.message) from None
    models = await (openrouter_media.image_models() if kind == "image" else openrouter_media.video_models())
    name = vendor_and_name(row)[1]
    if not models:
        raise LLMConnectionError(f"The key works, but the list of {kind} models cannot be read now. Please try again later.")
    if name.lower() not in models:
        raise LLMConnectionError(f"The key works, but the provider has no {kind} model '{name}'. Please check its name.")
    return {
        "status": "ok", "message": "The key works and the model exists. Nothing was generated.",
        "latency_ms": round((time.perf_counter() - start) * 1000, 1),
    }


@counted_as("connection_test")
async def draw_sample(row: dict[str, Any]) -> dict[str, Any]:
    """One image as an agent would get it, at the least cost. It is paid, and not stored."""
    if await media_kind(row) != "image":
        raise WorkflowBuilderError("Only an image model can make a sample image.", status_code=422)
    adapter = adapter_for(row)
    vendor, name = vendor_and_name(row)
    if adapter.lists_media_models:
        models = await openrouter_media.image_models()
        if not models:
            raise WorkflowBuilderError(
                "The list of image models cannot be read now, so the cheapest options are not known. Please try again later.",
                status_code=422,
            )
        if name.lower() not in models:
            raise WorkflowBuilderError(
                f"'{name}' is not in the list of image models of its provider, so its cheapest options are not known. "
                "Please check its name.", status_code=422,
            )
    start = time.perf_counter()
    try:
        llm = await build_llm(row, is_image_model=True, cheapest=True)
        reply = adapter.normalize_reply(await llm.ainvoke([HumanMessage(_SAMPLE)]))
    except WorkflowBuilderError:
        raise
    except Exception as exc:
        logger.warning("No sample image: %s", name_for_logs(exc))
        raise ImageNotMadeError(sentence_about(exc) or "The AI provider could not make it.") from None
    latency_ms = round((time.perf_counter() - start) * 1000, 1)
    image = next((url for url in map(_url, reply.additional_kwargs.get("images") or []) if url.startswith("data:image/")), None)
    if not image:
        raise ImageNotMadeError(IMAGE_UNUSABLE)
    cost = (await extract_usage_details(reply, vendor, name))["total_cost"]
    # 0 also stands for a price that nobody knows.
    known = cost or charge_of(vendor, reply.response_metadata) or await price_per_image(vendor, name) is not None
    return {"image": image, "cost_usd": cost if known else None, "latency_ms": latency_ms}


def _url(image: Any) -> str:
    place = image.get("image_url") if isinstance(image, dict) else None
    return str((place.get("url") if isinstance(place, dict) else place) or "")
