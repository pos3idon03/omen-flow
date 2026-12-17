"""Draws one part of a page as HTML. Every box has a place and a size in points, measured before Chromium sees it."""

from __future__ import annotations

import re
from collections.abc import Callable
from functools import lru_cache
from html import escape

from pdf_mcp.designer import fitting
from pdf_mcp.designer.illustrations import ILLUSTRATIONS, tones
from pdf_mcp.designer.pictures import Pictures, PictureError
from pdf_mcp.designer.svg import HEIGHT, WIDTH, Drawing
from pdf_mcp.designer.theme import WHITE, Theme, is_dark

count_lines = lru_cache(maxsize=50_000)(fitting.lines)  # a page is measured many times
SMALLEST = 8  # points; nothing is written smaller
BODY, LEADING = 10.5, 1.45
INCH = 72 * 0.98  # points; a little less, because ``fitting`` keeps more room free than we need
_SENTENCE = re.compile(r"(?<=[^\W\d]{2}[;.!?:]|\d{2}[;.!?:])\s+(?=[A-ZΑ-ΩΆ-Ώ])")
_SMALL_WORD = re.compile(r"(?<!\S)(\w{1,3}) ")
# What a theme may name, the free font of the same width that Gotenberg has, and what stands in for missing letters.
FONTS = {
    "Arial": '"Liberation Sans","Noto Sans",sans-serif', "Calibri": 'Carlito,"Noto Sans",sans-serif',
    "Times New Roman": '"Liberation Serif","Noto Serif",serif',
}


class Canvas:
    """``k`` makes all texts larger or smaller. ``grow`` is the height that a part may add to what it needs.
    ``before`` and ``after`` are the ways to the edges of the paper, 0 for a part that must stay in its column."""

    def __init__(self, theme: Theme, language: str, pictures: Pictures, report: Callable[[str], None], *, w: float,
                 k: float = 1, grow: float = 0, on: str = WHITE, before: float = 0, after: float = 0):
        self.theme, self.language, self.pictures, self.report = theme, language, pictures, report
        self.w, self.k, self.grow, self.on, self.before, self.after = w, k, grow, on, before, after
        self.out: list[str] = []

    def inside(self, w: float, on: str | None = None, grow: float = 0) -> Canvas:
        """A part of this canvas with its own left upper corner. ``put`` sets it in its place."""
        return Canvas(self.theme, self.language, self.pictures, self.report, w=w, k=self.k, grow=grow, on=on or self.on)

    def put(self, other: Canvas, x: float, y: float, w: float, h: float, tag: str = "div") -> None:
        self.out.append(f'<{tag} style="{_place(x, y, w, h)}">{"".join(other.out)}</{tag}>')

    # -- words ----------------------------------------------------------------------------------------------------------

    def font(self, title: bool = False) -> str:
        return self.theme.title_font if title and self.theme.title_font else self.theme.font

    def ink(self, color: str = "") -> str:
        """``color``, the one for titles when left out, or another that can be read here."""
        return self.theme.readable(color or self.theme.ink(self.on), self.on)

    def size_for(self, texts: list[str | None], w: float, size: float, least: float = SMALLEST, *, bold: bool = False,
                 title: bool = False, most: int = 1) -> float:
        """The largest size, scaled, at which each text takes at most so many lines."""
        size, least = max(SMALLEST, size * self.k), max(SMALLEST, least * min(1, self.k))
        words = [line for text in texts if text for line in [text.replace("\n", " ")]]
        while size > least and any(count_lines(text, size, w / INCH, self.font(title), bold) > most for text in words):
            size -= 0.5
        return max(size, least)

    def text(self, words: str | None, x: float, y: float, w: float, size: float, *, tag: str = "p", bold: bool = False,
             color: str | None = None, on: str | None = None, leading: float = LEADING, align: str = "start",
             title: bool = False, name: str = "", most: int = 0, least: float = 0, exact: bool = False,
             role: str = "") -> float:
        """Writes the text and tells its height. ``most`` lines make it smaller down to ``least``, then it is a problem.
        An ``exact`` size is one that ``size_for`` found."""
        if not words:
            return 0
        font, on = self.font(title), on or self.on
        if not exact:
            size = max(SMALLEST, size * self.k)
        if most and not exact:
            size = min(size, self.size_for([words], w, size / self.k, least or SMALLEST, bold=bold, title=title, most=most))
        paragraphs = [line.strip().replace("΄ ", "΄\u00a0") for line in words.split("\n") if line.strip()]
        if title and len(paragraphs) == 1:  # a title of two sentences gives each its own line
            parts = _SENTENCE.split(paragraphs[0])
            paragraphs = parts if min(map(len, parts)) > 11 else paragraphs
        rows = [count_lines(one, size, w / INCH, font, bold) for one in paragraphs]
        if max(rows) >= 999:
            rows = [1 if row >= 999 else row for row in rows]
            self.report(f'"{name}" has a word that is too long for its place. Use shorter words.')
        elif most and sum(rows) > most:
            longest = fitting.longest(" ".join(paragraphs), w / INCH, most * size * fitting.LINE / 72, int(size), font, bold)
            self.report(f'"{name}" is too long ({len(words)} characters). Use at most {longest}.')
        ink = self.theme.readable(color or self.theme.body(on), on, size >= 18 or bold and size >= 14)
        gap = 0 if title else size * 0.55
        tall = sum(rows) * size * leading + gap * (len(paragraphs) - 1)
        style = (f"{_place(x, y, w, tall)};font:{700 if bold else 400} {size:.2f}pt/{leading} {escape(FONTS[font], quote=False)}"
                 f";color:#{ink};text-align:{align}").replace('"', "'")
        told = [self._broken(one, size, w, font, bold, tag in ("h1", "h2")) for one in paragraphs]
        inner = " <br>".join(told) if len(told) == 1 or title else "".join(
            f'<p style="margin-bottom:{gap:.2f}pt">{one}</p>' for one in told)
        tag = "div" if len(told) > 1 and tag == "p" and not title else tag
        kind = f' class="{role}"' if role else ""
        self.out.append(f'<{tag}{kind} dir="auto" style="{style}">{inner}</{tag}>')
        return tall

    @staticmethod
    def _broken(words: str, size: float, w: float, font: str, bold: bool, title: bool) -> str:
        """The text with the line breaks that were measured, so that it is as high as we think. Chromium breaks the lines of
        scripts whose widths we do not know."""
        if any("\u0590" <= char < "\u1e00" or char >= "\u2e80" for char in words):
            return escape(words)
        room = w / INCH
        words = fitting.joined(words, size, room, font, bold)
        if title:
            tied = _SMALL_WORD.sub("\\1\u00a0", words)  # no line of a title ends with an article
            if count_lines(tied, size, room, font, bold) <= count_lines(words, size, room, font, bold):
                words = tied
            room = fitting.balanced(words, size, room, font, bold)
        return " <br>".join(map(escape, fitting._rows(words, size, room, font, bold))) or escape(words)

    def height(self, words: str | None, w: float, size: float, **rest) -> float:
        """How high the text would be, without writing it."""
        trial = Canvas(self.theme, self.language, self.pictures, lambda _: None, w=w, k=self.k, on=self.on)
        return trial.text(words, 0, 0, w, size, **rest)

    def bullets(self, items: list[str], x: float, y: float, w: float, size: float, *, on: str | None = None,
                name: str = "items", gap: float = 0.45) -> float:
        on, real, top, step = on or self.on, max(SMALLEST, size * self.k), y, size * self.k * 1.15
        mark = self.theme.readable(self.theme.main if not is_dark(on) else self.theme.soft, on, True)
        words = self.inside(w, on)
        for number, item in enumerate(items, 1):
            self.box(x, top + real * 0.52, real * 0.38, real * 0.38, mark, real if self.theme.radius else 0)
            top += words.text(item, step, top - y, w - step, size, tag="li", name=f"{name} {number}") + real * gap
        self.put(words, x, y, w, top - real * gap - y, "ul")
        return top - real * gap - y

    # -- shapes ---------------------------------------------------------------------------------------------------------

    def card(self, color: str) -> str:
        """A ground that can be told from the one below it."""
        return color if color != self.on else WHITE if self.on != WHITE else self.theme.panel

    def radius(self) -> float:
        return self.theme.radius * 42

    def box(self, x: float, y: float, w: float, h: float, color: str, radius: float = 0, frame: str = "",
            corners: str = "", dashed: bool = False) -> None:
        line = f";border:.75pt {'dashed' if dashed else 'solid'} #{frame}" if frame else ""
        round_ = f";border-radius:{corners or f'{radius:.2f}pt'}" if radius or corners else ""
        self.out.append(f'<div class="box" style="{_place(x, y, w, h)};background:#{color}{round_}{line}"></div>')

    def block(self, x: float, y: float, w: float, h: float, color: str) -> None:
        """A card. One without a colour of its own gets a fine frame."""
        self.box(x, y, w, h, color, self.radius(), self.theme.soft if color == self.on == WHITE else "")

    def rule(self, x: float, y: float, w: float, color: str = "", tall: float = 0.75) -> None:
        self.box(x, y, w, tall, color or self.theme.soft)

    def svg(self, drawing: Drawing, x: float, y: float, w: float, h: float, *, alt: str = "",
            view: tuple[float, float, float, float] | None = None, place: str = "xMaxYMax meet") -> None:
        box = " ".join(f"{v:.3f}" for v in view or (0, 0, w, h))
        told = f'role="img" aria-label="{escape(alt)}"' if alt else 'aria-hidden="true"'
        self.out.append(f'<svg {told} viewBox="{box}" preserveAspectRatio="{place}" style="{_place(x, y, w, h)};'
                        f'font-family:{FONTS[self.theme.font].replace(chr(34), chr(39))}">{"".join(drawing.out)}</svg>')

    def illustration(self, name: str | None, x: float, y: float, w: float, h: float, inches: float, on: str) -> None:
        """``inches`` says how much of the drawing is seen: more of it makes it smaller."""
        tall = inches * h / w
        if tall > HEIGHT:  # a narrow place: as wide as it can be, standing on its ground
            tall = HEIGHT
        drawing = Drawing(self.theme)
        ILLUSTRATIONS[name or "none"][0](drawing, tones(self.theme, on), WIDTH - inches, min(tall, 6))
        self.svg(drawing, x, y, w, h, view=(WIDTH - inches, HEIGHT - tall, inches, tall))

    def icon(self, path: str, x: float, y: float, size: float, color: str) -> None:
        self.out.append(f'<svg aria-hidden="true" viewBox="0 0 24 24" style="{_place(x, y, size, size)}"><path d="{path}" '
                        f'fill="none" stroke="#{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>')

    def quote_mark(self, x: float, y: float, size: float) -> None:
        drawing = Drawing(self.theme)
        color = self.theme.readable(self.theme.accent, self.on, True)
        for i in range(2):
            drawing.box(i * size * 1.12, 0, size, size * 1.2, color, "quarter")
        self.svg(drawing, x, y, size * 2.2, size * 1.2)

    # -- pictures -------------------------------------------------------------------------------------------------------

    def picture(self, name: str, alt: str, x: float, y: float, w: float, h: float, *, whole: bool = False,
                radius: float = 0, align: str = "center") -> None:
        """Cut to fill its place, or ``whole`` inside it."""
        try:
            picture = self.pictures.get(name)
        except PictureError as exc:
            return self.report(str(exc)[0].upper() + str(exc)[1:])
        if whole:
            share = min(w / picture.width, h / picture.height)
            real_w, real_h = picture.width * share, picture.height * share
            x, y = x + (w - real_w) / 2 * (align == "center"), y + (h - real_h) / 2
            w, h = real_w, real_h
        self.out.append(f'<img alt="{escape(alt)}" src="{self.pictures.address(name)}" '
                        f'style="{_place(x, y, w, h)};object-fit:cover;border-radius:{radius:.2f}pt">')


def _place(x: float, y: float, w: float, h: float) -> str:
    return f"left:{x:.2f}pt;top:{y:.2f}pt;width:{w:.2f}pt;height:{h:.2f}pt"
