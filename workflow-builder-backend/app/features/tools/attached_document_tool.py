"""The tools that open a long document somebody attached. Every agent in whose conversation there is one has them."""

import asyncio
import re
from collections.abc import Collection
from typing import Any

from langchain_core.tools import tool

from app.features.channels import long_documents
from app.features.tools.web_tools import limits

READ, SEARCH = "read_attached_document", "search_attached_document"
_NAMED_RE = re.compile(rf"{READ}\(document='([^'\n]{{1,1024}})'")
_FOR_THE_LAST_LINE = 200  # characters
_MOST_FOUND = 30  # pages


def named_in(text: str) -> list[str]:
    """The long documents that a text says how to open, see ``build_human_message``. Anybody can have written it."""
    return list(dict.fromkeys(_NAMED_RE.findall(text)))


def create_attached_document_tools(documents: Collection[str], user_id: str | None, channel_id: str | None) -> list[Any]:
    """For the ``documents`` of a conversation, with a run that works for this person, or for this channel.

    The paths of the documents come out of the text of messages, so whose they are is checked at each call.
    """
    async def pages_of(document: str) -> list[str]:
        pages = await long_documents.pages_of(document, user_id, channel_id) if document in documents else None
        if not pages:
            raise LookupError(
                "Error: there is no such document in this conversation. These can be opened: " + ", ".join(documents),
            )
        return pages

    @tool(READ)
    async def read(document: str, start_page: int = 1) -> str:
        """Read the pages of a long attached document from start_page on, as many as fit into one answer.

        Args:
            document: The document, as the message with the file names it.
            start_page: The first page to read. Page 1 is the beginning.
        """
        try:
            pages = await pages_of(document)
        except LookupError as exc:
            return str(exc)
        start, total = max(start_page, 1), len(pages)
        if start > total:
            return f"Error: this document has only {total} pages."
        room = limits().chars - _FOR_THE_LAST_LINE
        end, size = start - 1, 0
        while end < total and (size := size + len(long_documents.numbered([pages[end]], end + 1)) + 2) <= room:
            end += 1
        if end < start:
            return (
                f"{long_documents.numbered([pages[start - 1]], start)[:room]}\n\n[Page {start} of {total} is too long for one "
                f"answer, so its end is missing here. {SEARCH} finds words in it. Go on with start_page={start + 1}.]"
            )
        more = f"Go on with start_page={end + 1}." if end < total else "This is the end of the document."
        return f"{long_documents.numbered(pages[start - 1:end], start)}\n\n[Pages {start}-{end} of {total}. {more}]"

    @tool(SEARCH)
    async def search(document: str, words: str) -> str:
        """Find the pages of a long attached document that have all these words, with the text around them.

        Args:
            document: The document, as the message with the file names it.
            words: The words to find, in the language of the document. Accents and capitals do not matter.
        """
        try:
            pages = await pages_of(document)
        except LookupError as exc:
            return str(exc)
        all_words, found = await asyncio.to_thread(long_documents.find, pages, words)
        if not found:
            return f"None of the {len(pages)} pages has any of these words. Try other words, or read the pages."
        room = limits().chars - _FOR_THE_LAST_LINE
        shown: list[str] = []
        for number, near in found[:_MOST_FOUND]:
            shown.append(f"Page {number}: ...{near}...")
            if len("\n\n".join(shown)) > room:
                shown.pop()
                break
        head = "have all these words" if all_words else "have some of these words, none has all"
        rest = f", the first {len(shown)} are shown" if len(shown) < len(found) else ""
        return "\n\n".join([f"[{len(found)} of {len(pages)} pages {head}{rest}.]", *shown])

    return [read, search]
