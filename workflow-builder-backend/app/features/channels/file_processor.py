"""Central file processing dispatcher for uploaded attachments.

Routes each file to the appropriate handler based on its MIME type:
images, voice, Excel, PowerPoint, PDF, Word, or text documents.

PDF and DOCX processing is delegated to the ``documents-reader``
microservice which stores the document for iterative page-by-page
reading by the agent. In the mode ``auto`` everything is read here
instead, and a model only sees the pages of a PDF that are scanned.
"""

import asyncio
import os
import unicodedata
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Sequence
from contextlib import aclosing
from functools import partial
from itertools import groupby, islice
from typing import Any

from app.dal import storage_dal
from app.dtos.attachment_dto import AttachmentPayload
from app.features.channels import long_documents, office_text, pdf_pages
from app.features.guardrails.pii_guardrails import holds_back_images, with_images_held_back
from app.features.shared_files import names
from app.utils.config import get_documents_reader_url, get_pdf_ocr_max_pages
from app.utils.errors import WorkflowBuilderError
from app.utils.logger import get_logger
from app.utils.safe_filename import sanitize_filename
from app.utils.short_process import Allowance, turn_in_message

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
TEXT_TYPES = {
    ".txt": "text/plain", ".md": "text/markdown", ".csv": "text/csv", ".html": "text/html", ".htm": "text/html",
}
TEXT_MIMES = set(TEXT_TYPES.values())

ALLOWED_MIMES = IMAGE_MIMES | VOICE_MIMES | EXCEL_MIMES | PPTX_MIMES | PDF_MIMES | DOC_MIMES | TEXT_MIMES

_READ_AT_ONCE = 4  # files of a message: each is held in memory, up to ``MAX_FILE_SIZE``, until it is read
_DRAWN_AT_ONCE = 4  # pages that are drawn together, and in the mode ``auto`` also read by a model at the same time
_batches = asyncio.Semaphore(2)  # of these pages in this process: their images stay in its memory until the model has answered
_GIVE_UP_AFTER = 3  # failures in a row: a model that sees no images fails at every page
_MOST_RANGES = 20  # of pages that are named in a note. Each of them says it itself too

type AskModel = Callable[[bytes, str], Awaitable[str | None]]  # an image and its name -> its text, None when it failed


def type_of(filename: str, content_type: str) -> str:
    """The MIME type of a file. Empty for a kind of text that is not taken.

    The name decides what is a text file. Browsers do not know ``.md``, and for Windows a ``.csv`` is an Excel file.
    """
    by_name = TEXT_TYPES.get(os.path.splitext(filename)[1].lower())
    said = content_type.partition(";")[0].strip().lower()
    if by_name and (said not in ALLOWED_MIMES - TEXT_MIMES or said == "application/vnd.ms-excel"):
        return by_name
    return "" if said.startswith("text/") else content_type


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
    if mime_type in TEXT_MIMES:
        return "text"
    return "unknown"


def validate_file(filename: str, content_type: str, size: int) -> None:
    """Raise ``ValueError`` if the file is not allowed."""
    if type_of(filename, content_type) not in ALLOWED_MIMES:
        raise ValueError(
            f"Unsupported file type '{content_type}'. "
            f"Allowed: images, audio, Excel, PowerPoint, PDF, Word documents, text files (.txt, .md, .csv, .html)."
        )
    if size > MAX_FILE_SIZE:
        raise ValueError(
            f"File too large ({size / 1024 / 1024:.1f} MB). Max {MAX_FILE_SIZE // 1024 // 1024} MB."
        )


async def process_file(
    file_bytes: bytes, filename: str, content_type: str, *, folder: str,
) -> AttachmentPayload:
    """Store a file that somebody sent to a bot, and read it at once. ``folder`` says whose it is.

    No model is asked to read an image: the workflow is not chosen yet, and may hold it back. See ``read_images_left``.
    """
    stored = await upload_file_only(file_bytes, filename, content_type, folder=folder)
    return AttachmentPayload(**await _read(stored.model_dump(), file_bytes, pii_guard_config=with_images_held_back(None)))


async def read_images_left(
    attachments: list[dict[str, Any]] | None, pii_guard_config: dict[str, Any] | None,
) -> list[dict[str, Any]] | None:
    """Let a model read the images that ``process_file`` could not, if the guard of the chosen workflow allows it."""
    if not attachments or holds_back_images(pii_guard_config):
        return attachments
    from app.features.channels.ocr_extractor import extract_text_with_fallback_model

    async def read(attachment: dict[str, Any]) -> dict[str, Any]:
        if not (attachment.get("unread") and attachment.get("file_type") == "image"):
            return attachment
        file_bytes = await _get_file_bytes(attachment.get("storage_path", ""))
        if file_bytes is None:
            return {**attachment, "unread": False}  # the agent can still look at the image itself
        text = await extract_text_with_fallback_model(file_bytes, sanitize_filename(attachment.get("original_name", "file")))
        return {**attachment, "extracted_text": text, "unread": False}

    done = list(attachments)
    async with aclosing(_together([partial(read, attachment) for attachment in attachments])) as turns:
        async for index, ended in turns:
            if ended:
                done[index] = ended.result()
    return done


async def _together(
    reads: Sequence[Callable[[], Coroutine[Any, Any, dict]]],
) -> AsyncIterator[tuple[int, asyncio.Task[dict] | None]]:
    """Do these at the same time, ``_READ_AT_ONCE`` at most. Gives the number of each when it begins, and again with its
    task when that has ended. Whoever does not go on to the end has to close this, which ends all that still runs.
    """
    waiting = iter(range(len(reads)))
    running: dict[asyncio.Task[dict], int] = {}
    try:
        while True:
            for number in islice(waiting, _READ_AT_ONCE - len(running)):
                yield number, None
                running[asyncio.create_task(reads[number]())] = number
            if not running:
                return
            ended, _ = await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
            for task in sorted(ended, key=running.__getitem__):
                yield running.pop(task), task
    finally:
        for task in running:
            task.cancel()
        await asyncio.gather(*running, return_exceptions=True)


async def _process_image_ocr(file_bytes: bytes, filename: str, pii_guard_config: dict[str, Any] | None) -> str | None:
    from app.features.channels.ocr_extractor import extract_text_from_image

    return await extract_text_from_image(file_bytes, filename, pii_guard_config)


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
    allowance = Allowance()
    total = await pdf_pages.count_pages(file_bytes, allowance)
    if not total:
        logger.error("PyMuPDF failed to open a PDF")
        return None

    count = min(total, get_pdf_ocr_max_pages(), pdf_pages.MOST_PAGES)
    ask = partial(_process_image_llm_ocr, model=model, api_key=api_key, model_type=model_type, api_base=api_base)
    page_texts: list[str] = []
    async for number, text in _ask_about_pages(file_bytes, filename, range(1, count + 1), ask, allowance, at_once=1):
        text = text or "(no text extracted)" if isinstance(text, str) else "(extraction failed)"
        page_texts.append(f"--- Page {number} ---\n{text}")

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


async def _ask_about_pages(
    file_bytes: bytes, filename: str, numbers: Sequence[int], ask: AskModel, allowance: Allowance, *, at_once: int,
) -> AsyncIterator[tuple[int, str | None | Exception]]:
    """What a model reads on these pages, in their order. An exception when it was not asked or broke."""
    turns = asyncio.Semaphore(at_once)

    async def read(number: int, image: bytes | None) -> str | None:
        if image is None:
            raise ValueError("the page could not be drawn")
        async with turns:
            return await ask(image, f"{filename}_page{number}.png")

    async def read_batch(batch: Sequence[int]) -> list[str | None | BaseException]:
        async with _batches:
            images = await pdf_pages.draw_pages(file_bytes, [number - 1 for number in batch], allowance)
            return await asyncio.gather(*(read(n, images.get(n - 1)) for n in batch), return_exceptions=True)

    for start in range(0, len(numbers), _DRAWN_AT_ONCE):
        batch = numbers[start:start + _DRAWN_AT_ONCE]
        for number, text in zip(batch, await read_batch(batch), strict=True):
            if isinstance(text, Exception):
                logger.warning("LLM OCR failed on page %d of a PDF: %s", number, type(text).__name__)
            yield number, text


def _ranges(numbers: Sequence[int]) -> str:
    """``3, 7-9`` for 3, 7, 8 and 9. Of many only the first, and how many pages more."""
    runs = [[n for _, n in run] for _, run in groupby(enumerate(numbers), lambda pair: pair[1] - pair[0])]
    shown = ", ".join(str(run[0]) if len(run) == 1 else f"{run[0]}-{run[-1]}" for run in runs[:_MOST_RANGES])
    more = sum(map(len, runs[_MOST_RANGES:]))
    return f"{shown} and {more} more" if more else shown


def _compared(text: str) -> str:
    return "".join(filter(str.isalnum, unicodedata.normalize("NFKC", text).casefold()))


def _with_missed(seen: str, text: str) -> str:
    """What a model saw on a page, and the lines of the page's own text that it left out."""
    known = _compared(seen)
    missed = [line for line in text.splitlines() if (letters := _compared(line)) and letters not in known]
    return "\n".join(filter(None, [seen, *missed]))


async def _read_pdf_here(file_bytes: bytes, filename: str, ask: AskModel | None) -> tuple[list[str], str]:
    """The pages of a PDF, and lines that name those that were not read, or only their text.

    A page with text gives it for free. One that is scanned goes to the model, when there is
    one, but no more than ``PDF_OCR_MAX_PAGES`` of them: each is a call.
    """
    allowance = Allowance()
    pages, total = await pdf_pages.read_pages(file_bytes, allowance)
    if not pages:
        raise office_text.NotReadableError
    scanned = [number for number, page in enumerate(pages, 1) if page and page.scanned]
    seen: dict[int, str] = {}
    failed = 0
    if ask and scanned:
        numbers = scanned[:get_pdf_ocr_max_pages()]
        asking = _ask_about_pages(file_bytes, filename, numbers, ask, allowance, at_once=_DRAWN_AT_ONCE)
        async with aclosing(asking) as answers:
            async for number, text in answers:
                if isinstance(text, str):
                    seen[number] = text
                failed = 0 if number in seen else failed + 1
                if failed == _GIVE_UP_AFTER:
                    break

    unread, only_text = {}, {}  # in their order
    texts = []
    for number, page in enumerate(pages, 1):
        text = page.text if page else ""
        text = _with_missed(seen[number], text) if number in seen else text
        if page and page.scanned and page.has_text and number not in seen:
            only_text[number] = None
            text += "\n(only the text of this page was read, not its pictures)"
        elif page is None or page.scanned and number not in seen:
            unread[number] = None
            text += "\n(this page was not read)"
        texts.append(text or "(no text)")
    logger.info("Read a PDF of %d pages: %d by a model, %d not at all", total, len(seen), len(unread) + total - len(pages))
    note = ""
    if len(pages) < total:
        texts[-1] += "\n(the pages after this one were not read)"
        note += (
            f"[Of the {total} pages of this PDF only the first {len(pages)} were opened. "
            "Tell the user that the rest was not read, so you do not know what it says.]\n\n"
        )
    if unread:
        note += (
            f"[Of the {total} pages of this PDF, these were not read: {_ranges(list(unread))}. "
            "Tell the user that these pages were not read, so you do not know what they say.]\n\n"
        )
    if only_text:
        note += (
            f"[Only the text of these pages of this PDF was read, not their pictures: {_ranges(list(only_text))}. "
            "You do not know what the pictures show, so say so when it matters.]\n\n"
        )
    return texts, note


async def _read_here(
    attachment: dict, file_bytes: bytes, filename: str, ask: AskModel | None, room: long_documents.Room | long_documents.Place | None,
) -> dict:
    """``attachment`` with the text of a document, read without any other service, or marked as unread."""
    file_type = attachment["file_type"]
    try:
        if file_type == "pdf":
            pages, note = await _read_pdf_here(file_bytes, filename, ask)
        elif file_type == "text":
            text, note = await office_text.read_text_file(file_bytes, attachment.get("mime_type", ""))
            pages = [text]
        else:
            pages, note = await office_text.read_office(file_type, file_bytes)
        return await long_documents.fitted(attachment, pages, note, room)
    except Exception as exc:
        logger.warning("A file could not be read: %s", type(exc).__name__)
        return {**attachment, "unread": True}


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

    from app.features.channels.ocr_extractor import READER_SECONDS, reader_turn

    url = f"{reader_url}/pdf/upload"

    try:
        async with reader_turn, httpx.AsyncClient(timeout=READER_SECONDS) as client:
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

    from app.features.channels.ocr_extractor import READER_SECONDS, reader_turn

    mime = (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        if filename.lower().endswith(".docx")
        else "application/msword"
    )
    url = f"{reader_url}/pdf/upload"

    try:
        async with reader_turn, httpx.AsyncClient(timeout=READER_SECONDS) as client:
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
    content_type = type_of(filename, content_type)
    file_type = classify_mime(content_type)
    upload_result = await storage_dal.upload_file(
        # No storage has to know that a text is a web page, which a browser would run.
        file_bytes, filename, "text/plain" if file_type == "text" else content_type, folder=f"{folder}/{file_type}",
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
    if file_type in ("image", "voice", "excel", "powerpoint", "pdf", "document", "text"):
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
    room: long_documents.Room | long_documents.Place | None = None,
    pii_guard_config: dict[str, Any] | None = None,
) -> dict:
    """Enrich a previously uploaded raw attachment with extracted content.

    Downloads file bytes from the storage, runs the appropriate
    processing, and returns an updated attachment dict.  ``room`` is the
    same for all files of a message.  ``pii_guard_config`` is that of the
    agent or the workflow.
    """
    file_bytes = await _get_file_bytes(attachment.get("storage_path", ""))
    if file_bytes is None:
        logger.warning("Cannot retrieve the bytes of an attachment; skipping processing")
        return {**attachment, "unread": True} if _is_read_here(attachment, pdf_ocr_mode) else attachment
    return await _read(
        attachment, file_bytes, pdf_ocr_mode=pdf_ocr_mode, llm_model=llm_model, llm_api_key=llm_api_key,
        llm_model_type=llm_model_type, llm_api_base=llm_api_base, room=room,
        pii_guard_config=pii_guard_config,
    )


def _is_read_here(attachment: dict, pdf_ocr_mode: str) -> bool:
    """A text file is, in every mode."""
    file_type = attachment.get("file_type")
    return file_type == "text" or pdf_ocr_mode == "auto" and file_type not in ("image", "voice")


class FileNotReadError(WorkflowBuilderError):
    """A file that a request needs could not be read."""

    def __init__(self, name: str) -> None:
        super().__init__(f"The file {name!r} could not be read. Please attach it again, or leave it out.", 422)


async def read_files(
    attachments: list[dict[str, Any]], to_read: Sequence[int], options: dict[str, Any],
    read: Callable[..., Awaitable[dict]] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Read these of the ``attachments`` at the same time, and put each in its place there as soon as it is read.

    ``options`` are those of ``reading_options``, and ``read`` is ``process_raw_attachment`` unless it is given. Yields
    a ``doc_progress`` and a ``doc_done`` event for each file, with its ``index`` in ``attachments``. The first error
    ends all others: see ``_together``.
    """
    read = read or process_raw_attachment
    turn = asyncio.Lock()

    async def read_one(index: int, place: long_documents.Place) -> dict:
        turn_in_message.set(turn)  # this is a task of its own
        try:
            return await read(attachments[index], **options | {"room": place})
        finally:
            place.over.set()

    places = options["room"].places(len(to_read))
    async with aclosing(_together([partial(read_one, *one) for one in zip(to_read, places, strict=True)])) as turns:
        async for number, ended in turns:
            index = to_read[number]
            name = attachments[index].get("original_name", "file")
            if ended:
                attachments[index] = ended.result()
                yield {"type": "doc_done", "filename": name, "index": index}
            else:
                yield {
                    "type": "doc_progress", "filename": name, "index": index, "step": "processing", "progress": 0,
                    "method": options["pdf_ocr_mode"],
                }


async def read_new_files(
    attachments: list[dict[str, Any]],
    reader_id: str | None,
    mode: str | None,
    guard: dict[str, Any] | None,
    *,
    keep_unreadable: bool,
    channel_id: str | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Read the files of a message that are not read yet, for a run of ``reader_id``: ``whose.check_read`` first.

    ``mode`` and ``guard`` go to ``reading_options``. Yields a ``doc_progress`` and a ``doc_done`` event for each file,
    and last ``{"type": "read", "attachments": [...]}``: all of them, in their order. A file that cannot be read stays
    as it was when ``keep_unreadable``, else ``FileNotReadError`` names it. Close this when you do not go on to the end.
    """
    from app.features.shared_files import whose
    from app.features.workflow.pdf_policy import reading_options

    to_read = [index for index, attachment in enumerate(attachments) if needs_processing(attachment)]
    read = list(attachments)
    if to_read:
        whose.check_read(attachments, reader_id, channel_id)
        options = await reading_options(mode, guard)

        async def read_or_keep(attachment: dict[str, Any], **options: Any) -> dict[str, Any]:
            try:
                return await process_raw_attachment(attachment, **options)
            except Exception as exc:
                logger.warning("Failed to process an attachment: %s", type(exc).__name__)
                if not keep_unreadable:
                    raise FileNotReadError(str(attachment.get("original_name", "file"))) from exc
                return attachment

        async with aclosing(read_files(read, to_read, options, read_or_keep)) as events:
            async for event in events:
                yield event
    yield {"type": "read", "attachments": read}


async def _read(
    attachment: dict,
    file_bytes: bytes,
    *,
    pdf_ocr_mode: str = "pymupdf",
    llm_model: str | None = None,
    llm_api_key: str | None = None,
    llm_model_type: str = "",
    llm_api_base: str = "",
    room: long_documents.Room | long_documents.Place | None = None,
    pii_guard_config: dict[str, Any] | None = None,
) -> dict:
    """``attachment`` with what its file holds. The file tools find the file too."""
    filename = sanitize_filename(attachment.get("original_name", "file"))
    file_type = attachment.get("file_type", "")
    shared_name = await _share(file_bytes, attachment.get("storage_path"), filename)

    use_llm_ocr = pdf_ocr_mode in ("llm_ocr", "auto") and llm_model
    updated = dict(attachment)

    if _is_read_here(attachment, pdf_ocr_mode):
        ask = use_llm_ocr and partial(
            _process_image_llm_ocr, model=llm_model, api_key=llm_api_key or "",
            model_type=llm_model_type, api_base=llm_api_base,
        )
        return await _read_here(updated, file_bytes, filename, ask or None, room)

    if file_type == "image":
        if use_llm_ocr:
            updated["extracted_text"] = await _process_image_llm_ocr(
                file_bytes, filename, llm_model, llm_api_key or "",
                model_type=llm_model_type, api_base=llm_api_base,
            )
        else:
            updated["extracted_text"] = await _process_image_ocr(file_bytes, filename, pii_guard_config)
        if not updated["extracted_text"] and holds_back_images(pii_guard_config):
            updated["unread"] = True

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
