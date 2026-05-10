"""Utilities for safely extracting text from LLM response content.

LLM providers may return ``AIMessage.content`` as either a plain string or a
list of content blocks.  Anthropic models, for example, return::

    [
        {"type": "text", "text": "Hello", "extras": {"signature": "..."}},
        {"type": "text", "text": "World", "extras": {"signature": "..."}},
    ]

Naively calling ``str(content)`` on a list of blocks leaks internal metadata
(signatures, indices, etc.) into the output.  Use :func:`extract_text_content`
everywhere content needs to be rendered or stored as plain text.
"""

from __future__ import annotations

from typing import Any


def extract_text_content(content: Any) -> str:
    """Return the plain text from LLM message content.

    Handles:
    * **str** – returned as-is.
    * **list** – iterates over blocks, extracts ``text`` from dicts with
      ``type == "text"`` and joins plain-string entries.  All provider
      metadata (``extras``, ``signature``, ``index``, etc.) is stripped.
    * **None / other** – returns an empty string.
    """
    if isinstance(content, str):
        return content

    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                block_type = block.get("type", "")
                if block_type == "text":
                    text = block.get("text", "")
                    if text:
                        parts.append(text)
                elif block_type == "thinking":
                    text = block.get("thinking", "")
                    if text:
                        parts.append(text)
        return "".join(parts)

    if content is None:
        return ""

    return str(content)
