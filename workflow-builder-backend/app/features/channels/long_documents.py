"""Documents that are too long for a message. Their pages are kept beside the upload, and an agent opens what it needs.

The upload has its owner in its path (see ``shared_files.whose``), and so do its pages. They go when it goes
(see ``storage_dal.delete_file``), so also the next question in the chat finds them, in any container.
"""

import asyncio
import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from app.dal import storage_dal
from app.features.shared_files.whose import may_be_read_by_run
from app.utils.logger import get_logger

logger = get_logger(__name__)

MAX_CHARS = 40_000  # of the documents that stand in a message as a whole
_BEGINNING = 4_000
_PAGE_CHARS = 3_000  # of a page where the file has none, as in documents-reader
_AROUND = 150  # characters before and after what was found


def split(text: str) -> list[str]:
    """Pages for a text that has none, each of whole lines unless a line is longer than a page."""
    pages, page, size = [], [], 0
    for line in text.splitlines(keepends=True):
        for start in range(0, len(line), _PAGE_CHARS):
            part = line[start:start + _PAGE_CHARS]
            if page and size + len(part) > _PAGE_CHARS:
                pages.append("".join(page))
                page, size = [], 0
            page.append(part)
            size += len(part)
    return [*pages, "".join(page)] if page else pages


def numbered(pages: list[str], first: int = 1) -> str:
    return "\n\n".join(f"--- Page {number} ---\n{text}" for number, text in enumerate(pages, first))


@dataclass
class Room:
    """What the documents of one message may still put into it. One after the other takes its part."""

    chars: int = MAX_CHARS

    async def take(self, pages: list[str]) -> tuple[str, int, bytes]:
        """``_lay_out`` in what is left of it."""
        laid_out = await asyncio.to_thread(_lay_out, pages, max(self.chars, _BEGINNING))
        self.chars -= len(laid_out[0])
        return laid_out

    def places(self, count: int) -> list["Place"]:
        """One for each of so many files that are read at the same time, in their order."""
        over = [asyncio.Event() for _ in range(count)]
        return [Place(self, over[:number], over[number]) for number in range(count)]


@dataclass
class Place:
    """The place of one file in a ``Room``: it takes its part after all files before it, whichever is read first."""

    room: Room
    before: list[asyncio.Event]
    over: asyncio.Event = field(default_factory=asyncio.Event)  # it has its part, or needs none

    async def take(self, pages: list[str]) -> tuple[str, int, bytes]:
        for file in self.before:
            await file.wait()
        try:
            return await self.room.take(pages)
        finally:
            self.over.set()


def _lay_out(pages: list[str], room: int) -> tuple[str, int, bytes]:
    """The text as a whole, or when that is too long its beginning, how many pages it has and these as JSON."""
    text = numbered(pages) if len(pages) > 1 else pages[0]
    if len(text) <= room:
        return text, 0, b""
    pages = pages if len(pages) > 1 else split(text)
    return text[:_BEGINNING], len(pages), json.dumps(pages).encode()


async def fitted(
    attachment: dict[str, Any], pages: list[str], note: str = "", room: Room | Place | None = None,
) -> dict[str, Any]:
    """``attachment`` with its text, or when that is too long with its beginning and its pages in the storage.

    One page is a text that has no pages. ``note`` is what the agent has to know about the whole.
    ``room`` is the same for all files of a message. One that is no longer than a beginning always stays whole.
    """
    text, total, data = await (room or Room()).take(pages)
    beginning = note + text
    if not total:
        return {**attachment, "extracted_text": beginning}
    try:
        await storage_dal.keep_pages(attachment["storage_path"], data)
    except Exception as exc:
        logger.error("The pages of a document were not kept: %s", type(exc).__name__)
        end = "[The rest of this document was not read. Tell the user so, because you do not know what it says.]"
        return {**attachment, "extracted_text": f"{beginning}\n{end}"}
    return {**attachment, "extracted_text": beginning, "total_pages": total, "long_document": True}


async def pages_of(path: str, user_id: str | None, channel_id: str | None) -> list[str] | None:
    """The pages of a document for a run that works for this person, or for this channel. None when it has none for it."""
    if not may_be_read_by_run(path, user_id, channel_id):
        return None
    try:
        data = await storage_dal.download_file(storage_dal.pages_path(path))
        return await asyncio.to_thread(json.loads, data)
    except Exception as exc:
        logger.warning("The pages of a document could not be loaded: %s", type(exc).__name__)
        return None


def _plain(text: str) -> str:
    """``text`` without accents and capitals, each letter at the same place."""
    letters = {c: unicodedata.normalize("NFKD", c)[0].casefold()[:1] or c for c in set(text)}
    return text.translate(str.maketrans(letters))


def find(pages: list[str], words: str) -> tuple[bool, list[tuple[int, str]]]:
    """The pages that have all these words, each with the text around one. When there are none: those that have any."""
    wanted = list(dict.fromkeys(re.findall(r"\w+", _plain(unicodedata.normalize("NFKC", words)))))
    whole: list[tuple[int, str]] = []
    part: list[tuple[int, str]] = []
    for number, page in enumerate(pages, 1):
        text = " ".join(unicodedata.normalize("NFKC", page).split())
        plain = _plain(text)
        places = [place for word in wanted if (place := plain.find(word)) >= 0]
        if not places:
            continue
        place = plain.find(" ".join(wanted))
        place = place if place >= 0 else places[0]
        near = text[max(0, place - _AROUND):place + _AROUND]
        (whole if len(places) == len(wanted) else part).append((number, near))
    return bool(whole), whole or part
