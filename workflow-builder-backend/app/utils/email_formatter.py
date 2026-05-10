"""Markdown-to-HTML conversion for outbound emails.

LLMs typically produce markdown but email-send tools expect ``text/html``.
This module bridges the gap so emails render with proper headings, bullets,
and spacing.
"""

import re
from typing import Any

import markdown as _md

from app.utils.logger import get_logger

logger = get_logger(__name__)

_EMAIL_SEND_TOOLS: set[str] = {"o365_send_message", "nango_gmail_send_message"}

_HTML_BLOCK_TAG_RE = re.compile(r"<(?:p|ul|ol|li|h[1-6]|div|table|br)\b", re.IGNORECASE)

_EXTENSIONS = ["nl2br", "tables", "sane_lists"]

_HTML_WRAPPER = """\
<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.6;color:#222">
{body}
</div>"""


def markdown_to_html(text: str) -> str:
    """Convert a markdown string to an HTML fragment suitable for email.

    If *text* already contains HTML block-level tags the input is returned
    as-is to avoid double-conversion.
    """
    if not text or not text.strip():
        return text

    if _HTML_BLOCK_TAG_RE.search(text):
        return text

    html_body = _md.markdown(text, extensions=_EXTENSIONS)
    return _HTML_WRAPPER.format(body=html_body)


def prepare_email_tool_args(
    tool_name: str,
    tool_args: dict[str, Any],
) -> dict[str, Any]:
    """If *tool_name* is an email-send tool, convert the message body to HTML."""
    if tool_name not in _EMAIL_SEND_TOOLS:
        return tool_args

    body = tool_args.get("message", "")
    if not body:
        return tool_args

    html_body = markdown_to_html(body)
    if html_body is body:
        return tool_args

    logger.info("Converted markdown email body to HTML for tool '%s'", tool_name)
    return {**tool_args, "message": html_body}
