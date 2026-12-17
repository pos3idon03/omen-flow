"""The plan inside the PDF, so that a later request can go on from it.

It lies in the page-piece dictionary of the file (/PieceInfo), the place that the PDF standard has for data of the program
that made it. Readers show nothing of it, while an attached file would open a panel. Beside it lie marks of what the pages
held, so that we notice when somebody changed them, and the pictures: a name in a plan that somebody sent never opens a
file of the workdir.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    BooleanObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    StreamObject,
    TextStringObject,
)

from pdf_mcp.designer.pictures import MAX_PICTURES, MAX_TOGETHER, PictureError, Source

logging.getLogger("pypdf").setLevel(logging.ERROR)  # it warns of its own files
_NAME = "/OmenFlowPlan"
_LARGEST = 4_000_000


@dataclass(frozen=True)
class Stored:
    plan: dict[str, Any]
    marks: list[str]
    pictures: dict[str, bytes] = field(default_factory=dict)


def finish(blob: bytes, plan: dict[str, Any], pictures: dict[str, bytes], author: str) -> bytes:
    """The PDF of Chromium with its plan, its author and the order to show its title."""
    writer = PdfWriter(clone_from=io.BytesIO(blob))
    root = writer.root_object
    root[NameObject("/Lang")] = TextStringObject(plan["language"])
    root[NameObject("/ViewerPreferences")] = DictionaryObject({NameObject("/DisplayDocTitle"): BooleanObject(True)})
    writer.add_metadata({"/Title": plan["title"], "/Creator": "Omen Flow", **({"/Author": author} if author else {})})
    there = {stream._data: stream for stream in writer._objects
             if isinstance(stream, StreamObject) and stream.get("/Subtype") == "/Image"}
    names = DictionaryObject()
    for number, picture in enumerate(pictures.values()):
        stream = there.get(picture)  # a photo lies in the page as it is, so the file does not hold it twice
        if stream is None or stream.indirect_reference is None:
            stream = DecodedStreamObject()
            stream.set_data(picture)
            reference = writer._add_object(stream)
        else:
            reference = stream.indirect_reference
        names[NameObject(f"/P{number}")] = reference
    words = DecodedStreamObject()
    words.set_data(json.dumps({"plan": plan, "pictures": list(pictures), "marks": _marks(writer)}).encode())
    now = TextStringObject(datetime.now(timezone.utc).strftime("D:%Y%m%d%H%M%SZ"))
    root[NameObject("/PieceInfo")] = DictionaryObject({NameObject(_NAME): DictionaryObject({
        NameObject("/LastModified"): now,
        NameObject("/Private"): DictionaryObject({
            NameObject("/Plan"): writer._add_object(words.flate_encode()), NameObject("/Pictures"): names})})})
    writer.pdf_header = "%PDF-1.7"
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def get(reader: PdfReader) -> Stored | None:
    """None when the file holds no plan of ours."""
    try:
        private = reader.root_object["/PieceInfo"][_NAME]["/Private"]
        told = json.loads(_unpacked(private["/Plan"], _LARGEST))
        plan, names, marks = told["plan"], told["pictures"], told["marks"]
        if not (isinstance(plan, dict) and isinstance(plan["pages"], list) and isinstance(names, list) and isinstance(marks, list)):
            return None
        held, pictures, room = private["/Pictures"], {}, MAX_TOGETHER
        for number, name in enumerate(names[:MAX_PICTURES]):
            pictures[str(name)] = _unpacked(held[f"/P{number}"], room)
            room -= len(pictures[str(name)])
        return Stored(plan, marks, pictures)
    except Exception:  # a plan that somebody broke fails in many ways
        return None


def _unpacked(stream: StreamObject, most: int) -> bytes:
    """What a stream holds, and a photo as the file it was. A small file can unpack to gigabytes, so this stops at ``most`` bytes."""
    blob, packed = stream._data, stream["/Filter"] if "/Filter" in stream else []
    packed = packed if isinstance(packed, list) else [packed]
    if packed == ["/FlateDecode"] and "/DecodeParms" not in stream:
        blob = zlib.decompressobj().decompress(blob, most + 1)
    elif packed not in ([], ["/DCTDecode"]):
        raise ValueError("packed in a way that we never use")
    if len(blob) > most:
        raise ValueError("too large")
    return blob


def pictures_of(stored: Stored) -> Source:
    """The pictures of a PDF by the names of its plan."""
    def source(name: str) -> bytes:
        # A PDF that moved to another conversation has names that got a second tag in front.
        found = next((blob for known, blob in stored.pictures.items() if name.endswith(known)), None)
        if found is None:
            raise PictureError(f'the picture "{name}" is no longer in the file. Give the page or the theme again with a picture.')
        return found
    return source


def changed_pages(reader: PdfReader, stored: Stored) -> str | None:
    """What somebody changed since the plan was drawn, for a sentence. None when nothing."""
    now = _marks(reader)
    if len(now) != len(stored.marks):
        return "the number of pages"
    changed = [str(number) for number, (a, b) in enumerate(zip(now, stored.marks), 1) if a != b]
    return f"page {', '.join(changed)}" if changed else None


def _marks(pdf: PdfReader | PdfWriter) -> list[str]:
    """Of what stands on each page, and of notes and fields that somebody put on it."""
    marks = []
    for page in pdf.pages:
        contents = page.get_contents()
        notes = [str(note.get_object().get("/Subtype")) + str(note.get_object().get("/Contents")) for note in page.get("/Annots") or []]
        marks.append(hashlib.sha256((contents.get_data() if contents else b"") + json.dumps(notes).encode()).hexdigest()[:16])
    return marks
