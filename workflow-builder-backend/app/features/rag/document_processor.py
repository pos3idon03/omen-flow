"""Document parsing and chunking for the RAG pipeline.

Supports PDF, Markdown, CSV, Excel, PowerPoint, Word, and image files.
Reuses the existing ``document_extractor`` for rich-format text
extraction and ``ocr_extractor`` for images.
"""

import csv
import io
import re
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

SUPPORTED_MIME_TYPES: set[str] = {
    "application/pdf",
    "text/markdown",
    "text/csv",
    "text/plain",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/vnd.ms-powerpoint",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/msword",
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
}

_EXCEL_MIMES = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel",
}
_PPTX_MIMES = {
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/vnd.ms-powerpoint",
}
_DOCX_MIMES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/msword",
}
_IMAGE_MIMES = {"image/jpeg", "image/png", "image/gif", "image/webp"}

MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB


def validate_rag_file(content_type: str, file_size: int) -> str | None:
    """Return an error message if the file is not acceptable, else None."""
    if content_type not in SUPPORTED_MIME_TYPES:
        return (
            f"Unsupported file type: {content_type}. Accepted: PDF, Markdown, "
            "CSV, Excel, PowerPoint, Word, images."
        )
    if file_size > MAX_FILE_SIZE:
        return f"File too large ({file_size} bytes). Maximum: {MAX_FILE_SIZE} bytes."
    return None


def extract_text(
    file_bytes: bytes, filename: str, content_type: str, pii_guard_config: dict[str, Any] | None = None,
) -> str:
    """Extract plain text from the uploaded file. Without a guard of a workflow that of the server counts.

    Null bytes (``\\x00``) are stripped because PostgreSQL text columns
    reject them (error 22P05).  PDF extractors like PyMuPDF occasionally
    leave them in the output.
    """
    if content_type == "application/pdf":
        text = _extract_pdf(file_bytes, filename)
        logger.info(
            "Extracted text from a document (PDF, %d chars)", len(text),
        )
    elif content_type in ("text/markdown", "text/plain"):
        text = file_bytes.decode("utf-8", errors="replace")
        logger.info(
            "Extracted text from a document (%s, %d chars)", content_type, len(text),
        )
    elif content_type == "text/csv":
        text = _extract_csv(file_bytes, filename)
        logger.info(
            "Extracted text from a document (CSV, %d chars)", len(text),
        )
    elif content_type in _EXCEL_MIMES:
        text = _extract_excel(file_bytes, filename)
        logger.info(
            "Extracted text from a document (Excel, %d chars)", len(text),
        )
    elif content_type in _PPTX_MIMES:
        text = _extract_powerpoint(file_bytes, filename)
        logger.info(
            "Extracted text from a document (PowerPoint, %d chars)", len(text),
        )
    elif content_type in _DOCX_MIMES:
        text = _extract_docx(file_bytes, filename)
        logger.info(
            "Extracted text from a document (Word, %d chars)", len(text),
        )
    elif content_type in _IMAGE_MIMES:
        text = _extract_image_ocr(file_bytes, filename, pii_guard_config)
        logger.info(
            "Extracted text from a document (Image OCR, %d chars)", len(text),
        )
    else:
        text = file_bytes.decode("utf-8", errors="replace")
        logger.info(
            "Extracted text from a document (fallback decode, %d chars)", len(text),
        )

    return _sanitize_text(text)


def chunk_text(
    text: str,
    *,
    strategy: str = "fixed",
    chunk_size: int = 1000,
    chunk_overlap: int = 100,
    semantic_threshold: float = 0.85,
    source_filename: str | None = None,
) -> list[dict[str, Any]]:
    """Split text into chunks using the specified strategy.

    Returns a list of dicts with keys ``text``, ``index``, and
    ``metadata`` (containing ``source`` and ``pages`` when available).
    """
    if strategy == "section":
        chunks = _chunk_by_sections(text, chunk_size)
    elif strategy == "semantic":
        chunks = _chunk_semantic(text, chunk_size, semantic_threshold)
    else:
        chunks = _chunk_fixed(text, chunk_size, chunk_overlap)

    for chunk in chunks:
        pages = _detect_page_numbers(chunk["text"])
        chunk["text"] = _strip_page_markers(chunk["text"])
        meta: dict[str, Any] = {}
        if source_filename:
            meta["source"] = source_filename
        if pages:
            meta["pages"] = pages
        chunk["metadata"] = meta

    if chunks:
        sizes = [len(c["text"]) for c in chunks]
        logger.info(
            "Chunked text: strategy=%s, %d chunks "
            "(avg=%d chars, min=%d, max=%d) from %d chars input",
            strategy, len(chunks),
            sum(sizes) // len(sizes), min(sizes), max(sizes),
            len(text),
        )
    else:
        logger.warning("Chunking produced 0 chunks from %d chars input", len(text))

    return chunks


def preprocess_text(
    text: str,
    *,
    clean_whitespace: bool = True,
    remove_stop_words: bool = False,
) -> str:
    """Apply preprocessing steps to raw text."""
    original_len = len(text)

    if clean_whitespace:
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = text.strip()

    if remove_stop_words:
        text = _remove_stop_words(text)

    logger.info(
        "Preprocessed text: %d -> %d chars (clean_whitespace=%s, remove_stop_words=%s)",
        original_len, len(text), clean_whitespace, remove_stop_words,
    )
    return text


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _sanitize_text(text: str) -> str:
    """Remove characters that PostgreSQL text columns cannot store."""
    if "\x00" in text:
        cleaned = text.replace("\x00", "")
        logger.warning(
            "Stripped %d null bytes from extracted text (%d -> %d chars)",
            len(text) - len(cleaned), len(text), len(cleaned),
        )
        return cleaned
    return text


_PAGE_MARKER_FMT = "<<PAGE:{}>>"
_PAGE_MARKER_RE = re.compile(r"<<PAGE:(\d+)>>")


def _extract_pdf(file_bytes: bytes, filename: str) -> str:
    try:
        import fitz

        doc = fitz.open(stream=file_bytes, filetype="pdf")
        page_count = len(doc)
        pages: list[str] = []
        for page_num, page in enumerate(doc, 1):
            text = page.get_text()
            if text.strip():
                pages.append(f"{_PAGE_MARKER_FMT.format(page_num)}\n{text}")
        doc.close()
        text = "\n\n".join(pages)
        logger.info(
            "PDF: %d pages, %d chars extracted", page_count, len(text),
        )
        return text
    except Exception as e:
        logger.error("PDF extraction failed: %s", type(e).__name__)
        return ""


def _detect_page_numbers(text: str) -> list[int]:
    """Extract unique page numbers from ``<<PAGE:N>>`` markers in text."""
    return sorted(set(int(m) for m in _PAGE_MARKER_RE.findall(text)))


def _strip_page_markers(text: str) -> str:
    """Remove ``<<PAGE:N>>`` markers from text."""
    return _PAGE_MARKER_RE.sub("", text).strip()


def _extract_csv(file_bytes: bytes, filename: str) -> str:
    try:
        text = file_bytes.decode("utf-8", errors="replace")
        reader = csv.reader(io.StringIO(text))
        rows: list[str] = []
        for row in reader:
            rows.append(" | ".join(row))
        return "\n".join(rows)
    except Exception as e:
        logger.error("CSV extraction failed: %s", type(e).__name__)
        return ""


def _chunk_fixed(
    text: str,
    chunk_size: int,
    chunk_overlap: int,
) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    start = 0
    idx = 0
    text_len = len(text)
    while start < text_len:
        end = start + chunk_size
        if end < text_len:
            space_pos = text.rfind(" ", start + int(chunk_size * 0.8), end)
            if space_pos > start:
                end = space_pos
        chunk = text[start:end]
        if chunk.strip():
            chunks.append({"text": chunk.strip(), "index": idx})
            idx += 1
        # A part ends at a space, so a large overlap can reach back to its own start.
        start = end - chunk_overlap if end - chunk_overlap > start else end
    return chunks


_ABBREVIATIONS = frozenset({
    "e.g.", "i.e.", "vs.", "etc.", "dr.", "mr.", "mrs.", "ms.", "prof.",
    "inc.", "ltd.", "jr.", "sr.", "st.", "ave.", "dept.", "approx.",
    "no.", "vol.", "ref.", "fig.", "d.n.", "p.o.", "a.m.", "p.m.",
})

_SENTENCE_END_RE = re.compile(
    r"""
    (?:
        (?<=[.!?])           # after sentence-ending punctuation
        (?<!\b\d\.)          # not after a list number like "5."
        (?!\d)               # not before a digit  (e.g. "3.14")
    )
    \s+                      # followed by whitespace
    (?=[A-Z\d•\-\[(\"])      # next segment starts with uppercase, digit, bullet, etc.
    """,
    re.VERBOSE,
)


def _split_into_sentences(text: str) -> list[str]:
    """Split text into sentences using structural and punctuation cues.

    Handles paragraph breaks, bullet points, numbered lists,
    and common abbreviations without false splits.
    """
    segments: list[str] = []
    paragraphs = re.split(r"\n{2,}", text)

    for para in paragraphs:
        para = para.strip()
        if not para:
            continue

        lines = para.split("\n")
        is_list = all(
            re.match(r"^\s*(?:\d+[.)]\s|[-•*]\s|[A-Z]\.\s)", line)
            for line in lines if line.strip()
        )
        if is_list:
            for line in lines:
                line = line.strip()
                if line:
                    segments.append(line)
            continue

        joined = " ".join(line.strip() for line in lines if line.strip())

        parts = _SENTENCE_END_RE.split(joined)
        for part in parts:
            part = part.strip()
            if not part:
                continue
            lower = part.lower()
            if any(lower.endswith(abbr) for abbr in _ABBREVIATIONS):
                if segments:
                    segments[-1] = segments[-1] + " " + part
                else:
                    segments.append(part)
            else:
                segments.append(part)

    return segments


def _split_oversized_segment(segment: str, max_size: int) -> list[str]:
    """Break a segment that exceeds *max_size* at word boundaries."""
    pieces: list[str] = []
    words = segment.split()
    current: list[str] = []
    current_len = 0

    for word in words:
        word_len = len(word) + (1 if current else 0)
        if current_len + word_len > max_size and current:
            pieces.append(" ".join(current))
            current = []
            current_len = 0
        current.append(word)
        current_len += word_len

    if current:
        pieces.append(" ".join(current))
    return pieces


def _chunk_semantic(
    text: str,
    max_chunk_size: int,
    _threshold: float,
) -> list[dict[str, Any]]:
    """Split on sentence boundaries, grouping until *max_chunk_size* chars.

    When a single sentence exceeds the limit it is sub-split at word
    boundaries so no chunk ever exceeds the configured size.
    """
    sentences = _split_into_sentences(text)
    chunks: list[dict[str, Any]] = []
    current: list[str] = []
    current_len = 0
    idx = 0

    for sentence in sentences:
        if len(sentence) > max_chunk_size:
            if current:
                chunks.append({"text": " ".join(current).strip(), "index": idx})
                idx += 1
                current = []
                current_len = 0
            for sub in _split_oversized_segment(sentence, max_chunk_size):
                chunks.append({"text": sub.strip(), "index": idx})
                idx += 1
            continue

        needed = len(sentence) + (1 if current else 0)
        if current_len + needed > max_chunk_size and current:
            chunks.append({"text": " ".join(current).strip(), "index": idx})
            idx += 1
            current = []
            current_len = 0

        current.append(sentence)
        current_len += len(sentence) + (1 if len(current) > 1 else 0)

    if current:
        joined = " ".join(current).strip()
        if joined:
            chunks.append({"text": joined, "index": idx})

    return chunks


# ---------------------------------------------------------------------------
# Section-aware chunking
# ---------------------------------------------------------------------------

_SECTION_HEADER_RE = re.compile(
    r"(?:^|\n)"
    r"(?:"
    r"#{1,4}\s+.+"                          # markdown headers
    r"|Άρθρο\s+\d+"                         # Greek article headers
    r"|Αρθρο\s+\d+"                         # Greek (no accent variant)
    r"|ΑΡΘΡΟ\s+\d+"                         # Greek uppercase
    r"|Article\s+\d+"                       # English article headers
    r"|Section\s+\d+"                       # English section headers
    r"|CHAPTER\s+\d+"                       # chapter headers
    r"|ΚΕΦΑΛΑΙΟ\s+\w+"                      # Greek chapter headers
    r"|ΜΕΡΟΣ\s+\w+"                         # Greek part headers
    r"|PART\s+\w+"                          # English part headers
    r"|<<PAGE:\d+>>"                        # PDF page markers
    r")",
    re.IGNORECASE | re.MULTILINE,
)


def _chunk_by_sections(
    text: str,
    max_chunk_size: int,
) -> list[dict[str, Any]]:
    """Split text on structural section boundaries, then sub-split large sections.

    Detects markdown headers, numbered articles (Greek and English),
    chapter/part markers, and PDF page markers as section boundaries.
    Adjacent small sections are merged up to *max_chunk_size*.
    Oversized sections are sub-split on sentence boundaries.
    """
    split_positions = [m.start() for m in _SECTION_HEADER_RE.finditer(text)]

    if not split_positions:
        return _chunk_semantic(text, max_chunk_size, 0.85)

    if split_positions[0] > 0:
        split_positions.insert(0, 0)

    raw_sections: list[str] = []
    for i, pos in enumerate(split_positions):
        end = split_positions[i + 1] if i + 1 < len(split_positions) else len(text)
        section = text[pos:end].strip()
        if section:
            raw_sections.append(section)

    chunks: list[dict[str, Any]] = []
    idx = 0
    current_parts: list[str] = []
    current_len = 0

    for section in raw_sections:
        if len(section) > max_chunk_size:
            if current_parts:
                chunks.append({
                    "text": "\n\n".join(current_parts).strip(),
                    "index": idx,
                })
                idx += 1
                current_parts = []
                current_len = 0

            sub_chunks = _chunk_semantic(section, max_chunk_size, 0.85)
            for sc in sub_chunks:
                chunks.append({"text": sc["text"], "index": idx})
                idx += 1
            continue

        needed = len(section) + (2 if current_parts else 0)
        if current_len + needed > max_chunk_size and current_parts:
            chunks.append({
                "text": "\n\n".join(current_parts).strip(),
                "index": idx,
            })
            idx += 1
            current_parts = []
            current_len = 0

        current_parts.append(section)
        current_len += needed

    if current_parts:
        joined = "\n\n".join(current_parts).strip()
        if joined:
            chunks.append({"text": joined, "index": idx})

    return chunks


def _remove_stop_words(text: str) -> str:
    try:
        from nltk.corpus import stopwords
        import nltk
        try:
            stops = set(stopwords.words("english"))
        except LookupError:
            nltk.download("stopwords", quiet=True)
            stops = set(stopwords.words("english"))
        words = text.split()
        return " ".join(w for w in words if w.lower() not in stops)
    except ImportError:
        logger.warning("nltk not available; skipping stop-word removal")
        return text


# ---------------------------------------------------------------------------
# Rich-format extractors (delegate to document_extractor / ocr_extractor)
# ---------------------------------------------------------------------------

def _extract_excel(file_bytes: bytes, filename: str) -> str:
    from app.features.channels.document_extractor import extract_excel_content
    return extract_excel_content(file_bytes, filename)


def _extract_powerpoint(file_bytes: bytes, filename: str) -> str:
    from app.features.channels.document_extractor import extract_powerpoint_text
    return extract_powerpoint_text(file_bytes, filename)


def _extract_docx(file_bytes: bytes, filename: str) -> str:
    from app.features.channels.document_extractor import extract_docx_text
    return extract_docx_text(file_bytes, filename)


def _extract_image_ocr(file_bytes: bytes, filename: str, pii_guard_config: dict[str, Any] | None) -> str:
    """Synchronous wrapper for image OCR used during RAG ingestion."""
    import asyncio

    try:
        from app.features.channels.ocr_extractor import extract_text_from_image
    except ImportError:
        logger.warning("ocr_extractor not available; cannot OCR an image")
        return ""

    reading = extract_text_from_image(file_bytes, filename, pii_guard_config)
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(asyncio.run, reading).result()
    else:
        result = asyncio.run(reading)

    return result or ""


# ---------------------------------------------------------------------------
# Sheet-aware chunking for Excel files
# ---------------------------------------------------------------------------

_SHEET_SEPARATOR_RE = re.compile(r"--- Sheet: (.+?) ---")


def chunk_text_sheet_aware(
    text: str,
    *,
    chunk_size: int = 1000,
    chunk_overlap: int = 100,
    source_filename: str | None = None,
) -> list[dict[str, Any]]:
    """Split Excel-extracted text by sheet boundary, then chunk within each.

    Preserves tabular context by never crossing sheet boundaries during
    chunking.  Each chunk's metadata records the originating sheet name.
    """
    sheet_sections = _split_by_sheets(text)
    all_chunks: list[dict[str, Any]] = []
    idx = 0

    for sheet_name, section_text in sheet_sections:
        section_text = section_text.strip()
        if not section_text:
            continue

        raw_chunks = _chunk_fixed(section_text, chunk_size, chunk_overlap)
        for raw in raw_chunks:
            meta: dict[str, Any] = {}
            if source_filename:
                meta["source"] = source_filename
            if sheet_name:
                meta["sheet"] = sheet_name
            all_chunks.append({
                "text": raw["text"],
                "index": idx,
                "metadata": meta,
            })
            idx += 1

    if all_chunks:
        sizes = [len(c["text"]) for c in all_chunks]
        logger.info(
            "Sheet-aware chunking: %d chunks across %d sheets "
            "(avg=%d chars, min=%d, max=%d)",
            len(all_chunks), len(sheet_sections),
            sum(sizes) // len(sizes), min(sizes), max(sizes),
        )

    return all_chunks


def _split_by_sheets(text: str) -> list[tuple[str, str]]:
    """Split Excel text output into ``(sheet_name, content)`` pairs."""
    positions = [(m.start(), m.group(1)) for m in _SHEET_SEPARATOR_RE.finditer(text)]
    if not positions:
        return [("", text)]

    sections: list[tuple[str, str]] = []
    for i, (pos, name) in enumerate(positions):
        end = positions[i + 1][0] if i + 1 < len(positions) else len(text)
        header_end = text.index("\n", pos) + 1 if "\n" in text[pos:] else pos
        sections.append((name, text[header_end:end]))
    return sections
