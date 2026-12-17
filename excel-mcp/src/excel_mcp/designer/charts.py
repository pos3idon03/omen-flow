"""Native charts that read the cells of a table, without frames and with few lines."""

from __future__ import annotations

import math
from typing import Any

from excel_mcp.designer.formulas import fold
from excel_mcp.designer.numbers import DAYS, number_format, shown
from excel_mcp.designer.page import GAP, Area, width
from excel_mcp.designer.theme import WHITE, contrast
from excel_mcp.designer.words import MILLIONS, THOUSANDS, say

_KINDS = {"stacked": {"type": "column", "subtype": "stacked"}}


def draw(k: Any, b: dict, labels: list[str], series: list[tuple[Any, list]], places: list[tuple[str, str, str]], at: Area) -> None:
    t, kind, page = k.theme, b["chart"], at.page
    ink = f"#{t.readable(t.text, WHITE)}"
    size = (at.widths[0] - (GAP if at.last < page.last and at.lines else 0), sum(at.lines))
    thing, many = series[0][0], len(series)
    values = [v for _, column in series for v in column if isinstance(v, (int, float))]
    form, told = _format(k, thing, values, kind)
    slot = (size[0] - 40) / max(len(labels), 1) / (many if kind == "column" else 1)
    letters = next((size for size in (9.5, 8.5, 8) if max(width(told(v), size, t.font, True) for v in values) < slot * 0.97), 8)
    widest = max(width(told(v), letters, t.font, True) for v in values)
    written = len(labels) * many <= 8 if kind == "line" else kind == "pie" or kind == "bar" and len(labels) * many <= 30 or (
        kind == "column" and widest < slot * 0.97) or kind == "stacked" and many <= 3 and widest < slot * 0.6
    chart = k.pen.book.add_chart(_KINDS.get(kind, {"type": kind}))
    colors = _colors(k, many, kind)
    for number, ((_, column), (name, names, numbers)) in enumerate(zip(series, places)):
        color = colors[number]
        about: dict[str, Any] = {"categories": names, "values": numbers, "fill": {"color": color}, "border": {"none": True},
                                 "name_formula": name or None, "gap": 45 if many > 1 or len(labels) > 6 else 60}
        if kind in ("column", "bar") and many > 1:
            about["overlap"] = 0
        if kind == "stacked":
            about |= {"gap": 45, "border": {"color": f"#{WHITE}", "width": 0.75}}
        if kind == "line":
            about = {"categories": names, "values": numbers, "name_formula": name or None, "line": {"color": color, "width": 2.5},
                     "marker": {"type": "circle", "size": 6, "fill": {"color": color}, "border": {"color": f"#{WHITE}"}}
                     if len(labels) <= 24 else {"type": "none"}}
        if kind == "pie":
            about["points"] = [{"fill": {"color": c}, "border": {"color": f"#{WHITE}", "width": 1.5}} for c in _slices(k)[:len(labels)]]
            about.pop("gap")
        elif b.get("highlight") and many == 1 and kind != "line":
            soft = f"#{t.soft}"
            about["points"] = [{"fill": {"color": color if fold(label) == fold(b["highlight"]) else soft}, "border": {"none": True}}
                               for label in labels]
        if written:
            font = {"name": t.font, "size": letters if kind == "column" else 9.5, "bold": True, "color": ink}
            about["data_labels"] = {"value": True, "num_format": form, "font": font}
            if kind == "pie":
                about["data_labels"] = {"percentage": True, "leader_lines": False, "font": font, "position": "outside_end",
                                        "num_format": "0%"}
            elif kind == "stacked":
                about["data_labels"] |= {"position": "center", "num_format": f"{form};", "font": {**font, "color": f"#{t.readable(t.ink(color[1:]), color[1:])}"}}
            else:
                about["data_labels"]["position"] = "above" if kind == "line" else "outside_end"
        chart.add_series(about)
        if not name:  # not as an option: there "=A!B1", and even "Up!A1", would become a reference
            chart.series[-1]["name"] = b.get("title", "")
    font = {"name": t.font, "size": 9, "color": ink}
    if kind != "pie":
        if not written and thing.unit == "%" and max(values) - min(values) > 0.04:
            form = number_format("%", 0, k.language)
        _axes(k, chart, kind, font, form, written, values, labels, b, thing)
    chart.set_title({"none": True})
    chart.set_legend({"position": "right" if kind == "pie" else "top", "font": {**font, "size": 10 if kind == "pie" else 9}}
                     if many > 1 or kind == "pie" else {"none": True})
    chart.set_chartarea({"border": {"none": True}, "fill": {"color": f"#{WHITE}"}})
    chart.set_plotarea({"fill": {"none": True}, **({"layout": {"x": 0.08, "y": 0.14, "width": 0.5, "height": 0.72}} if kind == "pie" else {})})
    chart.set_size({"width": size[0], "height": size[1]})
    chart.show_na_as_empty_cell()
    page.chart(at.row, at.col, chart, {"object_position": 2, "description": _told(b, labels, series, k)})


def _axes(k: Any, chart: Any, kind: str, font: dict, form: str, written: bool, values: list, labels: list[str], b: dict, thing: Any) -> None:
    t, count = k.theme, len(labels)
    names: dict[str, Any] = {"num_font": font, "line": {"color": f"#{t.mute}", "width": 0.75}, "major_tick_mark": "none",
                             "minor_tick_mark": "none", "major_gridlines": {"visible": False}, "label_position": "low"}
    if kind == "bar":
        names["reverse"] = True
    elif count > 12:
        names |= {"interval_unit": math.ceil(count / 12), "interval_tick": math.ceil(count / 12)}
    column = k.label_column(b)
    if column and column.unit:
        names |= {"text_axis": column.unit in DAYS, "num_format": number_format(column.unit, column.places, k.language)}
    numbers: dict[str, Any] = {"visible": not written, "num_font": font, "num_format": form, "line": {"none": True},
                               "major_tick_mark": "none", "minor_tick_mark": "none",
                               "major_gridlines": {"visible": not written, "line": {"color": f"#{t.pale}", "width": 0.75}}}
    low, high = min(values), max(values)
    if low >= 0 and (kind != "line" or low < high * 0.6):
        numbers["min"] = 0
    set_names, set_numbers = (chart.set_y_axis, chart.set_x_axis) if kind == "bar" else (chart.set_x_axis, chart.set_y_axis)
    set_names(names)
    set_numbers(numbers)


def _format(k: Any, thing: Any, values: list[float], kind: str) -> tuple[str, Any]:
    """The number format of the labels, and the function that tells how wide they are. Large numbers are cut short."""
    largest = max(map(abs, values))
    if thing.unit in ("%", *DAYS) or largest < (1_000_000 if kind == "bar" else 100_000):
        places = thing.places if thing.unit == "%" or largest < 1000 else 0
        return number_format(thing.unit, places, k.language), lambda v: shown(v, thing.unit, places, k.language)
    million = largest >= 1_000_000
    word = say(k.language, MILLIONS if million else THOUSANDS)
    unit = f"{word} {thing.unit}" if thing.unit and k.language != "en" else word
    unit = unit.replace(" ", "\u00a0")  # so that a label stays on one line
    places, divisor = (1, 1e6) if million else (0, 1e3)
    plain = number_format("", places, k.language)
    front = thing.unit if k.language == "en" and thing.unit in ("$", "€", "£", "¥") else ""
    tail = f'"{"" if k.language == "en" else "\u00a0"}{unit}"'
    parts = []
    for part in plain.split(";"):
        at = part.index("#")
        parts.append(part[:at] + (f'"{front}"' if front else "") + part[at:] + (",," if million else ",") + tail)
    return ";".join(parts), lambda v: f"{front}{shown(v / divisor, None, places, k.language)} {unit}"


def _colors(k: Any, many: int, kind: str) -> list[str]:
    t = k.theme
    if many == 1:
        found = [t.main]
    elif many == 2:
        found = [t.soft, t.main]
    else:
        found = [t.main, t.soft, t.accent, t.mute, t.night, t.pale]
    if kind == "line":  # a thin line has to be seen on white
        found = [t.main, t.accent, t.mute, t.night] if many > 1 else found
        found = [c if contrast(c, WHITE) >= 3 else t.text for c in found]
    return [f"#{found[i % len(found)]}" for i in range(many)]


def _slices(k: Any) -> list[str]:
    t = k.theme
    return [f"#{c}" for c in (t.main, t.soft, t.accent, t.mute, t.night, t.pale)]


def _told(b: dict, labels: list[str], series: list[tuple[Any, list]], k: Any) -> str:
    """The chart in words, for who cannot see it."""
    first, values = series[0]
    words = ", ".join(f"{label} {k.show(value, first)}" for label, value in zip(labels[:12], values))
    return f"{b.get('title') or b['chart']}: {words}"[:500]
