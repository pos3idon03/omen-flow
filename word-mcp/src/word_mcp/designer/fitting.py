"""How much room a text takes, so that it never leaves its box."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

LINE = 1.2  # height of a line, in sizes of its font

# Free fonts with the same widths as those of Office, and how much wider a similar font runs.
_FONTS = {
    "arial": ("LiberationSans", 1), "helvetica": ("LiberationSans", 1), "tahoma": ("LiberationSans", 1.02),
    "trebuchet ms": ("LiberationSans", 1.04), "segoe ui": ("LiberationSans", 1.05), "aptos": ("LiberationSans", 1.06),
    "verdana": ("LiberationSans", 1.2), "calibri": ("Carlito", 1), "times new roman": ("LiberationSerif", 1),
    "cambria": ("LiberationSerif", 1.1), "georgia": ("LiberationSerif", 1.15),
}
_UNKNOWN = ("LiberationSans", 1.15)
_FOLDERS = ("/usr/share/fonts", "/usr/local/share/fonts")
_WORDS = re.compile(r"[⺀-鿿가-힯豈-﫿＀-｠]|[^ ⺀-鿿가-힯豈-﫿＀-｠]+")


@lru_cache
def _metrics(family: str, bold: bool):
    name = f"{family}-{'Bold' if bold else 'Regular'}.ttf"
    for folder in _FOLDERS:
        for path in Path(folder).rglob(name):
            return ImageFont.truetype(str(path), 1000)
    return None


def _guess(char: str) -> float:
    """The width of a letter of Arial, for a computer without the font."""
    if char in "iljι.,:;'|!Ι· ":
        return 0.28
    if char in "mwMWωΩΦΜΨ%—":
        return 0.9
    return 0.72 if char.isupper() else 0.57


@lru_cache(maxsize=20_000)
def _letter(char: str, font: str, bold: bool) -> float:
    if char == "\n":  # some builds of the font library fail at it
        return 0.0
    if ord(char) >= 0x2E80:
        return 1.0
    family, wider = _FONTS.get(font.lower(), _UNKNOWN)
    metrics = _metrics(family, bold)
    width = metrics.getlength(char) / 1000 if metrics else _guess(char) * (1.07 if bold else 1)
    return width * wider


def width(text: str, size: float, font: str, bold: bool = False) -> float:
    """In inches, on one line."""
    return sum(_letter(char, font, bold) for char in text) * size / 72


def lines(text: str, size: float, room: float, font: str, bold: bool = False) -> int:
    """How many lines a paragraph takes. Very many when a word is wider than the box."""
    return len(_rows(text, size, room, font, bold) or range(999))


def _rows(text: str, size: float, room: float, font: str, bold: bool) -> list[str]:
    """The lines of a paragraph. None when a word is wider than the box."""
    room *= 0.97
    space = width(" ", size, font, bold)
    rows, row = [""], 0.0
    for match in _WORDS.finditer(text):
        word = width(match[0], size, font, bold)
        if word > room:
            return []
        gap = space if row and text[match.start() - 1] == " " else 0
        if row + gap + word > room:
            rows.append(match[0])
            row = word
        else:
            rows[-1] += " " * bool(gap) + match[0]
            row += gap + word
    return rows


def joined(text: str, size: float, room: float, font: str, bold: bool = False) -> str:
    """The text, whose last two words stay together when the last one would stand alone and leave its line empty."""
    for real in (room, room / 0.97):  # with and without our margin: the program that shows it may fit one word more
        rows = _rows(text, size, real, font, bold)
        if 1 < len(rows) <= 4 and " " not in rows[-1] and width(rows[-1], size, font, bold) < room * 0.4:
            tied = "\u00a0".join(text.rsplit(" ", 1))
            return tied if lines(tied, size, room, font, bold) <= lines(text, size, room, font, bold) else text
    return text


def height(paragraphs: list[str], size: float, room: float, font: str, bold: bool = False, gap: float = 0) -> float:
    """In inches. ``gap`` is the space between two paragraphs, in sizes of the font."""
    rows = sum(lines(paragraph, size, room, font, bold) for paragraph in paragraphs)
    return (rows * LINE + gap * (len(paragraphs) - 1)) * size / 72


def fits(paragraphs: list[str], size: float, w: float, h: float, font: str, bold: bool = False, gap: float = 0) -> bool:
    return height(paragraphs, size, w, font, bold, gap) <= h + 0.01


def best_size(paragraphs: list[str], w: float, h: float, largest: int, smallest: int, font: str,
              bold: bool = False, gap: float = 0) -> int | None:
    """The largest size at which the text stays in its box. None when even the smallest is too large."""
    return next((s for s in range(largest, smallest - 1, -1) if fits(paragraphs, s, w, h, font, bold, gap)), None)


def longest(text: str, w: float, h: float, size: int, font: str, bold: bool = False, gap: float = 0) -> int:
    """How many characters of a text like this one fit."""
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if fits(text[:middle].split("\n"), size, w, h, font, bold, gap):
            low = middle
        else:
            high = middle - 1
    return max(1, int(low * 0.95))  # other words break a little differently


def balanced(text: str, size: float, room: float, font: str, bold: bool = False) -> float:
    """The width at which a short text breaks into lines of about the same length, not with one word alone at the end."""
    count = lines(text, size, room, font, bold)
    if not 1 < count <= 4:
        return room
    low, high = room / 2, room
    while high - low > 0.02:
        middle = (low + high) / 2
        low, high = (low, middle) if lines(text, size, middle, font, bold) <= count else (middle, high)
    return high
