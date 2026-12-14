"""Draws the pages of a PDF as images, in a process of its own.

PyMuPDF holds Python's lock while it draws, so in a thread it would stop the whole
server as well. A file that breaks it ends that process and nothing else.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from concurrent.futures import ProcessPoolExecutor
from contextlib import asynccontextmanager
from functools import partial
from multiprocessing import get_context
from typing import Any

_DPI = 150
_MAX_SIDE = 4000  # pixels. A page may be given any size, and its image has to fit into the memory.

_document: Any = None  # in the other process


def _open(file_bytes: bytes) -> int:
    global _document
    import fitz

    _document = fitz.open(stream=file_bytes, filetype="pdf")
    return len(_document)


def _draw(index: int) -> bytes:
    import fitz

    page = _document[index]
    scale = min(_DPI / 72, _MAX_SIDE / max(page.rect.width, page.rect.height))
    return page.get_pixmap(matrix=fitz.Matrix(scale, scale)).tobytes("png")


@asynccontextmanager
async def open_pdf(file_bytes: bytes) -> AsyncIterator[tuple[int, Callable[[int], Awaitable[bytes]]]]:
    """How many pages it has, and what draws one of them as a PNG."""
    # "spawn", because a copy of a process with threads can hang.
    pool = ProcessPoolExecutor(1, mp_context=get_context("spawn"))
    run = partial(asyncio.get_running_loop().run_in_executor, pool)
    try:
        yield await run(_open, file_bytes), partial(run, _draw)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
