"""Extract Markdown content from template files using MarkItDown.

Provides three public helpers:
- ``extract_template_markdown``  – convert raw file bytes to Markdown text.
- ``summarize_large_content``    – condense long Markdown via per-section LLM summaries.
- ``extract_and_prepare_content`` – orchestrator that extracts then optionally summarises.
"""

import io
import re
import tempfile
import os
from typing import Any

from app.utils.logger import get_logger

logger = get_logger(__name__)

LARGE_CONTENT_THRESHOLD = 15_000  # characters

_SUMMARY_MODEL = os.getenv("TEMPLATE_SUMMARY_LLM_MODEL", "gpt-4o-mini")

_SECTION_HEADING_RE = re.compile(r"^(#{1,6})\s+", re.MULTILINE)


def extract_template_markdown(file_bytes: bytes, filename: str) -> str:
    """Convert document bytes to Markdown using MarkItDown.

    Returns an empty string on any failure so the caller can proceed.
    """
    try:
        from markitdown import MarkItDown

        md = MarkItDown()
        suffix = ""
        if "." in filename:
            suffix = "." + filename.rsplit(".", 1)[-1]

        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(file_bytes)
            tmp_path = tmp.name

        try:
            result = md.convert(tmp_path)
            text = result.text_content or ""
        finally:
            os.unlink(tmp_path)

        logger.info(
            "MarkItDown extracted %d chars from '%s'", len(text), filename,
        )
        return text
    except Exception as exc:
        logger.warning("MarkItDown extraction failed for '%s': %s", filename, exc)
        return ""


def _split_into_sections(markdown_text: str) -> list[dict[str, Any]]:
    """Split Markdown into sections based on heading lines.

    Returns a list of ``{"heading": str, "body": str}`` dicts.
    Content before the first heading is placed in a section with heading ``""``.
    """
    lines = markdown_text.split("\n")
    sections: list[dict[str, Any]] = []
    current_heading = ""
    current_body: list[str] = []

    for line in lines:
        if _SECTION_HEADING_RE.match(line):
            if current_heading or current_body:
                sections.append({
                    "heading": current_heading,
                    "body": "\n".join(current_body).strip(),
                })
            current_heading = line
            current_body = []
        else:
            current_body.append(line)

    if current_heading or current_body:
        sections.append({
            "heading": current_heading,
            "body": "\n".join(current_body).strip(),
        })

    return sections


async def summarize_large_content(
    markdown_text: str,
    template_name: str,
) -> str:
    """Summarise each section of a large Markdown document via LLM.

    Preserves all headings; only the body text under each heading is condensed.
    Falls back to the raw Markdown if the LLM call fails.
    """
    sections = _split_into_sections(markdown_text)
    if not sections:
        return markdown_text

    summarised_parts: list[str] = []

    for section in sections:
        heading = section["heading"]
        body = section["body"]

        if not body or len(body) < 500:
            if heading:
                summarised_parts.append(heading)
            if body:
                summarised_parts.append(body)
            continue

        try:
            from litellm import acompletion

            response = await acompletion(
                model=_SUMMARY_MODEL,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are a concise summariser. Condense the following "
                            "document section into a brief summary that preserves "
                            "the key structural elements, field names, placeholders, "
                            "and formatting instructions. Keep it under 40% of the "
                            "original length. Output ONLY the summary, no preamble."
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"Template: {template_name}\n"
                            f"Section: {heading or '(intro)'}\n\n"
                            f"{body}"
                        ),
                    },
                ],
                temperature=0.2,
            )
            summary = response.choices[0].message.content.strip()
        except Exception as exc:
            logger.warning(
                "LLM summarisation failed for section '%s' of template '%s': %s",
                heading or "(intro)",
                template_name,
                exc,
            )
            summary = body

        if heading:
            summarised_parts.append(heading)
        summarised_parts.append(summary)

    result = "\n\n".join(summarised_parts)
    logger.info(
        "Summarised template '%s': %d → %d chars",
        template_name,
        len(markdown_text),
        len(result),
    )
    return result


_EXCEL_EXTENSIONS = {".xlsx", ".xls"}


def _is_excel_file(filename: str) -> bool:
    """Return ``True`` if *filename* has an Excel extension."""
    lower = filename.lower()
    return any(lower.endswith(ext) for ext in _EXCEL_EXTENSIONS)


async def extract_and_prepare_content(
    file_bytes: bytes,
    filename: str,
    template_name: str,
) -> str:
    """Extract content from file bytes and summarise if the result is large.

    Excel files (``.xlsx`` / ``.xls``) are routed through the dedicated
    openpyxl-based extractor for full values + formula awareness.  All
    other formats use MarkItDown.

    Returns the final string to be stored as ``markdown_content``.
    Never raises – returns ``""`` on complete failure.
    """
    if _is_excel_file(filename):
        text = _extract_excel_template(file_bytes, filename)
    else:
        text = extract_template_markdown(file_bytes, filename)

    if not text:
        return ""

    if len(text) <= LARGE_CONTENT_THRESHOLD:
        return text

    try:
        return await summarize_large_content(text, template_name)
    except Exception as exc:
        logger.warning(
            "Summarisation failed for '%s', storing raw content: %s",
            template_name,
            exc,
        )
        return text


_EXCEL_ERROR_PREFIX = "[Could not extract content from "


def _extract_excel_template(file_bytes: bytes, filename: str) -> str:
    """Extract Excel template content using the shared openpyxl extractor.

    Falls back to MarkItDown if the openpyxl extraction fails (either by
    raising or by returning an error-prefixed string).
    """
    try:
        from app.features.channels.document_extractor import extract_excel_content

        result = extract_excel_content(file_bytes, filename)
        if result.startswith(_EXCEL_ERROR_PREFIX):
            logger.warning(
                "Excel extraction returned error for template '%s', "
                "falling back to MarkItDown",
                filename,
            )
            return extract_template_markdown(file_bytes, filename)
        return result
    except Exception as exc:
        logger.warning(
            "Excel extraction failed for template '%s', falling back to MarkItDown: %s",
            filename,
            exc,
        )
        return extract_template_markdown(file_bytes, filename)
