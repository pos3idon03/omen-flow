"""Charts as SVG with real text. Each function draws into a box of w x h points."""

from __future__ import annotations

import math

from pdf_mcp.designer import fitting
from pdf_mcp.designer.canvas import Canvas
from pdf_mcp.designer.figures import decimals, written
from pdf_mcp.designer.svg import Drawing
from pdf_mcp.designer.theme import WHITE, is_dark

KINDS = ("column", "bar", "line", "pie", "stacked")


def colors(c: Canvas, count: int) -> list[str]:
    t = c.theme
    return [t.main, t.soft, t.accent, t.mute, t.dark, t.pale if c.on != t.pale else WHITE][:count]


def chart(c: Canvas, p: dict, y: float, h: float, name: str) -> None:
    labels, series, unit = p["labels"], p["series"], p.get("unit", "")
    places = decimals([v for s in series for v in s["values"]], unit)
    told = [[written(v, c.language, unit, places) for v in s["values"]] for s in series]
    alt = ". ".join([p.get("title") or p["chart"]] + [
        f"{s['name']}: " + ", ".join(f"{label} {one}" for label, one in zip(labels, ones)) for s, ones in zip(series, told)])
    if p["chart"] == "pie":
        return _pie(c, p, told[0], y, h, alt)
    d, top = Drawing(c.theme), 0.0
    if len(series) > 1:
        top = _legend(c, d, [s["name"] for s in series])
    hot = labels.index(p["highlight"]) if "highlight" in p else -1
    {"bar": _bars, "line": _line}.get(p["chart"], _columns)(c, d, p, told, hot, top, h, name)
    c.svg(d, 0, y, c.w, h, alt=alt)


def _width(c: Canvas, words: str, size: float, bold: bool = False) -> float:
    return fitting.width(words, size, c.theme.font, bold) * 72


def _size(c: Canvas, texts: list[str], room: float, largest: float, bold: bool = False) -> float:
    """One size at which all texts fit on one line each."""
    size = largest * c.k
    widest = max(_width(c, one, 1, bold) for one in texts)
    return max(6.5, min(size, room / widest))


def _legend(c: Canvas, d: Drawing, names: list[str]) -> float:
    size, x, y = 9 * c.k, 0.0, 0.0
    for name, color in zip(names, colors(c, len(names))):
        wide = _width(c, name, size) + 34
        if x and x + wide > c.w:
            x, y = 0, y + 15
        d.box(x, y + 1, 9, 9, color, "round", radius=2)
        d.text(name, x + 14, y + 9, size, c.ink(c.theme.body(c.on)))
        x += wide
    return y + 24


def _rows(c: Canvas, words: str, size: float, room: float) -> list[str]:
    """The words on at most two lines."""
    parts = words.split(" ")
    if _width(c, words, size) <= room or len(parts) == 1:
        return [words]
    return min(([" ".join(parts[:i]), " ".join(parts[i:])] for i in range(1, len(parts))),
               key=lambda pair: max(_width(c, one, size) for one in pair))


def _below(c: Canvas, d: Drawing, labels: list[str], step: float, start: float, y: float) -> None:
    """The names under an axis: on two lines, then smaller, then only every second one."""
    size, skip = _label_size(c, labels, step), 1
    while skip < len(labels) and max(_width(c, row, size) for one in labels[::skip] for row in _rows(c, one, size, step * skip)) > step * skip:
        skip += 1
    for i, label in enumerate(labels):
        if (len(labels) - 1 - i) % skip == 0:
            middle = start + step * (i + 0.5)
            for j, row in enumerate(_rows(c, label, size, step * skip - 4)):
                d.text(row, middle, y + size * (1 + 1.2 * j), size, c.ink(c.theme.body(c.on)), anchor="middle")


def _label_size(c: Canvas, labels: list[str], step: float) -> float:
    size = 9.5 * c.k
    while size > 7 and max(_width(c, row, size) for one in labels for row in _rows(c, one, size, step - 4)) > step - 4:
        size -= 0.5
    return size


def _foot(c: Canvas, labels: list[str], step: float) -> float:
    size = _label_size(c, labels, step)
    return size * (1.2 * max(len(_rows(c, one, size, step - 4)) for one in labels) + 0.9)


def _scale(values: list[float], low: float, high: float):
    """From a value to its place between ``low`` (the axis side) and ``high``."""
    least, most = min(0, *values), max(0, *values)
    span = (most - least) or 1
    return lambda v: low + (high - low) * (v - least) / span


def _columns(c: Canvas, d: Drawing, p: dict, told: list[list[str]], hot: int, top: float, h: float, name: str) -> None:
    t, labels, series, stacked = c.theme, p["labels"], p["series"], p["chart"] == "stacked"
    step, values = c.w / len(labels), [v for s in series for v in s["values"]]
    bars = 1 if stacked else len(series)
    wide = min(step * (0.62 if bars == 1 else 0.78), 74 * bars) / bars
    size, room = 15 * c.k if bars == 1 else 10 * c.k, step - 4 if bars == 1 else wide
    widest = max(_width(c, one, 1, True) for one in sum(told, []))
    crowded, size, start = widest * 7 > room, max(7, min(size, room / widest)), 0.0
    totals = [sum(s["values"][i] for s in series) for i in range(len(labels))]
    below = size * 1.6 if min(values) < 0 else 0
    floor = h - _foot(c, labels, step)
    at = _scale(totals if stacked else values, floor - below, top + size * 1.5)
    tones, ink = colors(c, len(series)), c.ink()
    if crowded:  # no room for a number at each column: they stand at an axis
        marks = [min(0, *values) + (max(0, *(totals if stacked else values)) - min(0, *values)) * share / 4 for share in range(5)]
        names = [written(v, c.language, p.get("unit", ""), 0 if max(map(abs, marks)) >= 8 else decimals([0.1], p.get("unit", ""))) for v in marks]
        start = min(c.w * 0.4, max(_width(c, one, 8) for one in names) + 8)
        for mark, one in zip(marks, names):
            d.box(start, at(mark) - 0.2, c.w - start, 0.4, t.soft)
            d.text(one, start - 8, at(mark) + 2.8, 8, c.ink(t.faint(c.on)), anchor="end")
        wide *= (c.w - start) / c.w
        step = (c.w - start) / len(labels)
    for i in range(len(labels)):
        high = 0.0
        for j, s in enumerate(series):
            value = s["values"][i]
            x = start + i * step + (step - wide * bars) / 2 + (0 if stacked else j * wide)
            color = tones[j] if len(series) > 1 or hot in (-1, i) else t.soft
            if stacked:
                tall = at(high) - at(high + value)
                d.box(x, at(high + value), wide, max(0.1, tall - 0.8), color)
                if tall > size * 1.3 and not crowded:
                    d.text(told[j][i], x + wide / 2, at(high + value / 2) + size * 0.35, min(size, 10 * c.k),
                           t.readable(WHITE if is_dark(color) else t.dark, color), bold=True, anchor="middle")
                high += value
                continue
            d.box(x, min(at(0), at(value)), wide * (1 if bars == 1 else 0.94), max(0.5, abs(at(value) - at(0))), color)
            if crowded:
                continue
            y = at(value) - size * 0.45 if value >= 0 else at(value) + size * 1.1
            d.text(told[j][i], x + wide / 2, y, size, ink, bold=True, anchor="middle")
        if stacked and not crowded:
            whole = written(high, c.language, p.get("unit", ""), decimals(values, p.get("unit", "")))
            d.text(whole, start + i * step + step / 2, at(high) - size * 0.45, size, ink, bold=True, anchor="middle")
    d.box(start, at(0) - 0.4, c.w - start, 0.8, t.mute)
    _below(c, d, labels, step, start, floor + 2)


def _bars(c: Canvas, d: Drawing, p: dict, told: list[list[str]], hot: int, top: float, h: float, name: str) -> None:
    t, labels, series = c.theme, p["labels"], p["series"]
    values, row = [v for s in series for v in s["values"]], (h - top) / len(labels)
    thick = min(row * 0.68, 26 * len(series)) / len(series)
    size = min(_size(c, labels, c.w * 0.36, 11), max(7, row * 0.5))
    value_size = min(13 * c.k, max(7, thick * 0.85))
    start = max(_width(c, label, size) for label in labels) + 12
    room = max(_width(c, one, value_size, True) for one in sum(told, [])) + 8
    low = start + (room if min(values) < 0 else 0)
    at, tones = _scale(values, low, c.w - room), colors(c, len(series))
    for i, label in enumerate(labels):
        middle = top + (i + 0.5) * row
        d.text(label, 0, middle + size * 0.35, size, c.ink(), bold=i == hot)
        for j, s in enumerate(series):
            value, y = s["values"][i], middle + (j - len(series) / 2) * thick
            d.box(min(at(0), at(value)), y, max(0.5, abs(at(value) - at(0))), thick * 0.92,
                  tones[j] if len(series) > 1 or hot in (-1, i) else t.soft)
            d.text(told[j][i], at(value) + (6 if value >= 0 else -6), y + thick * 0.46 + value_size * 0.35, value_size,
                   c.ink(), bold=True, anchor="start" if value >= 0 else "end")
    d.box(at(0) - 0.4, top, 0.8, h - top, t.mute)


def _line(c: Canvas, d: Drawing, p: dict, told: list[list[str]], hot: int, top: float, h: float, name: str) -> None:
    t, labels, series = c.theme, p["labels"], p["series"]
    step, values, tones = c.w / len(labels), [v for s in series for v in s["values"]], colors(c, len(series))
    widest, alone = max(_width(c, one, 1, True) for one in sum(told, [])), len(series) == 1
    size = max(7, min(12 * c.k, (step - 4) / widest))
    every = math.ceil(widest * size / (step - 2))  # how many points share a number
    floor = h - _foot(c, labels, step)
    least, most = min(values), max(values)
    span = (most - least) or abs(most) or 1
    low, high = floor - size * 1.2, top + size * 1.9
    if least >= 0 and least < span * 0.6:
        least, span = 0, most or 1
    at = lambda v: low - (low - high) * (v - least) / span  # noqa: E731
    for share in () if alone else (0.25, 0.5, 0.75, 1):  # the points have their numbers, so one line needs no grid
        d.box(0, floor - (floor - high) * share, c.w, 0.4, t.soft)
    d.box(0, floor - 0.4, c.w, 0.8, t.mute)
    for j, s in enumerate(series):
        points = [((i + 0.5) * step, at(v)) for i, v in enumerate(s["values"])]
        if alone:
            area = " ".join(f"L{x:.2f} {y:.2f}" for x, y in points)
            d.path(f"M{points[0][0]:.2f} {floor:.2f}{area}L{points[-1][0]:.2f} {floor:.2f}Z", t.pale if c.on != t.pale else WHITE)
        d.line(points, tones[j], 2.4)
        for i, (x, y) in enumerate(points):
            big = 4.5 if i == hot else 3
            d.box(x - big, y - big, big * 2, big * 2, t.accent if i == hot and alone else tones[j], "circle")
            if alone and (len(points) - 1 - i) % every == 0 or i == len(points) - 1 and not alone:
                falls = i and points[i - 1][1] < y - 3
                rises = i + 1 < len(points) and points[i + 1][1] < y - 3
                aside = min(_width(c, told[j][i], size, True) * 0.4, step * 0.3) * (bool(falls) - bool(rises))  # clear of the line
                d.text(told[j][i], x + aside, y - size * 0.75, size, c.ink(), bold=True, anchor="middle")
    _below(c, d, labels, step, 0, floor + 2)


def _pie(c: Canvas, p: dict, told: list[str], y: float, h: float, alt: str) -> None:
    t, labels, values = c.theme, p["labels"], p["series"][0]["values"]
    side, whole, tones, d = min(h, c.w * 0.45), sum(values), colors(c, len(values)), Drawing(c.theme)
    r, start, hole = side / 2, 0.0, side * 0.27
    if len([v for v in values if v]) == 1:
        d.box(0, 0, side, side, tones[next(i for i, v in enumerate(values) if v)], "circle")
    else:
        for value, color in zip(values, tones):
            if not value:
                continue
            end = start + value / whole
            (ax, ay), (bx, by) = ((r + r * math.sin(2 * math.pi * a), r - r * math.cos(2 * math.pi * a)) for a in (start, end))
            d.path(f"M{r:.2f} {r:.2f}L{ax:.2f} {ay:.2f}A{r:.2f} {r:.2f} 0 {int(end - start > 0.5)} 1 {bx:.2f} {by:.2f}Z", color)
            d.line([(r, r), (ax, ay)], c.on, 1.2)
            start = end
    d.box(r - hole, r - hole, hole * 2, hole * 2, c.on, "circle")
    left, row = side + 24, min(side / len(labels), 26 * c.k)
    room = c.w - left
    size = min(11.5 * c.k, row * 0.62)
    while size > 6.5 and 18 + max(_width(c, a, size) for a in labels) + 14 + max(_width(c, b, size, True) for b in told) > room:
        size -= 0.25
    values_at = min(c.w, left + 18 + max(_width(c, a, size) for a in labels) + 22 + max(_width(c, b, size, True) for b in told))
    for i, (label, one, color) in enumerate(zip(labels, told, tones)):
        middle = r + (i - (len(labels) - 1) / 2) * row
        d.box(left, middle - 5, 10, 10, color, "round", radius=2)
        d.text(label, left + 18, middle + size * 0.35, size, c.ink(t.body(c.on)))
        d.text(one, values_at, middle + size * 0.35, size, c.ink(), bold=True, anchor="end")
    c.svg(d, 0, y + max(0, (h - side) / 2), c.w, side, alt=alt)


def falls(c: Canvas, p: dict, y: float, row: float) -> None:
    """For each row a line from the old value to the new one, with the change in a pill."""
    t, rows, unit = c.theme, p["rows"], p.get("unit", "")
    names, before, after = ([r[key] for r in rows] for key in ("label", "before", "after"))
    places = decimals([*before, *after], unit)
    changes = [round(new - old, 2) for old, new in zip(before, after)]
    hot = names.index(p["highlight"]) if "highlight" in p else max(range(len(rows)), key=lambda i: abs(changes[i]))
    # The change of a percentage is in points, not in percent.
    pills = [written(v, c.language, "" if unit == "%" else unit, places, sign=True) for v in changes]
    old, new = ([written(v, c.language, unit, places) for v in ones] for ones in (before, after))
    w, d = c.w, Drawing(t)
    size, name_size = _size(c, old + new, w * 0.17, 13, True), _size(c, names, w * 0.26, 11.5, True)
    pill_size = _size(c, pills, w * 0.16, 13, True)
    pill = max(_width(c, one, pill_size, True) for one in pills) + 18
    room = max(_width(c, one, size, True) for one in old + new) + 16
    start = max(_width(c, one, name_size, True) for one in names) + 14
    at = _scale([*before, *after], start + room, w - pill - room - 8)
    for i, name in enumerate(names):
        middle, a, b = y + (i + 0.5) * row, at(after[i]), at(before[i])
        if i:
            d.box(0, middle - row / 2, w, 0.6, t.soft)
        d.text(name, 0, middle + name_size * 0.35, name_size, c.ink(), bold=True)
        d.box(at(0) if at(0) < min(a, b) else start + room, middle - 1.5, max(0, min(a, b) - start - room), 3, c.card(t.pale))
        d.box(min(a, b), middle - 3.6, abs(a - b), 7.2, t.soft)
        d.box(b - 5, middle - 5, 10, 10, t.soft, "circle")
        d.box(a - 8, middle - 8, 16, 16, t.main, "circle")
        falling = a <= b
        told = _width(c, new[i], size, True) + 8
        d.box(a - 12 - told + 2 if falling else a + 12, middle - size * 0.7, told, size * 1.4, c.on)
        d.text(new[i], a - 13 if falling else a + 13, middle + size * 0.35, size, c.ink(t.main), bold=True,
               anchor="end" if falling else "start")
        d.text(old[i], b + 11 if falling else b - 11, middle + size * 0.32, size * 0.84, c.ink(t.body(c.on)),
               anchor="start" if falling else "end")
        on = t.accent if i == hot else c.card(t.pale)
        d.box(w - pill, middle - 12.5, pill, 25, on, "round", radius=min(5, c.radius()))
        d.text(pills[i], w - pill / 2, middle + pill_size * 0.35, pill_size, t.readable(WHITE if i == hot else t.dark, on, True),
               bold=True, anchor="middle")
    alt = ". ".join([f"{p['before_label']}, {p['after_label']}"] + [
        f"{n}: {a}, {b} ({x})" for n, a, b, x in zip(names, old, new, pills)])
    c.svg(d, 0, 0, w, y + row * len(rows), alt=alt)


def falls_legend(c: Canvas, p: dict) -> float:
    d, t, size, w = Drawing(c.theme), c.theme, 9 * c.k, c.w
    size = min(size, size * (w - 70) / sum(_width(c, p[key], size) for key in ("before_label", "after_label", "change_label")))
    second = 13 + _width(c, p["before_label"], size) + 22
    ink = c.ink(t.body(c.on))
    d.box(0, 3, 9, 9, t.soft, "circle")
    d.text(p["before_label"], 13, 11, size, ink)
    d.box(second, 1.5, 12, 12, t.main, "circle")
    d.text(p["after_label"], second + 16, 11, size, ink)
    d.text(p["change_label"], w, 11, size, c.ink(t.faint(c.on)), anchor="end")
    c.svg(d, 0, 0, w, 16)
    return 22
