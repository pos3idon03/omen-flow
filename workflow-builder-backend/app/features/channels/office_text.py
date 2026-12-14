"""The text of Word, Excel, PowerPoint, web and text files, read inside the backend.

Only bytes are converted, never an address or a path, and only by the converter for that type: so
nothing that a file says is fetched or opened.
"""

import asyncio
import io
import re
import zipfile
from collections.abc import Iterable, Iterator
from itertools import chain

from app.utils import short_process
from app.utils.short_process import in_short_process

MAX_UNPACKED = 200 * 1024 * 1024  # bytes: an Office file is a ZIP file, and a small one can hold gigabytes

_PIECE = 100_000  # characters

_SLIDE = re.compile(r"\s*<!-- Slide number: \d+ -->\s*")
# In Markdown: one that is in the file itself, or in a presentation, where it has the name of its shape.
_PICTURE = re.compile(r"!\[([^\]]*)\]\((?:data:[^)]*|(\w*\.jpg))\)")
_DRAWINGS = {  # what no converter reads
    "document": r"word/(charts/chart|diagrams/data)\d*\.xml", "powerpoint": r"ppt/diagrams/data\d*\.xml", "excel": r"xl/media/.+",
}
_REST = "\n[The rest of this file was not read.]"
_CUT = (
    "[Only the first part of this file was read. "
    "Tell the user that the rest was not read, so you do not know what it says.]\n\n"
)
_LATIN_BESIDE_GREEK = re.compile(r"[A-Za-z][Ͱ-Ͽ]|[Ͱ-Ͽ][A-Za-z]")
_NOT_ASCII = re.compile(rb"[\x00-\x7f]?[\x80-\xff]+[\x00-\x7f]?")


class NotReadableError(Exception):
    """No text can be found in the file."""


def _sample(data: bytes) -> bytes:
    """The first letters that are not ASCII, with what stands beside them, about ``_PIECE`` of them. For one byte a letter."""
    found = b""
    for start in range(0, len(data), _PIECE):
        part = data[start:start + _PIECE]
        if not part.isascii():
            found += b" ".join(_NOT_ASCII.findall(part)) + b" "
        if len(found) >= _PIECE:
            break
    return found


def _is_greek(data: bytes) -> bool:
    """Whether what could be cp1253 is. "café" has no Greek letter: that file is from a Windows of Western Europe."""
    text = _sample(data).decode("cp1253", "replace")
    return len(_LATIN_BESIDE_GREEK.findall(text)) <= len(re.findall(r"[Ͱ-Ͽ]{3}", text))


def decode(data: bytes, declared: str | None = None) -> str:
    """The text of a file that does not say how its letters are written. ``declared`` is what a web page says."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    else:
        encodings = ["utf-8-sig", *([declared] if declared else []), "cp1253", "cp1252"]
    for encoding in encodings:
        if encoding == "cp1253" and not _is_greek(data):
            continue
        try:
            text = data.decode(encoding)
        except (UnicodeError, LookupError):
            continue
        if "\0" in text:
            break
        return text
    raise NotReadableError


def _check_size(archive: zipfile.ZipFile) -> None:
    if sum(entry.file_size for entry in archive.infolist()) > MAX_UNPACKED:  # it unpacks no more than the sizes given there
        raise NotReadableError


def _repeated(archive: zipfile.ZipFile, part: str) -> str:
    """What stands in each ``header`` or ``footer`` of a Word file, once."""
    from docx.oxml import parse_xml
    from docx.oxml.ns import qn

    lines = [
        "".join((piece.text or "") if piece.tag == qn("w:t") else " " for piece in paragraph.iter(qn("w:t"), qn("w:tab"))).strip()
        for name in sorted(archive.namelist()) if re.fullmatch(rf"word/{part}\d*\.xml", name)
        for paragraph in parse_xml(archive.read(name)).iter(qn("w:p"))
    ]
    return "\n".join(dict.fromkeys(filter(None, lines)))


def _in_pieces(lines: Iterable[str]) -> Iterator[str]:
    """The text in parts of some size, so that those before a limit are kept."""
    waiting, size = [], 0
    for line in chain(lines, [None]):
        if line is not None:
            waiting.append(f"{line}\n")
            size += len(line)
        if size >= _PIECE or line is None:
            text = "".join(waiting)
            yield from (text[start:start + _PIECE] for start in range(0, len(text), _PIECE))
            waiting, size = [], 0


def _without_pictures(text: str) -> tuple[str, int]:
    """Only their descriptions stay, unless that is the name of the picture or its file."""
    def description(found: re.Match) -> str:
        said, file = found.groups()
        is_name = re.fullmatch(r"\S+\.\w{2,5}", said) or re.sub(r"\W", "", said) + ".jpg" == file
        return "" if is_name else said

    return _PICTURE.subn(description, text)


def _convert(file_type: str, data: bytes) -> Iterator[str | int]:
    """The slides of a presentation, or the pieces of one text. At last how many pictures it has that nobody read."""
    header = footer = ""
    drawings = 0
    packed = file_type != "html" and data.startswith(b"PK")
    if packed:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            _check_size(archive)
            drawings = sum(bool(re.fullmatch(_DRAWINGS[file_type], name)) for name in archive.namelist())
            if file_type == "document":
                header, footer = _repeated(archive, "header"), _repeated(archive, "footer")
    if packed and file_type == "excel":
        from app.features.channels.document_extractor import excel_lines

        yield from _in_pieces(excel_lines(data, "workbook", whole=True))
        yield drawings
        return

    from markitdown import StreamInfo
    from markitdown.converters import DocxConverter, HtmlConverter, PptxConverter, XlsConverter

    if file_type == "html":
        from bs4.dammit import EncodingDetector

        declared = EncodingDetector.find_declared_encoding(data, is_html=True)
        converter, info = HtmlConverter(), StreamInfo(extension=".html", charset="utf-8")
        data = decode(data, declared).encode()
    elif file_type == "excel":
        converter, info = XlsConverter(), StreamInfo(extension=".xls")
    elif packed:
        converter = DocxConverter() if file_type == "document" else PptxConverter()
        info = StreamInfo(extension=".docx" if file_type == "document" else ".pptx")
    else:
        raise NotReadableError  # a .doc or .ppt of the time before 2007
    text, pictures = _without_pictures(converter.convert(io.BytesIO(data), info).markdown)
    if file_type == "powerpoint":
        yield from _SLIDE.split(text)[1:]
    else:
        yield from _in_pieces(["\n\n".join(filter(str.strip, [header, text, footer]))])
    yield pictures + drawings


async def read_office(file_type: str, data: bytes) -> tuple[list[str], str]:
    """The slides of a presentation, or one whole text, and what an agent has to know of it.

    ``NotReadableError`` when there is no text.
    """
    made, _ = await in_short_process(_convert, file_type, data)
    pictures = made.pop() if made and isinstance(made[-1], int) else None
    if not any(part.strip() for part in made):
        raise NotReadableError
    note = ""
    if pictures is None:  # it did not come to its end
        made.append(_REST)
        note = _CUT
    elif pictures:
        what = "1 picture or drawing that was" if pictures == 1 else f"{pictures} pictures or drawings that were"
        note = f"[This file has {what} not read. You do not know what they show, so say so when it matters.]\n\n"
    if file_type == "powerpoint":
        return made, note
    text, was_cut = cut("".join(made).strip("\n"))
    return [text], note if note == was_cut else was_cut + note


async def read_text_file(data: bytes, mime_type: str) -> tuple[str, str]:
    """The text of a text file or of a web page, up to the limit of a file, and what an agent has to know of it.

    ``NotReadableError`` when there is none.
    """
    if mime_type == "text/html":
        [text], note = await read_office("html", data)
        return text, note
    return await asyncio.to_thread(lambda: cut(decode(data)))


def cut(text: str) -> tuple[str, str]:
    """``text`` up to the limit of a file, and what an agent has to know of it."""
    most = short_process.MAX_CHARS
    return (f"{text[:most]}{_REST}", _CUT) if len(text) > most else (text, "")
