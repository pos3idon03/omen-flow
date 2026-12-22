"""OCR extraction for images via the documents-reader microservice with LLM vision fallback.

Delegates PaddleOCR to the documents-reader service over HTTP so the backend
image stays lightweight.  Falls back to a vision-capable LLM when the
documents-reader call fails or is unavailable.
"""

import asyncio
import base64
import os
from typing import Any
from weakref import WeakKeyDictionary

from app.features.guardrails.pii_guardrails import holds_back_images
from app.utils.config import get_documents_reader_url
from app.utils.logger import get_logger
from app.utils.model_calls import counted_answer, counted_as

logger = get_logger(__name__)

OCR_ENABLED = os.getenv("OCR_ENABLED", "true").lower() in ("true", "1", "yes")
OCR_FALLBACK_MODEL = os.getenv("OCR_FALLBACK_MODEL", "")
MAX_OCR_CHARS = 50_000

READER_SECONDS = 300  # for a request to the documents-reader, and before that for the wait for its turn


class _ReaderTurn:
    """The documents-reader reads one file after the other, and waiting there would count as time of the request.

    Each event loop has a turn of its own: an image of a knowledge base is read in a second one while the first stands
    still, and could never give its turn back. ``TimeoutError`` when it does not come in time.
    """

    def __init__(self) -> None:
        self._turns: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = WeakKeyDictionary()

    def _turn(self) -> asyncio.Semaphore:
        return self._turns.setdefault(asyncio.get_running_loop(), asyncio.Semaphore(1))

    async def __aenter__(self) -> None:
        async with asyncio.timeout(READER_SECONDS):
            await self._turn().acquire()

    async def __aexit__(self, *_: object) -> None:
        self._turn().release()


reader_turn = _ReaderTurn()

_EXT_TO_MIME = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg",
    "png": "image/png", "gif": "image/gif",
    "webp": "image/webp", "bmp": "image/bmp",
    "tiff": "image/tiff", "tif": "image/tiff",
}


async def extract_text_from_image(
    file_bytes: bytes, filename: str, pii_guard_config: dict[str, Any] | None = None,
) -> str | None:
    """Run OCR on an image and return the extracted text.

    Calls the documents-reader ``/ocr/image`` endpoint first; falls back to
    a vision-capable LLM if that fails, unless the guard holds back images.
    Returns ``None`` when OCR is disabled or both methods fail.
    """
    if not OCR_ENABLED:
        return None

    text = await _ocr_via_documents_reader(file_bytes, filename)
    if text or holds_back_images(pii_guard_config):
        return text

    return await extract_text_with_fallback_model(file_bytes, filename)


async def extract_text_with_fallback_model(file_bytes: bytes, filename: str) -> str | None:
    """Only the second step of ``extract_text_from_image``. Its caller has asked the guard."""
    return await _ocr_with_llm_fallback(file_bytes, filename) if OCR_ENABLED else None


async def _ocr_via_documents_reader(file_bytes: bytes, filename: str) -> str | None:
    """POST the image to documents-reader /ocr/image and return extracted text."""
    reader_url = get_documents_reader_url()
    if not reader_url:
        logger.warning("DOCUMENTS_READER_URL not set; skipping remote OCR")
        return None

    import httpx

    ext = os.path.splitext(filename)[1].lstrip(".").lower()
    content_type = _EXT_TO_MIME.get(ext, "image/png")
    url = f"{reader_url}/ocr/image"

    try:
        async with reader_turn, httpx.AsyncClient(timeout=READER_SECONDS) as client:
            resp = await client.post(
                url,
                files={"file": (filename, file_bytes, content_type)},
            )
            resp.raise_for_status()
            data = resp.json()
            text = (data.get("extracted_text") or "").strip()
            if text:
                logger.info(
                    "documents-reader OCR extracted %d chars", len(text),
                )
            return text or None
    except Exception as exc:
        logger.warning("documents-reader OCR failed: %s", type(exc).__name__)
        return None


_LLM_OCR_PROMPT = (
    "Extract ALL text from this document image verbatim. "
    "Preserve the original layout, line breaks, and structure as closely as possible. "
    "Return only the extracted text, no commentary."
)


@counted_as("document_reading")
async def extract_text_with_llm_vision(
    file_bytes: bytes,
    filename: str,
    model: str,
    api_key: str,
    api_base: str = "",
) -> str | None:
    """Extract text from an image using a specific vision-capable LLM.

    Unlike ``_ocr_with_llm_fallback`` (which reads model from env vars),
    this accepts an explicit ``model``, ``api_key`` and ``api_base`` so the
    caller can route to whichever LLM the agent has configured.
    ``None`` when it failed, and empty when the image has no text.
    """
    try:
        import litellm

        from app.features.workflow.llm_provider import check_model_address, key_for

        check_model_address(model, api_base)
        data_uri = _encode_image_data_uri(file_bytes, filename)
        response = await counted_answer(model, litellm.acompletion(
            model=model,
            api_key=key_for(api_base, api_key),
            api_base=api_base if "://" in api_base else None,  # for Vertex AI it can be a location
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": _LLM_OCR_PROMPT},
                        {"type": "image_url", "image_url": {"url": data_uri, "detail": "high"}},
                    ],
                }
            ],
            temperature=0.0,
            max_tokens=4096,
        ))

        text = response.choices[0].message.content or ""
        text = text.strip()
        if len(text) > MAX_OCR_CHARS:
            text = text[:MAX_OCR_CHARS] + "\n... (truncated)"

        if text:
            logger.info(
                "LLM vision OCR (%s) extracted %d chars", model, len(text),
            )
        return text

    except Exception as exc:
        logger.warning("LLM vision OCR failed (%s): %s", model, type(exc).__name__)
        return None


def _encode_image_data_uri(file_bytes: bytes, filename: str) -> str:
    """Encode image bytes as a base64 data-URI suitable for LLM vision APIs."""
    b64 = base64.b64encode(file_bytes).decode("ascii")
    ext = os.path.splitext(filename)[1].lstrip(".").lower()
    mime_map = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "gif": "gif", "webp": "webp"}
    mime_subtype = mime_map.get(ext, "png")
    return f"data:image/{mime_subtype};base64,{b64}"


async def extract_text_with_ocr_api(
    file_bytes: bytes,
    filename: str,
    model: str,
    api_key: str,
    api_base: str = "",
) -> str | None:
    """Extract text using a vendor's dedicated OCR endpoint (e.g. Mistral ``/v1/ocr``).

    Unlike ``extract_text_with_llm_vision`` which calls the chat completions
    API, this function calls the vendor's native OCR route directly via
    ``httpx``.  The image is sent as a base64 data-URI.
    ``None`` when it failed, and empty when the image has no text.
    """
    import httpx

    from app.features.workflow.llm_provider import check_model_address, check_model_key

    vendor = model.split("/", 1)[0]
    if not api_base and vendor != "mistral":
        logger.warning("The OCR model %s has no address, so it is not asked", model)
        return None  # the address below is Mistral's, and the key is not
    base_url = (api_base or "https://api.mistral.ai").rstrip("/").removesuffix("/v1")
    model_name = model.split("/", 1)[-1] if "/" in model else model
    url = f"{base_url}/v1/ocr"

    b64_uri = _encode_image_data_uri(file_bytes, filename)

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model_name,
        "document": {
            "type": "image_url",
            "image_url": b64_uri,
        },
    }

    try:
        check_model_address(vendor, api_base)
        check_model_key(api_key)
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()

        page_texts: list[str] = []
        for page in data.get("pages", []):
            md = page.get("markdown", "")
            if md:
                page_texts.append(md)

        text = "\n\n".join(page_texts).strip()
        if len(text) > MAX_OCR_CHARS:
            text = text[:MAX_OCR_CHARS] + "\n... (truncated)"

        if text:
            logger.info(
                "OCR API (%s) extracted %d chars", model, len(text),
            )
        return text

    except Exception as exc:
        logger.warning("OCR API extraction failed (%s): %s", model, type(exc).__name__)
        return None


async def _ocr_with_llm_fallback(file_bytes: bytes, filename: str) -> str | None:
    """Extract text by asking the platform's default LLM to read the image.

    Uses ``litellm.acompletion`` with a base64-encoded image so it works
    with any vision-capable provider (Gemini, OpenAI, Anthropic, etc.).
    """
    model = OCR_FALLBACK_MODEL
    if not model:
        model = os.getenv("OCR_LLM_MODEL", "")
    if not model:
        logger.info("No OCR fallback model configured; skipping LLM OCR")
        return None

    return await extract_text_with_llm_vision(file_bytes, filename, model, api_key="") or None
