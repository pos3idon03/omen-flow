"""The text of the pages of a PDF, and their images for a model. All work is done in short processes."""

import sys
import unicodedata
from collections import Counter
from collections.abc import Iterator, Sequence
from typing import Any, NamedTuple

from app.utils.short_process import Allowance, in_short_process

MOST_PAGES = 10_000  # of a file. A small one can claim millions
_DPI = 150
_MAX_SIDE = 2000  # pixels. A page may be given any size, and its image has to fit into the memory.

_HARDLY_ANY = 20  # letters and digits, such as a page number
_BESIDE_A_SCAN = 500  # letters and digits: a scan can have a stamp, a header or a signature as text
_MOSTLY_IMAGE = 0.5  # of the page
_MORE_THAN_A_LOGO = 0.05  # of the page
_DRAWN_LETTERS = 200  # shapes on a page without text, where each letter is a drawing, or parts of one shape for all of them
_MOST_ON_A_PAGE = 1_000_000  # characters
_LINES_OF_A_TABLE = range(4, 2000)  # more are a map or a plan, in which the search for tables takes minutes
_MOST_BREAKS = 3


class Page(NamedTuple):
    text: str
    scanned: bool  # what it says is in an image, so only a model can read it
    has_text: bool = False  # of its own, if only a few words above such an image
    maybe_background: bool = False  # more than a few, above images that cover most of it


def _open(file_bytes: bytes) -> Any:
    import fitz

    return fitz.open(stream=file_bytes, filetype="pdf")


def _total(file_bytes: bytes) -> Iterator[int]:
    yield len(_open(file_bytes))


def _draw(file_bytes: bytes, indexes: Sequence[int]) -> Iterator[tuple[int, bytes | None]]:
    import fitz

    document = _open(file_bytes)
    for index in indexes:
        try:
            page = document[index]
            scale = min(_DPI / 72, _MAX_SIDE / max(page.rect.width, page.rect.height))
            image = page.get_pixmap(matrix=fitz.Matrix(scale, scale)).tobytes("png")
        except Exception:
            image = None
        yield index, image


def _text_flags() -> int:
    import fitz

    return fitz.TEXTFLAGS_TEXT & ~fitz.TEXT_CID_FOR_UNKNOWN_UNICODE  # which invents letters where a font does not say them


def _markdown(rows: list[list[str | None]]) -> str:
    lines = [" | ".join(" ".join((cell or "").split()).replace("|", "\\|") for cell in row) for row in rows]
    lines.insert(1, " | ".join("---" for _ in rows[0]))
    return "\n".join(f"| {line} |" for line in lines)


def _with_tables(page: Any, plain: str) -> str:
    """The text of a page with its ruled tables as Markdown, each where it stands."""
    import fitz

    found = page.find_tables(use_layout=False).tables  # with the layout model it needs five times the time and memory
    tables = [t for t in found if t.row_count > 1 and t.col_count > 1]
    if not tables:
        return plain
    areas = [fitz.Rect(t.bbox) * page.derotation_matrix for t in tables]
    waiting = {number: _markdown(t.extract()) for number, t in enumerate(tables)}
    parts: list[str] = []
    for block in page.get_text("dict", flags=_text_flags())["blocks"]:
        for line in block.get("lines", ()):
            left, top, right, bottom = line["bbox"]
            middle = fitz.Point((left + right) / 2, (top + bottom) / 2)
            table = next((number for number, area in enumerate(areas) if middle in area), None)
            if table is None:
                parts.append("".join(span["text"] for span in line["spans"]))
            elif table in waiting:
                parts.append(waiting.pop(table))
    text = "\n".join(parts)
    return text if _letters(text) == _letters(plain) else plain


def _letters(text: str) -> int:
    return sum(map(str.isalnum, text))


def _unknown(text: str) -> int:
    """How many characters a font left without their letter: private ones, control characters, accents on no letter."""
    count, before = 0, ""
    for c in text:
        if unicodedata.combining(c):
            count += not before.isalpha()
            continue
        count += c == "\ufffd" or "\ue000" <= c <= "\uf8ff" or unicodedata.category(c) == "Cc" and not c.isspace()
        before = c
    return count


def _is_drawn(page: Any, shapes: list[tuple[str, tuple]], whole: float) -> bool:
    """Whether the letters are drawings: each of its own, or all as one that is larger than a logo."""
    import fitz

    fills = sum(kind == "fill-path" for kind, _ in shapes)
    if not fills or fills >= _DRAWN_LETTERS:
        return bool(fills)
    return any(
        len(drawing["items"]) >= _DRAWN_LETTERS and abs(fitz.Rect(drawing["rect"])) > _MORE_THAN_A_LOGO * whole
        for drawing in page.get_cdrawings() if "f" in drawing["type"]
    )


def _share(page: Any, area: tuple) -> float:
    """How much of the page this area covers."""
    import fitz

    page_area = page.rect * page.derotation_matrix
    return abs(fitz.Rect(area) & page_area) / abs(page_area)


def _images(page: Any, shapes: list[tuple[str, tuple]]) -> float:
    return sum(_share(page, area) for kind, area in shapes if kind.startswith("fill-im"))


def _is_readable(text: str, letters: int) -> bool:
    return _unknown(text) <= max(letters / 4, 20)


def _is_scanned(page: Any, text: str, shapes: list[tuple[str, tuple]]) -> bool:
    letters = _letters(text)
    if not _is_readable(text, letters):
        return True
    images = _images(page, shapes)
    if letters < _HARDLY_ANY and (images > _MORE_THAN_A_LOGO or _is_drawn(page, shapes, abs(page.rect))):
        return True
    return letters < _BESIDE_A_SCAN and images >= _MOSTLY_IMAGE


def _above_a_background(file_bytes: bytes, indexes: Sequence[int]) -> Iterator[int | None]:
    """Which of these pages are covered only by a picture that others of them show at the same place. None is a step.

    The picture is known by its content: ``get_image_info(xrefs=True)`` would do that too, but for each page
    it unpacks every image that is listed there, and LibreOffice lists those of the whole file on each.
    """
    document = _open(file_bytes)
    covered: dict[int, float] = {}
    large: dict[int, dict[tuple, float]] = {}
    for index in indexes:
        page = document[index]
        covered[index] = _images(page, page.get_bboxlog())
        large[index] = {
            (image["digest"], *map(round, image["bbox"])): share  # one long picture can go on from page to page
            for image in page.get_image_info(hashes=True) if (share := _share(page, image["bbox"])) >= _MOSTLY_IMAGE
        }
        yield None
    shown = Counter(picture for pictures in large.values() for picture in pictures)
    for index, pictures in large.items():
        if covered[index] - sum(share for picture, share in pictures.items() if shown[picture] > 1) < _MOSTLY_IMAGE:
            yield index


def _texts(file_bytes: bytes, first: int, tables: bool) -> Iterator[int | Page | None]:
    """How many pages there are, then each page from ``first`` on."""
    document = _open(file_bytes)
    if document.needs_pass:
        return
    yield len(document)
    for index in range(first, min(len(document), MOST_PAGES)):
        try:
            page = document[index]
            text = page.get_text(flags=_text_flags()).strip()
            if len(text) > _MOST_ON_A_PAGE:
                raise ValueError("too much text for a page")
            shapes = page.get_bboxlog()
            letters = _letters(text)
            has_text = letters > 0 and _is_readable(text, letters)
            maybe_background = has_text and letters >= _HARDLY_ANY and _images(page, shapes) >= _MOSTLY_IMAGE
            made = Page(text, _is_scanned(page, text, shapes), has_text, maybe_background)
        except Exception:
            yield None
            continue
        if tables and not made.scanned and sum("path" in kind for kind, _ in shapes) in _LINES_OF_A_TABLE:
            try:
                made = made._replace(text=_with_tables(page, text))
            except Exception:  # the text is there without them
                pass
        yield made


async def count_pages(file_bytes: bytes, allowance: Allowance | None = None) -> int | None:
    """None when the file cannot be opened."""
    made, _ = await in_short_process(_total, file_bytes, allowance=allowance)
    return made[0] if made else None


async def read_pages(file_bytes: bytes, allowance: Allowance | None = None) -> tuple[list[Page | None], int]:
    """The first ``MOST_PAGES``, for free, and how many there are. None for one that was not read.

    Nothing when the file cannot be opened.
    """
    allowance = allowance or Allowance()
    pages, total = await _read_each(file_bytes, allowance)
    covered = [index for index, page in enumerate(pages) if page and page.maybe_background]
    if len(covered) > 1 and any(pages[index].scanned for index in covered):
        made, _ = await in_short_process(_above_a_background, file_bytes, covered, allowance=allowance)
        for index in made:
            if index is not None:
                pages[index] = pages[index]._replace(scanned=False)
    return pages, total


async def _read_each(file_bytes: bytes, allowance: Allowance) -> tuple[list[Page | None], int]:
    total, most, breaks = 0, 0, 0
    pages: list[Page | None] = []
    while True:
        made, finished = await in_short_process(_texts, file_bytes, len(pages), not breaks, allowance=allowance)
        if made:
            total = made[0]
            most = min(total, MOST_PAGES)
            pages += made[1:]
        breaks += 1
        if finished or breaks > _MOST_BREAKS:
            return pages + [None] * (most - len(pages)), total
        if breaks > 1 and len(pages) < most:  # the first time the same page gets another chance, without a search for tables
            pages.append(None)


async def draw_pages(file_bytes: bytes, indexes: Sequence[int], allowance: Allowance | None = None) -> dict[int, bytes]:
    """The images of these pages, as PNG. Without those that cannot be drawn."""
    allowance = allowance or Allowance()
    allowance.bytes = sys.maxsize  # an image has its limit in pixels
    images: dict[int, bytes | None] = {}
    left = list(indexes)
    while left:
        made, _ = await in_short_process(_draw, file_bytes, left, allowance=allowance)
        images.update(made)
        left = left[len(made) + 1:]  # it broke at the one after those that were made
    return {index: image for index, image in images.items() if image}
