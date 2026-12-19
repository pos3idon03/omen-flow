"""Reads that stay whole however many rows or ids there are."""

from collections.abc import Callable, Iterator
from typing import Any

_PAGE_SIZE = 1000  # PostgREST gives no more rows at once
_IDS_PER_REQUEST = 50  # they are part of the address


def all_pages(query: Callable[[], Any]) -> list[dict[str, Any]]:
    """Every row of what ``query`` builds, which has an order. PostgREST gives only the first ones of it at a time."""
    rows: list[dict[str, Any]] = []
    while True:
        page = query().range(len(rows), len(rows) + _PAGE_SIZE - 1).execute().data or []
        rows.extend(page)
        if len(page) < _PAGE_SIZE:
            return rows


def in_parts(ids: list[str]) -> Iterator[list[str]]:
    """The ids, as many at a time as one request can name."""
    for start in range(0, len(ids), _IDS_PER_REQUEST):
        yield ids[start:start + _IDS_PER_REQUEST]


def rows_for(ids: list[str], query: Callable[[list[str]], Any]) -> list[dict[str, Any]]:
    """The rows of what ``query`` builds for some of the ids, for all of them.

    Only for queries with few rows per id, as no more than a page is read of each part. Otherwise use ``all_pages``
    inside ``in_parts``.
    """
    return [row for some in in_parts(ids) for row in query(some).execute().data]
