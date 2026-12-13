"""Central file processing dispatcher for uploaded attachments.

Routes each file to the appropriate handler based on its MIME type:
images, voice, Excel, PowerPoint, PDF, or Word documents.

PDF and DOCX processing is delegated to the ``documents-reader``
microservice which stores the document for iterative page-by-page
reading by the agent.
"""

import os

from app.dal import storage_dal
from app.dtos.attachment_dto import AttachmentPayload
from app.utils.config import get_documents_reader_url, get_shared_files_dir
from app.utils.logger import get_logger
from app.utils.safe_filename import sanitize_filename, sanitize_for_mcp

logger = get_logger(__name__)

SHARED_VOLUME_DIR = get_shared_files_dir()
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
    file_bytes: bytes,
    filename: str,
    content_type: str,
    *,
    pdf_ocr_mode: str = "pymupdf",
    llm_model: str | None = None,
    llm_api_key: str | None = None,
    llm_model_type: str = "",
    llm_api_base: str = "",
) -> AttachmentPayload:
    """Upload a file to storage and process it according to its type.

    For PDFs the file is uploaded to the documents-reader microservice which
    stores it for iterative reading; no text is extracted at upload time.

    When ``pdf_ocr_mode`` is ``"llm_ocr"`` and ``llm_model`` is provided,
    both images and PDFs are processed by the agent's own LLM via vision,
    bypassing PaddleOCR / PyMuPDF / documents-reader entirely.

    If ``llm_model_type`` is ``"ocr"``, the vendor's dedicated OCR API is
    called instead of the chat completions endpoint.

    Returns a fully populated ``AttachmentPayload``.
    """
    filename = sanitize_filename(filename)
    file_type = classify_mime(content_type)
    folder = file_type
    upload_result = await storage_dal.upload_file(
        file_bytes, filename, content_type, folder=folder,
    )
    signed_url = upload_result["signed_url"]
    storage_path = upload_result["path"]

    extracted_text: str | None = None
    ocr_text: str | None = None
    image_url: str | None = None
    document_id: str | None = None
    total_pages: int | None = None
    shared_fname: str | None = None

    use_llm_ocr = pdf_ocr_mode == "llm_ocr" and llm_model

    if file_type == "image":
        image_url = signed_url
        if use_llm_ocr:
            extracted_text = await _process_image_llm_ocr(
                file_bytes, filename, llm_model, llm_api_key or "",
                model_type=llm_model_type, api_base=llm_api_base,
            )
        else:
            extracted_text = await _process_image_ocr(file_bytes, filename)

    elif file_type == "voice":
        extracted_text = await _process_voice(file_bytes, filename)

    elif file_type == "excel":
        extracted_text = _process_excel(file_bytes, filename)

    elif file_type == "powerpoint":
        extracted_text = _process_powerpoint(file_bytes, filename)

    elif file_type == "pdf":
        if use_llm_ocr:
            extracted_text = await _process_pdf_llm_ocr(
                file_bytes, filename, llm_model, llm_api_key or "",
                model_type=llm_model_type, api_base=llm_api_base,
            )
        else:
            document_id, total_pages, shared_fname = await _process_pdf(
                file_bytes, filename, pdf_ocr_mode=pdf_ocr_mode,
            )

    elif file_type == "document":
        document_id, total_pages, shared_fname = await _process_document(
            file_bytes, filename, pdf_ocr_mode=pdf_ocr_mode,
        )

    return AttachmentPayload(
        file_url=signed_url,
        file_type=file_type,
        mime_type=content_type,
        original_name=filename,
        extracted_text=extracted_text,
        ocr_text=ocr_text,
        image_url=image_url,
        storage_path=storage_path,
        document_id=document_id,
        total_pages=total_pages,
        shared_filename=shared_fname,
    )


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

    Uses PyMuPDF to render pages at 150 DPI, then sends each page image
    to the appropriate extractor based on ``model_type``.  Returns
    concatenated text from all pages with ``--- Page N ---`` separators.
    """
    import fitz

    _copy_to_shared_volume(file_bytes, filename)

    try:
        doc = fitz.open(stream=file_bytes, filetype="pdf")
    except Exception as exc:
        logger.error("PyMuPDF failed to open %s: %s", filename, exc)
        return None

    page_texts: list[str] = []
    for page_idx in range(len(doc)):
        try:
            page = doc[page_idx]
            pix = page.get_pixmap(dpi=150)
            img_bytes = pix.tobytes("png")
            page_filename = f"{filename}_page{page_idx + 1}.png"
            text = await _extract_single_image(
                img_bytes, page_filename, model, api_key,
                model_type=model_type, api_base=api_base,
            )
            if text:
                page_texts.append(f"--- Page {page_idx + 1} ---\n{text}")
            else:
                page_texts.append(f"--- Page {page_idx + 1} ---\n(no text extracted)")
        except Exception as exc:
            logger.warning("LLM OCR failed on page %d of %s: %s", page_idx + 1, filename, exc)
            page_texts.append(f"--- Page {page_idx + 1} ---\n(extraction failed)")

    doc.close()

    if not page_texts:
        return None

    result = "\n\n".join(page_texts)
    logger.info(
        "LLM vision OCR extracted %d chars from %d pages of %s",
        len(result), len(page_texts), filename,
    )
    return result


async def _process_voice(file_bytes: bytes, filename: str) -> str:
    from app.features.channels.voice_transcriber import transcribe_audio

    return await transcribe_audio(file_bytes, filename)


def _process_excel(file_bytes: bytes, filename: str) -> str:
    from app.features.channels.document_extractor import extract_excel_content

    _copy_to_shared_volume(file_bytes, filename)
    return extract_excel_content(file_bytes, filename)


def _process_powerpoint(file_bytes: bytes, filename: str) -> str:
    from app.features.channels.document_extractor import extract_powerpoint_text

    _copy_to_shared_volume(file_bytes, filename)
    return extract_powerpoint_text(file_bytes, filename)


async def _process_pdf(
    file_bytes: bytes,
    filename: str,
    *,
    pdf_ocr_mode: str = "pymupdf",
) -> tuple[str | None, int | None, str | None]:
    """Process a PDF and return ``(document_id, total_pages, shared_filename)``.

    When *pdf_ocr_mode* is ``"markitdown"`` the PDF is only copied to the
    shared volume so the MarkItDown MCP tool can convert it at agent runtime.
    No documents-reader call is made and ``document_id`` stays ``None``.

    For other modes the PDF is uploaded to documents-reader for iterative
    page-by-page reading by the agent.
    """
    _copy_to_shared_volume(file_bytes, filename)
    safe_name = sanitize_for_mcp(filename)

    if pdf_ocr_mode == "markitdown":
        logger.info(
            "PDF '%s' prepared for MarkItDown processing on shared volume",
            filename,
        )
        return None, None, safe_name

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
                "PDF '%s' uploaded to documents-reader: document_id=%s, pages=%d, method=%s",
                filename, doc_id, pages, pdf_ocr_mode,
            )
            return doc_id, pages, None
    except Exception as exc:
        logger.error("documents-reader upload failed for %s: %s", filename, exc)
        return None, None, None


async def _process_document(
    file_bytes: bytes,
    filename: str,
    *,
    pdf_ocr_mode: str = "pymupdf",
) -> tuple[str | None, int | None, str | None]:
    """Process a DOCX and return ``(document_id, total_pages, shared_filename)``.

    When *pdf_ocr_mode* is ``"markitdown"`` the file is only copied to the
    shared volume for MarkItDown processing.  Otherwise it is uploaded to the
    documents-reader microservice for iterative page-by-page reading.
    """
    _copy_to_shared_volume(file_bytes, filename)
    safe_name = sanitize_for_mcp(filename)

    if pdf_ocr_mode == "markitdown":
        logger.info(
            "DOCX '%s' prepared for MarkItDown processing on shared volume",
            filename,
        )
        return None, None, safe_name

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
                "DOCX '%s' uploaded to documents-reader: document_id=%s, pages=%d",
                filename, doc_id, pages,
            )
            return doc_id, pages, None
    except Exception as exc:
        logger.error("documents-reader upload failed for %s: %s", filename, exc)
        return None, None, None


async def upload_file_only(
    file_bytes: bytes,
    filename: str,
    content_type: str,
) -> AttachmentPayload:
    """Fast upload path: store the file and return minimal metadata.

    Validates, uploads to Supabase Storage, copies to the shared volume,
    and returns an ``AttachmentPayload`` with only identity fields populated.
    No OCR, text extraction, or documents-reader calls are made.
    """
    filename = sanitize_filename(filename)
    file_type = classify_mime(content_type)
    folder = file_type
    upload_result = await storage_dal.upload_file(
        file_bytes, filename, content_type, folder=folder,
    )
    signed_url = upload_result["signed_url"]
    storage_path = upload_result["path"]

    _copy_to_shared_volume(file_bytes, filename)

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

    Downloads file bytes from Supabase Storage (or the shared volume),
    runs the appropriate processing, and returns an updated attachment dict.
    """
    storage_path = attachment.get("storage_path", "")
    filename = sanitize_filename(attachment.get("original_name", "file"))
    file_type = attachment.get("file_type", "")
    content_type = attachment.get("mime_type", "application/octet-stream")

    file_bytes = await _get_file_bytes(storage_path, filename)
    if file_bytes is None:
        logger.warning("Cannot retrieve bytes for %s; skipping processing", filename)
        return attachment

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
                file_bytes, filename, pdf_ocr_mode=pdf_ocr_mode,
            )
            updated["document_id"] = doc_id
            updated["total_pages"] = total_pages
            updated["shared_filename"] = shared_fname

    elif file_type == "document":
        doc_id, total_pages, shared_fname = await _process_document(
            file_bytes, filename, pdf_ocr_mode=pdf_ocr_mode,
        )
        updated["document_id"] = doc_id
        updated["total_pages"] = total_pages
        updated["shared_filename"] = shared_fname

    return updated


async def _get_file_bytes(storage_path: str, filename: str) -> bytes | None:
    """Retrieve file bytes from the shared volume or Supabase Storage."""
    safe_name = sanitize_filename(filename)
    shared_path = os.path.join(SHARED_VOLUME_DIR, safe_name)
    if os.path.isfile(shared_path):
        try:
            with open(shared_path, "rb") as f:
                return f.read()
        except Exception as exc:
            logger.warning("Failed to read from shared volume %s: %s", shared_path, exc)

    if storage_path:
        try:
            return await storage_dal.download_file(storage_path)
        except Exception as exc:
            logger.warning("Failed to download from storage %s: %s", storage_path, exc)

    return None


def _copy_to_shared_volume(file_bytes: bytes, filename: str) -> None:
    """Copy a file to the shared volume so MCP servers and download tools can access it.

    Uses ``sanitize_for_mcp`` so the on-disk name matches what MCP services
    (Word, PowerPoint, Excel) will look up after applying their own sanitization.
    """
    try:
        safe_name = sanitize_for_mcp(filename)
        os.makedirs(SHARED_VOLUME_DIR, exist_ok=True)
        dest = os.path.join(SHARED_VOLUME_DIR, safe_name)
        with open(dest, "wb") as f:
            f.write(file_bytes)
        logger.info("Copied file to shared volume: %s", dest)
    except Exception as e:
        logger.warning("Could not copy file to shared volume: %s", e)
