"""Parse simple markdown formatting into PPTX text runs.

Handles **bold**, *italic*, and mixed inline formatting. Also strips
leading bullet characters that LLMs tend to inject, since the MCP
server controls bullet formatting natively via python-pptx.

The public API is:
    - ``strip_bullet_prefix(text)`` — remove leading ``•·-*`` chars
    - ``parse_markdown_runs(text)`` — split a single line into
      ``TextSegment`` objects carrying bold/italic flags
    - ``apply_parsed_runs(paragraph, segments, **font_kwargs)``
      — write segments as separate runs on a ``pptx`` paragraph
"""

from __future__ import annotations

import re
from dataclasses import dataclass


_BULLET_PREFIX_RE = re.compile(
    r"^[\s]*"
    r"(?:"
    r"[•·\-]"         # unambiguous bullet chars
    r"|\*(?!\*)"       # single * not followed by another * (avoids eating **bold**)
    r")"
    r"[\s]*"
    r"(?:"             # optionally match another round of bullets (for double-bullet)
    r"(?:"
    r"[•·\-]"
    r"|\*(?!\*)"
    r")"
    r"[\s]*"
    r")*"
)

_MD_TOKEN_RE = re.compile(
    r"(\*\*\*(.+?)\*\*\*"   # ***bold italic***
    r"|\*\*(.+?)\*\*"       # **bold**
    r"|\*(.+?)\*)"          # *italic*
)


@dataclass(frozen=True)
class TextSegment:
    """A fragment of text with optional bold/italic formatting."""
    text: str
    bold: bool = False
    italic: bool = False


def strip_bullet_prefix(text: str) -> str:
    """Remove leading bullet characters (``•``, ``·``, ``-``, ``*``) and
    surrounding whitespace from *text*.

    Examples::

        "• Market Size: €28bn"  -> "Market Size: €28bn"
        "· **Bold:** text"      -> "**Bold:** text"
        "- Item one"            -> "Item one"
        "Market Size"           -> "Market Size"
    """
    return _BULLET_PREFIX_RE.sub("", text)


def parse_markdown_runs(text: str) -> list[TextSegment]:
    """Split *text* into segments, converting ``**bold**`` and ``*italic*``
    markers into ``TextSegment`` objects with the appropriate flags.

    Only inline bold/italic is supported — this is intentionally minimal
    to avoid mangling slide content that legitimately contains asterisks.

    Returns at least one segment (possibly with empty text) so callers
    can always iterate.
    """
    segments: list[TextSegment] = []
    pos = 0

    for m in _MD_TOKEN_RE.finditer(text):
        if m.start() > pos:
            segments.append(TextSegment(text=text[pos:m.start()]))

        if m.group(2) is not None:
            segments.append(TextSegment(text=m.group(2), bold=True, italic=True))
        elif m.group(3) is not None:
            segments.append(TextSegment(text=m.group(3), bold=True))
        elif m.group(4) is not None:
            segments.append(TextSegment(text=m.group(4), italic=True))

        pos = m.end()

    if pos < len(text):
        segments.append(TextSegment(text=text[pos:]))

    if not segments:
        segments.append(TextSegment(text=text))

    return segments


def apply_parsed_runs(
    paragraph,
    segments: list[TextSegment],
    *,
    font_name: str | None = None,
    font_size: float | None = None,
    font_color_rgb=None,
    base_bold: bool | None = None,
    base_italic: bool | None = None,
) -> None:
    """Write *segments* as individual ``Run`` objects on *paragraph*.

    Font properties from the keyword arguments are applied to every run.
    The ``bold`` / ``italic`` flags from each segment are **merged** with
    the base values: if the segment says bold=True that wins; otherwise
    the base value is used (which may be ``None`` = inherit).

    Args:
        paragraph: A ``pptx.text.text._Paragraph`` instance.
        segments: Output of :func:`parse_markdown_runs`.
        font_name: Font family name (e.g. ``"Calibri"``).
        font_size: Size as a ``Pt()``-compatible value (already wrapped).
        font_color_rgb: An ``RGBColor`` instance or ``None``.
        base_bold: Default bold state applied when the segment has no
            explicit bold marker.
        base_italic: Default italic state.
    """
    for seg in segments:
        run = paragraph.add_run()
        run.text = seg.text

        if font_name:
            run.font.name = font_name
        if font_size is not None:
            run.font.size = font_size
        if font_color_rgb is not None:
            run.font.color.rgb = font_color_rgb

        run.font.bold = seg.bold if seg.bold else base_bold
        run.font.italic = seg.italic if seg.italic else base_italic
