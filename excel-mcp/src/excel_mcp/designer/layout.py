"""Where everything stands on a sheet: blocks in rows, on columns and lines that they have to share.

A column of Excel has one width from top to bottom, so blocks with columns of their own (tables, inputs, results) decide
the columns. Cards, charts and texts take whole columns from these, as close to their share of the page as they get.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from excel_mcp.designer.page import GAP, Area

PAGE = 1040  # pixels between the margins
_MOST = 1.8  # how much wider than its need a column becomes, to fill the page


@dataclass
class Part:
    """A block that knows what it needs."""

    draw: Callable[[Area], None]
    lines: Callable[[list[int]], list[int]]  # the heights of its lines, when it knows the widths
    columns: list[int] | None = None  # the widths its own columns need. None: it takes any place
    place: Callable[[Area], None] | None = None  # told before anything is drawn, so that formulas find it
    cards: int = 0  # so many cards side by side, in a row of their own
    least: int = 260  # the width that a block without columns needs
    tall: int = 0  # the height that a block without lines needs
    airy: tuple[int, int, int] | None = None  # these lines may grow up to so many pixels
    title: Any = ""  # words, or a live text
    note: Any = ""
    width: float = 1


@dataclass
class Row:
    parts: list[Part]
    spans: list[list[tuple[int, int]]] = field(default_factory=list)

    @property
    def fixed(self) -> bool:
        return any(part.columns for part in self.parts)


def split(rows: list[list[Part]]) -> list[Row]:
    """Cards always get a row of their own, whatever the plan says."""
    found = []
    for row in rows:
        together: list[Part] = []
        for part in row:
            if part.cards:
                if together:
                    found.append(Row(together))
                    together = []
                found.append(Row([part]))
            else:
                together.append(part)
        if together:
            found.append(Row(together))
    return found


def columns(rows: list[Row]) -> list[int]:
    """The widths of the columns, in pixels. Each row learns which of them its blocks take."""
    if not any(row.fixed for row in rows):
        return _free(rows)
    widths: list[int] = []
    for row in sorted((row for row in rows if row.fixed), key=lambda row: -sum(len(p.columns or [0]) + 1 for p in row.parts)):
        _fit(row, widths)
    fixed, needs = [row for row in rows if row.fixed], list(widths)
    for row in fixed:
        for part, spans in zip(row.parts, row.spans):
            if not part.columns and spans[0][0] == spans[0][1]:  # a chart may be narrower than its share
                needs[spans[0][0]] = min(needs[spans[0][0]], part.least)
    _fill(fixed, widths)
    cards = max((row.parts[0].cards for row in rows), default=0)
    for row in sorted(rows, key=lambda row: -row.parts[0].cards):
        if not row.fixed:
            count = row.parts[0].cards or len(row.parts)
            while len(widths) < count:
                widths.append(round(max(160, (PAGE - sum(widths)) / (count - len(widths)))))
            needs += [60] * (len(widths) - len(needs))
            spans = _shared(widths, [1] * count if row.parts[0].cards else [p.width for p in row.parts])
            if cards and count == cards and row.parts[0].cards:
                _even(widths, needs, spans)
                cards = 0  # what comes later takes the columns as they are
            row.spans = [spans] if row.parts[0].cards else [[span] for span in spans]
    return widths


def _free(rows: list[Row]) -> list[int]:
    """No table decides, so all edges of all blocks become edges of columns."""
    edges: list[int] = [0, PAGE]

    def edge(at: float) -> int:
        near = min(edges, key=lambda e: abs(e - at))
        if abs(near - at) > 10:
            edges.append(round(at))
            return round(at)
        return near

    boxes = []
    for row in sorted(rows, key=lambda row: -(row.parts[0].cards or len(row.parts))):
        weights = [1.0] * row.parts[0].cards if row.parts[0].cards else [part.width for part in row.parts]
        room, at, found = PAGE - GAP * (len(weights) - 1), 0.0, []
        for weight in weights:
            end = at + room * weight / sum(weights)
            found.append((edge(at), edge(end)))
            at = end + GAP
        boxes.append((row, found))
    edges.sort()
    for row, found in boxes:
        spans = [(edges.index(start), edges.index(end) - 1) for start, end in found]
        row.spans = [spans] if row.parts[0].cards else [[span] for span in spans]
    return [b - a for a, b in zip(edges, edges[1:])]


def _fit(row: Row, widths: list[int]) -> None:
    """Puts the blocks of a row on the columns that are there, and adds columns at the right."""
    at, shares = 0, sum(part.width for part in row.parts)
    for number, part in enumerate(row.parts):
        if number:
            if at == len(widths):
                widths.append(GAP + 8)
            at += 1
        first = at
        if part.columns:
            for need in part.columns:
                if at < len(widths):
                    widths[at] = max(widths[at], need)
                else:
                    widths.append(need)
                at += 1
        else:
            wanted = max(part.least, PAGE * part.width / shares * 0.8)
            last = number == len(row.parts) - 1
            while at < len(widths) and (last or sum(widths[first:at]) < wanted):
                at += 1
            missing = (part.least if last and at > first else wanted) - sum(widths[first:at])
            if missing > 0:
                widths.append(round(missing))
                at += 1
        row.spans.append([(first, at - 1)])


def _fill(rows: list[Row], widths: list[int]) -> None:
    """Widens the columns until the page is full, and a chart at the right before all others."""
    missing = PAGE - sum(widths)
    if missing <= 0:
        return
    ends = [row for row in rows if row.parts[-1].columns is None and row.spans[-1][0][1] == len(widths) - 1]
    if ends:
        own = min(missing, round(0.35 * PAGE))
        widths[-1] += own
        missing -= own
    if missing > 0:
        wide = [i for i, w in enumerate(widths) if w > GAP + 8]
        more = min(missing, round(sum(widths[i] for i in wide) * (_MOST - 1)))
        total = sum(widths[i] for i in wide)
        for i in wide:
            widths[i] += round(more * widths[i] / total)
    rest = PAGE - sum(widths)
    if rest > 40:
        widths.append(rest)


def _shared(widths: list[int], weights: list[float]) -> list[tuple[int, int]]:
    """Cuts the columns into neighbours with about the wanted shares."""
    count, whole = len(weights), sum(widths)
    best: dict[tuple[int, int], tuple[float, list[int]]] = {(0, 0): (0, [])}
    for part in range(1, count + 1):
        goal = whole * weights[part - 1] / sum(weights)
        for end in range(part, len(widths) - (count - part) + 1):
            options = [(best[part - 1, start][0] + (sum(widths[start:end]) - goal) ** 2, [*best[part - 1, start][1], end])
                       for start in range(part - 1, end) if (part - 1, start) in best]
            if options:
                best[part, end] = min(options)
    cuts = [0, *best[count, len(widths)][1]]
    return [(a, b - 1) for a, b in zip(cuts, cuts[1:])]


def _even(widths: list[int], needs: list[int], spans: list[tuple[int, int]]) -> None:
    """Makes the cards of a row equally wide, as far as the columns under them allow it."""
    whole = sum(widths)
    least = [sum(needs[a:b + 1]) for a, b in spans]
    goal = min(max(whole / len(spans), max(least)), whole * 1.2 / len(spans))
    for (a, b), need in zip(spans, least):
        for i in range(a, b + 1):
            widths[i] = round(max(needs[i], needs[i] + (goal - need) * needs[i] / need))


def heights(row: Row, widths: list[int]) -> tuple[list[int], list[list[int]]]:
    """The heights of the lines that the blocks of a row share, and the widths each block was measured with."""
    measured, lines, room = [], [], []
    for part, spans in zip(row.parts, row.spans):
        own = widths[spans[0][0]:spans[0][1] + 1] if part.columns else [sum(widths[a:b + 1]) for a, b in spans]
        measured.append(own)
        found = part.lines(own)
        if part.columns or part.cards:
            for i, height in enumerate(found):
                if i < len(lines):
                    lines[i] = max(lines[i], height)
                else:
                    lines.append(height)
        else:
            room.append(max(part.tall, sum(found)))
    missing = max(room, default=0) - sum(lines)
    airy = next((part.airy for part in row.parts if part.airy), None)
    if missing > 0 and airy:
        first, last, most = airy
        for i in range(first, last + 1):
            more = min(max(0, most - lines[i]), missing // (last - first + 1))
            lines[i] += more
    missing = max(room, default=0) - sum(lines)
    while missing > 0:
        lines.append(min(20, max(missing, 8)))
        missing -= 20
    return lines, measured
