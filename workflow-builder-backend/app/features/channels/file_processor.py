"""Central file processing dispatcher for uploaded attachments.

Routes each file to the appropriate handler based on its MIME type:
images, voice, Excel, PowerPoint, PDF, or Word documents.

PDF and DOCX processing is delegated to the ``documents-reader``
microservice which stores the document for iterative page-by-page
reading by the agent.
"""

import asyncio

from app.dal import storage_dal
from app.dtos.attachment_dto import AttachmentPayload
from app.features.shared_files import names
from app.utils.config import get_documents_reader_url, get_pdf_ocr_max_pages
from app.utils.logger import get_logger
from app.utils.safe_filename import sanitize_filename

logger = get_logger(__name__)

MAX_FILE_SIZE = 25 * 1024 * 1024  # 25 MB

IMAGE_MIMES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
VOICE_MIMES = {
    "audio/webm", "audio/mpeg", "audio/mp3", "audio/wav",
    "audio/ogg", "audio/x-wav", "audio/wave",
}
EXCEL_MIMES = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel",
}
PPTX_MIMES = {
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/vnd.ms-powerpoint",
}
PDF_MIMES = {"application/pdf"}
DOC_MIMES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/msword",
}

ALLOWED_MIMES = IMAGE_MIMES | VOICE_MIMES | EXCEL_MIMES | PPTX_MIMES | PDF_MIMES | DOC_MIMES


def classify_mime(mime_type: str) -> str:
    """Return a category string for the given MIME type."""
    if mime_type in IMAGE_MIMES:
        return "image"
    if mime_type in VOICE_MIMES:
        return "voice"
    if mime_type in EXCEL_MIMES:
        return "excel"
    if mime_type in PPTX_MIMES:
        return "powerpoint"
    if mime_type in PDF_MIMES:
        return "pdf"
    if mime_type in DOC_MIMES:
        return "document"
    return "unknown"


def validate_file(filename: str, content_type: str, size: int) -> None:
    """Raise ``ValueError`` if the file is not allowed."""
    if content_type not in ALLOWED_MIMES:
        raise ValueError(
            f"Unsupported file type '{content_type}'. "
            f"Allowed: images, audio, Excel, PowerPoint, PDF, Word documents."
        )
    if size > MAX_FILE_SIZE:
        raise ValueError(
            f"File too large ({size / 1024 / 1024:.1f} MB). Max {MAX_FILE_SIZE // 1024 // 1024} MB."
        )


async def process_file(
    file_bytes: bytes, filename: str, content_type: str, *, folder: str,
) -> AttachmentPayload:
    """Store a file that somebody sent to a bot, and read it at once. ``folder`` says whose it is."""
    stored = await upload_file_only(file_bytes, filename, content_type, folder=folder)
    return AttachmentPayload(**await _read(stored.model_dump(), file_bytes))


async def _process_image_ocr(file_bytes: bytes, filename: str) -> str | None:
    from app.features.channels.ocr_extractor import extract_text_from_image

    return await extract_text_from_image(file_bytes, filename)


async def _process_image_llm_ocr(
    file_bytes: bytes, filename: str, model: str, api_key: str,
    *, model_type: str = "", api_base: str = "",
) -> str | None:
    """Run image OCR via the agent's LLM (no PaddleOCR / documents-reader).

    When the model is a dedicated OCR model (``model_type == "ocr"``), the
    vendor's native OCR endpoint is called.  Otherwise we use the standard
    chat-completions vision path.
    """
    return await _extract_single_image(
        file_bytes, filename, model, api_key,
        model_type=model_type, api_base=api_base,
    )


async def _extract_single_image(
    file_bytes: bytes, filename: str, model: str, api_key: str,
    *, model_type: str = "", api_base: str = "",
) -> str | None:
    """Choose the right extractor for a single image based on model type."""
    if model_type == "ocr":
        from app.features.channels.ocr_extractor import extract_text_with_ocr_api
        return await extract_text_with_ocr_api(
            file_bytes, filename, model, api_key, api_base=api_base,
        )

    from app.features.channels.ocr_extractor import extract_text_with_llm_vision
    return await extract_text_with_llm_vision(file_bytes, filename, model, api_key, api_base=api_base)


async def _process_pdf_llm_ocr(
    file_bytes: bytes, filename: str, model: str, api_key: str,
    *, model_type: str = "", api_base: str = "",
) -> str | None:
    """Render each PDF page as an image and extract text via LLM.

    Renders pages at 150 DPI, then sends each page image to the appropriate
    extractor based on ``model_type``.  Returns concatenated text from the
    pages with ``--- Page N ---`` separators.

    Each page is a call of a model, so only the first ``PDF_OCR_MAX_PAGES``
    are read.  The text then begins with a line that says so.
    """
    from app.features.channels.pdf_pages import open_pdf

    page_texts: list[str] = []
    try:
        async with open_pdf(file_bytes) as (total, draw):
            count = min(total, get_pdf_ocr_max_pages())
            for number in range(1, count + 1):
                try:
                    text = await _extract_single_image(
                        await draw(number - 1), f"{filename}_page{number}.png", model, api_key,
                        model_type=model_type, api_base=api_base,
                    )
                except Exception as exc:
                    logger.warning("LLM OCR failed on page %d of a PDF: %s", number, type(exc).__name__)
                    text = "(extraction failed)"
                page_texts.append(f"--- Page {number} ---\n{text or '(no text extracted)'}")
    except Exception as exc:
        logger.error("PyMuPDF failed to open a PDF: %s", type(exc).__name__)
        return None

    if not page_texts:
        return None

    if count < total:
        page_texts.insert(0, (
            f"[Only the first {count} of the {total} pages of this PDF were read. "
            "Tell the user that the other pages were not read, so you do not know what they say.]"
        ))
    result = "\n\n".join(page_texts)
    logger.info(
        "LLM vision OCR extracted %d chars from %d of %d pages", len(result), count, total,
    )
    return result


async def _process_voice(file_bytes: bytes, filename: str) -> str:
    from app.features.channels.voice_transcriber import transcribe_audio

    return await transcribe_audio(file_bytes, filename)


def _process_excel(file_bytes: bytes, filename: str) -> str:
    from app.features.channels.document_extractor import extract_excel_content

    return extract_excel_content(file_bytes, filename)


def _process_powerpoint(file_bytes: bytes, filename: str) -> str:
    from app.features.channels.document_extractor import extract_powerpoint_text

    return extract_powerpoint_text(file_bytes, filename)


async def _process_pdf(
    file_bytes: bytes,
    filename: str,
    *,
    pdf_ocr_mode: str = "pymupdf",
    shared_name: str | None,
) -> tuple[str | None, int | None, str | None]:
    """Process a PDF and return ``(document_id, total_pages, shared_filename)``.

    When *pdf_ocr_mode* is ``"markitdown"`` nothing happens here: the MarkItDown
    MCP tool converts the copy on the shared volume at agent runtime.
    No documents-reader call is made and ``document_id`` stays ``None``.

    For other modes the PDF is uploaded to documents-reader for iterative
    page-by-page reading by the agent.
    """
    if pdf_ocr_mode == "markitdown":
        return None, None, shared_name

    reader_url = get_documents_reader_url()
    if not reader_url:
        logger.warning("DOCUMENTS_READER_URL not set; PDF will have no document_id")
        return None, None, None

    import httpx

    url = f"{reader_url}/pdf/upload"

    try:
        async with httpx.AsyncClient(timeout=300) as client:
            resp = await client.post(
                url,
                files={"file": (filename, file_bytes, "application/pdf")},
                data={"method": pdf_ocr_mode},
            )
            resp.raise_for_status()
            data = resp.json()
            doc_id = data["document_id"]
            pages = data["total_pages"]
            logger.info(
                "PDF uploaded to documents-reader: pages=%d, method=%s", pages, pdf_ocr_mode,
            )
            return doc_id, pages, None
    except Exception as exc:
        logger.error("documents-reader upload failed: %s", type(exc).__name__)
        return None, None, None


async def _process_document(
    file_bytes: bytes,
    filename: str,
    *,
    pdf_ocr_mode: str = "pymupdf",
    shared_name: str | None,
) -> tuple[str | None, int | None, str | None]:
    """Process a DOCX and return ``(document_id, total_pages, shared_filename)``.

    When *pdf_ocr_mode* is ``"markitdown"`` the copy on the shared volume is for
    MarkItDown, and nothing happens here.  Otherwise it is uploaded to the
    documents-reader microservice for iterative page-by-page reading.
    """
    if pdf_ocr_mode == "markitdown":
        return None, None, shared_name

    reader_url = get_documents_reader_url()
    if not reader_url:
        logger.warning("DOCUMENTS_READER_URL not set; DOCX will have no document_id")
        return None, None, None

    import httpx

    mime = (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        if filename.lower().endswith(".docx")
        else "application/msword"
    )
    url = f"{reader_url}/pdf/upload"

    try:
        async with httpx.AsyncClient(timeout=300) as client:
            resp = await client.post(
                url,
                files={"file": (filename, file_bytes, mime)},
                data={"method": pdf_ocr_mode},
            )
            resp.raise_for_status()
            data = resp.json()
            doc_id = data["document_id"]
            pages = data["total_pages"]
            logger.info(
                "DOCX uploaded to documents-reader: pages=%d", pages,
            )
            return doc_id, pages, None
    except Exception as exc:
        logger.error("documents-reader upload failed: %s", type(exc).__name__)
        return None, None, None


async def upload_file_only(
    file_bytes: bytes,
    filename: str,
    content_type: str,
    *,
    folder: str,
) -> AttachmentPayload:
    """Fast upload path: store the file and return minimal metadata.

    Uploads to the storage below ``folder``, which says whose the file is
    (see ``shared_files.whose``), copies to the shared volume, and returns an
    ``AttachmentPayload`` with only identity fields populated.
    No OCR, text extraction, or documents-reader calls are made.
    """
    filename = sanitize_filename(filename)
    file_type = classify_mime(content_type)
    upload_result = await storage_dal.upload_file(
        file_bytes, filename, content_type, folder=f"{folder}/{file_type}",
    )
    # An absolute address, because it also goes to a model. An app that opens it later asks for a new one.
    signed_url = upload_result["signed_url"]
    storage_path = upload_result["path"]

    await _share(file_bytes, storage_path, filename)

    image_url = signed_url if file_type == "image" else None

    return AttachmentPayload(
        file_url=signed_url,
        file_type=file_type,
        mime_type=content_type,
        original_name=filename,
        storage_path=storage_path,
        image_url=image_url,
    )


def needs_processing(attachment: dict) -> bool:
    """Return ``True`` when an attachment has not been processed yet.

    A "raw" attachment from ``upload_file_only`` will have no
    ``extracted_text``, ``document_id``, or ``shared_filename``.
    Images always have at least ``image_url`` set, so they only need
    processing when ``extracted_text`` is absent.
    """
    if attachment.get("extracted_text"):
        return False
    if attachment.get("document_id"):
        return False
    if attachment.get("shared_filename"):
        return False
    file_type = attachment.get("file_type", "")
    if file_type in ("image", "voice", "excel", "powerpoint", "pdf", "document"):
        return True
    return False


async def process_raw_attachment(
    attachment: dict,
    *,
    pdf_ocr_mode: str = "pymupdf",
    llm_model: str | None = None,
    llm_api_key: str | None = None,
    llm_model_type: str = "",
    llm_api_base: str = "",
) -> dict:
    """Enrich a previously uploaded raw attachment with extracted content.

    Downloads file bytes from the storage, runs the appropriate
    processing, and returns an updated attachment dict.
    """
    file_bytes = await _get_file_bytes(attachment.get("storage_path", ""))
    if file_bytes is None:
        logger.warning("Cannot retrieve the bytes of an attachment; skipping processing")
        return attachment
    return await _read(
        attachment, file_bytes, pdf_ocr_mode=pdf_ocr_mode, llm_model=llm_model, llm_api_key=llm_api_key,
        llm_model_type=llm_model_type, llm_api_base=llm_api_base,
    )


async def _read(
    attachment: dict,
    file_bytes: bytes,
    *,
    pdf_ocr_mode: str = "pymupdf",
    llm_model: str | None = None,
    llm_api_key: str | None = None,
    llm_model_type: str = "",
    llm_api_base: str = "",
) -> dict:
    """``attachment`` with what its file holds. The file tools find the file too."""
    filename = sanitize_filename(attachment.get("original_name", "file"))
    file_type = attachment.get("file_type", "")
    shared_name = await _share(file_bytes, attachment.get("storage_path"), filename)

    use_llm_ocr = pdf_ocr_mode == "llm_ocr" and llm_model
    updated = dict(attachment)

    if file_type == "image":
        if use_llm_ocr:
            updated["extracted_text"] = await _process_image_llm_ocr(
                file_bytes, filename, llm_model, llm_api_key or "",
                model_type=llm_model_type, api_base=llm_api_base,
            )
        else:
            updated["extracted_text"] = await _process_image_ocr(file_bytes, filename)

    elif file_type == "voice":
        updated["extracted_text"] = await _process_voice(file_bytes, filename)

    elif file_type == "excel":
        updated["extracted_text"] = _process_excel(file_bytes, filename)

    elif file_type == "powerpoint":
        updated["extracted_text"] = _process_powerpoint(file_bytes, filename)

    elif file_type == "pdf":
        if use_llm_ocr:
            updated["extracted_text"] = await _process_pdf_llm_ocr(
                file_bytes, filename, llm_model, llm_api_key or "",
                model_type=llm_model_type, api_base=llm_api_base,
            )
        else:
            doc_id, total_pages, shared_fname = await _process_pdf(
                file_bytes, filename, pdf_ocr_mode=pdf_ocr_mode, shared_name=shared_name,
            )
            updated["document_id"] = doc_id
            updated["total_pages"] = total_pages
            updated["shared_filename"] = shared_fname

    elif file_type == "document":
        doc_id, total_pages, shared_fname = await _process_document(
            file_bytes, filename, pdf_ocr_mode=pdf_ocr_mode, shared_name=shared_name,
        )
        updated["document_id"] = doc_id
        updated["total_pages"] = total_pages
        updated["shared_filename"] = shared_fname

    return updated


async def _get_file_bytes(storage_path: str) -> bytes | None:
    """The file as it was uploaded. Only the storage has it: what is on the shared volume can be another one."""
    if not storage_path:
        return None
    try:
        return await storage_dal.download_file(storage_path)
    except Exception as exc:
        logger.warning("Failed to download an attachment from the storage: %s", type(exc).__name__)
        return None


async def _share(file_bytes: bytes, storage_path: str | None, filename: str) -> str | None:
    """Give the MCP services an upload, under a name of its own. Returns the name, None when that failed."""
    name = names.upload_name(storage_path, filename)
    if not name:
        return None
    try:
        await asyncio.to_thread(names.put, name, file_bytes)
        return name
    except OSError as exc:
        logger.warning("Could not copy a file to the shared volume: %s", type(exc).__name__)
        return None
