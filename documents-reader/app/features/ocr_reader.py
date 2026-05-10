"""Structured text extraction using PPStructureV3 for PDFs and images.

Uses PPStructureV3 instead of plain PaddleOCR to preserve table structure,
layout regions, and document hierarchy — critical for accurate invoice and
document processing.  PPStructureV3 returns structured Markdown natively,
so tables remain as Markdown tables and layout regions are properly tagged.

Predictions run in an isolated subprocess managed by
:mod:`app.features.ocr_worker`.  If PaddlePaddle segfaults, only the
subprocess dies; the Uvicorn server stays alive and the worker is
automatically respawned on the next request.
"""

from __future__ import annotations

import gc
import os
import tempfile
import threading
from html.parser import HTMLParser
from typing import TYPE_CHECKING, Any, AsyncIterator

from app.utils.logger import get_logger

if TYPE_CHECKING:
    from app.features.ocr_worker import OcrWorkerManager

logger = get_logger(__name__)

OCR_ENABLED = os.getenv("OCR_ENABLED", "true").lower() in ("true", "1", "yes")
MAX_OCR_CHARS = int(os.getenv("MAX_OCR_CHARS", "50000"))

_ppstructure_instance: Any = None
_init_lock = threading.Lock()

_worker_manager: OcrWorkerManager | None = None


# ---------------------------------------------------------------------------
# HTML table -> Markdown table converter (utility / fallback)
# ---------------------------------------------------------------------------

class _TableHTMLParser(HTMLParser):
    """Minimal parser that extracts rows/cells from PPStructure table HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._current_row: list[str] | None = None
        self._current_cell: list[str] | None = None
        self._in_cell = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self._current_row = []
        elif tag in ("td", "th"):
            self._current_cell = []
            self._in_cell = True

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._current_cell is not None:
            cell_text = "".join(self._current_cell).strip()
            if self._current_row is not None:
                self._current_row.append(cell_text)
            self._current_cell = None
            self._in_cell = False
        elif tag == "tr" and self._current_row is not None:
            self.rows.append(self._current_row)
            self._current_row = None

    def handle_data(self, data: str) -> None:
        if self._in_cell and self._current_cell is not None:
            self._current_cell.append(data)


def _html_table_to_markdown(html: str) -> str:
    """Convert a ``<table>`` HTML fragment to a Markdown table."""
    parser = _TableHTMLParser()
    parser.feed(html)
    rows = parser.rows
    if not rows:
        return ""

    max_cols = max(len(row) for row in rows)
    for row in rows:
        while len(row) < max_cols:
            row.append("")

    lines: list[str] = []
    header = rows[0]
    lines.append("| " + " | ".join(header) + " |")
    lines.append("| " + " | ".join("---" for _ in header) + " |")
    for row in rows[1:]:
        lines.append("| " + " | ".join(row) + " |")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# PPStructure region -> Markdown (utility / fallback)
# ---------------------------------------------------------------------------

def _extract_text_from_region(res: Any) -> str:
    """Pull plain text from a PPStructure region ``res`` field."""
    if isinstance(res, str):
        return res.strip()
    if isinstance(res, dict):
        text = res.get("text", "")
        if text:
            return str(text).strip()
        rec_texts = res.get("rec_texts", [])
        if rec_texts:
            return "\n".join(str(t) for t in rec_texts).strip()
    if isinstance(res, list):
        lines: list[str] = []
        for item in res:
            if isinstance(item, str):
                lines.append(item)
            elif isinstance(item, dict):
                lines.append(str(item.get("text", "")))
        return "\n".join(lines).strip()
    return ""


def _regions_to_markdown(regions: list[dict[str, Any]]) -> str:
    """Convert a page's PPStructure regions into structured Markdown."""
    parts: list[str] = []
    for region in regions:
        rtype = region.get("type", "text")
        res = region.get("res", {})

        if rtype == "table":
            html = ""
            if isinstance(res, dict):
                html = res.get("html", "")
            elif isinstance(res, str):
                html = res
            if html:
                md_table = _html_table_to_markdown(html)
                if md_table:
                    parts.append(md_table)

        elif rtype == "title":
            text = _extract_text_from_region(res)
            if text:
                parts.append(f"## {text}")

        elif rtype in ("header", "footer"):
            text = _extract_text_from_region(res)
            if text:
                parts.append(f"[{rtype.capitalize()}: {text}]")

        else:
            text = _extract_text_from_region(res)
            if text:
                parts.append(text)

    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# PPStructureV3 engine singleton & runner
# ---------------------------------------------------------------------------

def _get_ppstructure() -> Any:
    """Thread-safe lazy-initialise of a singleton PPStructureV3 instance."""
    global _ppstructure_instance
    if _ppstructure_instance is not None:
        return _ppstructure_instance
    with _init_lock:
        if _ppstructure_instance is not None:
            return _ppstructure_instance
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
        from paddleocr import PPStructureV3

        ocr_lang = os.getenv("OCR_LANG", "el")
        _ppstructure_instance = PPStructureV3(
            lang=ocr_lang,
            text_detection_model_name="PP-OCRv5_mobile_det",
            text_recognition_model_name=f"{ocr_lang}_PP-OCRv5_mobile_rec",
            text_det_limit_side_len=1500,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
            use_formula_recognition=False,
            use_chart_recognition=False,
            use_seal_recognition=False,
        )
        logger.info(
            "PPStructureV3 initialised (lang=%s, %s_PP-OCRv5_mobile_rec, limit_side=1500)",
            ocr_lang, ocr_lang,
        )
    return _ppstructure_instance


def warmup() -> None:
    """Start the OCR subprocess worker and wait for model warmup.

    Called during application startup (lifespan).  The worker process
    loads PPStructureV3 models and runs a dummy prediction, then signals
    "ready" back to the main process.
    """
    global _worker_manager
    if not OCR_ENABLED:
        logger.info("OCR disabled — skipping PPStructureV3 warmup")
        return
    try:
        from app.features.ocr_worker import OcrWorkerManager

        _worker_manager = OcrWorkerManager()
        _worker_manager.start()
        logger.info("PPStructureV3 subprocess worker started and ready")
    except Exception as exc:
        logger.error("PPStructureV3 subprocess worker failed to start: %s", exc)


def shutdown() -> None:
    """Shut down the OCR subprocess worker (called on app shutdown)."""
    global _worker_manager
    if _worker_manager is not None:
        _worker_manager.shutdown()
        _worker_manager = None
        logger.info("OCR worker shut down")


def _dummy_predict(engine: Any) -> None:
    """Run a document-sized dummy image through PPStructureV3 to force-load
    all sub-models and pre-allocate internal buffers at a realistic size.
    Using 1024x1024 avoids re-allocation when real invoices arrive.
    """
    import numpy as np

    dummy = np.ones((1024, 1024, 3), dtype=np.uint8) * 255
    tmp_path = os.path.join(tempfile.gettempdir(), "_ppstructure_warmup.png")
    try:
        import cv2
        cv2.imwrite(tmp_path, dummy)
    except ImportError:
        from PIL import Image
        Image.fromarray(dummy).save(tmp_path)

    try:
        for _ in engine.predict(input=tmp_path):
            pass
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        gc.collect()


def _run_ppstructure(file_bytes: bytes, filename: str) -> tuple[list[str], int]:
    """Run PPStructureV3 in an isolated subprocess and return
    ``(pages_of_markdown, total_pages)``.

    Delegates to the persistent OCR worker process.  If the worker
    crashes (e.g. PaddlePaddle segfault), only the subprocess dies;
    the main server receives a clean exception and the worker is
    automatically respawned on the next call.
    """
    if _worker_manager is None:
        raise RuntimeError("OCR worker not initialised — call warmup() first")
    return _worker_manager.predict(file_bytes, filename)


def _extract_markdown(page_result: Any) -> str:
    """Extract the Markdown text from a single LayoutParsingResultV2 page.

    PPStructureV3's ``predict`` returns ``LayoutParsingResultV2`` objects
    that expose a ``.markdown`` dict with ``markdown_texts`` already
    formatted.  Falls back to region-based parsing for older API versions.
    """
    if hasattr(page_result, "markdown"):
        md = page_result.markdown
        if isinstance(md, dict):
            text = md.get("markdown_texts", "")
            if isinstance(text, str):
                return text.strip()

    if isinstance(page_result, dict):
        md = page_result.get("markdown")
        if isinstance(md, dict):
            text = md.get("markdown_texts", "")
            if isinstance(text, str):
                return text.strip()

    regions = _parse_page_regions(page_result)
    if regions:
        return _regions_to_markdown(regions)

    return ""


def _parse_page_regions(page_result: Any) -> list[dict[str, Any]]:
    """Normalise a single page result into a list of region dicts.

    PPStructure output varies between versions — this handles both
    object-attribute and dict-based formats.
    """
    if isinstance(page_result, list):
        return [
            r if isinstance(r, dict) else _obj_to_region_dict(r)
            for r in page_result
        ]

    if isinstance(page_result, dict):
        regions = page_result.get("regions") or page_result.get("res")
        if isinstance(regions, list):
            return [
                r if isinstance(r, dict) else _obj_to_region_dict(r)
                for r in regions
            ]
        return [page_result]

    if hasattr(page_result, "regions"):
        return [
            r if isinstance(r, dict) else _obj_to_region_dict(r)
            for r in page_result.regions
        ]

    if hasattr(page_result, "rec_texts"):
        return [{"type": "text", "res": {"rec_texts": list(page_result.rec_texts)}}]

    return []


def _obj_to_region_dict(obj: Any) -> dict[str, Any]:
    """Convert an attribute-based region object to a plain dict."""
    d: dict[str, Any] = {}
    for attr in ("type", "bbox", "res", "img"):
        if hasattr(obj, attr):
            d[attr] = getattr(obj, attr)
    return d


# ---------------------------------------------------------------------------
# Public async helpers
# ---------------------------------------------------------------------------

async def read_image_ocr(file_bytes: bytes, filename: str) -> str | None:
    """Extract structured text from an image using PPStructureV3."""
    if not OCR_ENABLED:
        return None

    try:
        pages, _ = _run_ppstructure(file_bytes, filename)
        text = "\n\n".join(p for p in pages if p).strip()

        if len(text) > MAX_OCR_CHARS:
            text = text[:MAX_OCR_CHARS] + "\n... (truncated)"

        if text:
            logger.info("PPStructureV3 image OCR extracted %d chars from %s", len(text), filename)
        else:
            logger.warning("PPStructureV3 returned no text for image %s", filename)
        return text or None
    except Exception as exc:
        logger.warning("PPStructureV3 image OCR failed for %s: %s", filename, exc)
        return None


async def read_pdf_paddleocr(file_bytes: bytes, filename: str) -> str | None:
    """Extract structured text from a PDF using PPStructureV3."""
    if not OCR_ENABLED:
        return None

    try:
        pages, _ = _run_ppstructure(file_bytes, filename)
        text = "\n\n".join(p for p in pages if p).strip()

        if len(text) > MAX_OCR_CHARS:
            text = text[:MAX_OCR_CHARS] + "\n... (truncated)"

        logger.info("PPStructureV3 extracted %d chars from %s", len(text), filename)
        return text or None
    except Exception as exc:
        logger.warning("PPStructureV3 failed for %s: %s", filename, exc)
        return None


async def read_pdf_paddleocr_stream(
    file_bytes: bytes, filename: str,
) -> AsyncIterator[dict]:
    """Extract text via PPStructureV3 with page-by-page SSE progress events."""
    if not OCR_ENABLED:
        yield {
            "type": "doc_done",
            "filename": filename,
            "method": "paddleocr",
            "extracted_text": "",
            "total_pages": 0,
        }
        return

    yield {
        "type": "doc_progress",
        "filename": filename,
        "step": "ocr_processing",
        "progress": 0.0,
        "method": "paddleocr",
    }

    try:
        pages, total_pages = _run_ppstructure(file_bytes, filename)
    except Exception as exc:
        logger.warning("PPStructureV3 failed for %s: %s", filename, exc)
        yield {
            "type": "doc_done",
            "filename": filename,
            "method": "paddleocr",
            "extracted_text": f"[OCR failed for {filename}: {exc}]",
            "total_pages": 0,
        }
        return

    all_parts: list[str] = []
    for idx, page_md in enumerate(pages):
        page_num = idx + 1
        progress = page_num / max(total_pages, 1)

        yield {
            "type": "doc_progress",
            "filename": filename,
            "step": "ocr_processing",
            "page": page_num,
            "total_pages": total_pages,
            "progress": round(progress * 0.9, 2),
            "method": "paddleocr",
        }

        if page_md:
            all_parts.append(page_md)

    text = "\n\n".join(all_parts).strip()
    if len(text) > MAX_OCR_CHARS:
        text = text[:MAX_OCR_CHARS] + "\n... (truncated)"

    yield {
        "type": "doc_done",
        "filename": filename,
        "method": "paddleocr",
        "extracted_text": text,
        "total_pages": total_pages,
    }
