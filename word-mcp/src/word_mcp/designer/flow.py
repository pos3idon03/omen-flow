"""Where things stand on the pages, worked out from the widths of the letters, because no Word runs here.

This gives the contents their page numbers. Where the answer could go either way, the writer is told to start a new page
at that place, so that the number is right in every program.
"""

from __future__ import annotations

from typing import Any

CLOSE = 60  # points: what is lower than this moves no heading to another page


class Flow:
    """Heights in points. ``strict`` is for a document with contents, whose page numbers must be right."""

    def __init__(self, room: float, strict: bool):
        self.room, self.strict = room, strict
        self.y, self.page = 0.0, 1
        self.pages: dict[int, int] = {}  # of each heading
        self.breaks: list[Any] = []  # what must begin a new page
        self._gap = 0.0
        self._since = 0.0  # points since the place was certain
        self._chain: list[tuple[float, float]] = []  # what stays together: the space before, and the height
        self._first: Any = None
        self._heads: list[int] = []
        self._low = 0.0

    def left(self) -> float:
        """The height that is left on this page."""
        return self.room - self.y - sum(map(sum, self._chain)) - self._gap - self._doubt()

    def add(self, heights: list[float], before: float = 0, after: float = 0, *, keep: bool = False, first: Any = None,
            head: int | None = None, low: float = 0, repeated: float = 0) -> None:
        """Lines or rows. ``keep`` holds the last one to what follows. ``low``: the share of a page that a chapter needs
        below it. ``repeated``: the height of the head that a table repeats on each page."""
        for i, height in enumerate(heights):
            if not self._chain:
                self._first, self._low = first if i == 0 else None, low
            if head is not None and i == 0:
                self._heads.append(head)
            self._chain.append((0 if i else max(self._gap, before), height))
            if i < len(heights) - 1 or not keep:
                self._place(repeated if i else 0)
        self._gap = after

    def new_page(self) -> None:
        if self._chain:
            self._place(0)
        self.y, self.page, self._since, self._gap = 0, self.page + 1, 0, 0

    def _doubt(self) -> float:
        return min(40, 8 + 0.02 * self._since)

    def _place(self, repeated: float) -> None:
        tall = sum(map(sum, self._chain))
        spare = self.room - self.y - tall
        matters = self.strict and self._first is not None and (self._heads or tall > CLOSE)
        near_foot = matters and self.room - self.y < self._low * self.room
        if self.y and (spare < 0 or near_foot or matters and spare < self._doubt()):
            # What surely does not fit moves by itself. A break there would leave a page with the one line that ran over.
            if matters and spare > -self._doubt():
                self.breaks.append(self._first)
            else:
                tall -= self._chain[0][0]
            if len(self._chain) > 1 or tall > CLOSE:
                self._since = 0
            self.y, self.page, tall = 0, self.page + 1, tall + repeated
        for head in self._heads:
            self.pages[head] = self.page
        self.y += tall
        self._since += tall
        while self.y > self.room + 0.5:
            self.y, self.page = self.y - self.room, self.page + 1
        self._chain, self._heads, self._first = [], [], None
