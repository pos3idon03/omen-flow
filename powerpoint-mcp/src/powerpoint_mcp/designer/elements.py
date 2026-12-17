"""The slides a plan can ask for: the frame of a deck, and all that shows figures. ``pages`` and ``diagrams`` add more.

To add one, write a function that draws it and put it here with ``@element``: its name, what it is for (one line
for the model), its fields and its layout. The check of a plan and the description of the tool come from that.
Grounds, corners and the colours of words come from the theme, so that they follow the mood.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from powerpoint_mcp.designer.canvas import HEIGHT, LEFT, ROOM, WIDTH, Canvas
from powerpoint_mcp.designer.fields import Cell, Choice, Fields, Items, LabelOf, Number, Report, Text
from powerpoint_mcp.designer.figures import decimals, written
from powerpoint_mcp.designer.illustrations import ILLUSTRATIONS, house, house_colors, illustrate
from powerpoint_mcp.designer.theme import WHITE, Theme, is_dark

TOP, BOTTOM = 1.85, 6.6  # where the content of a slide with a title begins and ends
RIGHT = LEFT + ROOM
EVERY = {"title": Text(55), "notes": Text()}  # the fields that all slides have
SOURCE = {"source": Text(150, optional=True)}
Layout = str | Callable[[Theme, dict[str, Any]], str]


@dataclass(frozen=True)
class Element:
    draw: Callable[[Canvas, dict[str, Any]], None]
    line: str
    fields: Fields
    layout: Layout


ELEMENTS: dict[str, Element] = {}


def element(name: str, line: str, fields: dict[str, Any], *, layout: Layout = "Light", source: bool = True,
            check: Callable[[dict, str, Report], None] | None = None):
    def register(draw):
        ELEMENTS[name] = Element(draw, line, Fields({**EVERY, **fields, **(SOURCE if source else {})}, check=check), layout)
        return draw
    return register


ILLUSTRATION = Choice(tuple(ILLUSTRATIONS), optional=True, note="illustration")
UNIT = Text(8, optional=True)
TAKEAWAY = Fields({"number": Text(8), "label": Text(35), "text": Text(130)})


def every(entries: list[dict], key: str) -> list[str | None]:
    return [entry.get(key) for entry in entries]


def strips(c: Canvas, count: int, pad: float = 0.4) -> list[tuple[float, float, float, float]]:
    """Places side by side: left, width, and those of the text inside. Bold ones fill the slide from edge to edge."""
    if c.theme.mood != "bold":
        gap = 0.3
        w = (ROOM - gap * (count - 1)) / count
        return [(LEFT + i * (w + gap), w, LEFT + i * (w + gap) + pad, w - 2 * pad) for i in range(count)]
    inner = (ROOM - 2 * pad * (count - 1)) / count
    found, x = [], 0.0
    for i in range(count):
        before, after = LEFT if i == 0 else pad, WIDTH - RIGHT if i == count - 1 else pad
        found.append((x, before + inner + after, x + before, inner))
        x += before + inner + after
    return found


def strip(c: Canvas, x: float, w: float, color: str, y: float = TOP, h: float = BOTTOM - TOP) -> None:
    c.block(x, y, w, h, color, "rect" if c.theme.mood == "bold" else "round")


# -- the frame of a deck ------------------------------------------------------------------------------------------------


def _logo(c: Canvas, x: float, y: float, on: str = WHITE) -> None:
    t, w, h = c.theme, 2.5, 0.85
    if t.image_path:
        if on != WHITE:
            c.box(x, y, w, h, WHITE, "round", radius=0.08)
            x, y, w, h = x + 0.15, y + 0.12, w - 0.3, h - 0.24
        c.picture(t.image_path, "Logo", x, y, w, h, whole=True, middle=on != WHITE)
    elif t.logo_text:
        c.box(x, y, w, h, t.panel, frame=t.soft)
        c.text(t.logo_text, x + 0.1, y + 0.1, w - 0.2, h - 0.2, 12, least=9, color=t.mute, on=t.panel, align="center",
               valign="middle", name="theme logo_text")


def _cover(t: Theme, p: dict) -> str:
    if p.get("image_path"):
        return "Photo"
    usual = "panorama" if t.mood == "light" else "split" if t.mood == "bold" or p.get("illustration") else "plain"
    return f"Cover {p.get('style') or usual}"


@element("cover", "First slide. style follows the mood when left out; plain has no illustration. image_path makes a photo cover.", {
    "subtitle": Text(90, optional=True), "illustration": ILLUSTRATION,
    "style": Choice(("split", "panorama", "plain"), optional=True), "image_path": Text(optional=True)},
         layout=_cover, source=False)
def cover(c: Canvas, p: dict) -> None:
    t, kind, subtitle = c.theme, _cover(c.theme, p), p.get("subtitle")
    if kind == "Photo":
        c.picture(p["image_path"], p["title"], 0, 0, WIDTH, HEIGHT)
        caption(c, [(subtitle, 0.8, 19, "subtitle"), (t.contact, 0.35, 14, "theme contact")])
        _logo(c, LEFT, 0.6, t.strong)
    elif kind == "Cover split":
        c.box(6.6, 0, WIDTH - 6.6, HEIGHT, t.scene)
        illustrate(c, p.get("illustration"), 6.6, on=t.scene)
        _logo(c, LEFT, 0.65)
        c.text(subtitle, LEFT, 4.7, 5.2, 1.25, 20, color=t.mute, name="subtitle")
        c.text(t.contact, LEFT, 6.55, 5.3, 0.5, 14, least=11, bold=True, color=t.dark, name="theme contact", valign="middle")
    elif kind == "Cover panorama":
        illustrate(c, p.get("illustration"), 0, 3.15, on=t.stage)
        _logo(c, LEFT, 0.5, t.stage)
        c.text(t.contact, 6.6, 0.5, RIGHT - 6.6, 0.5, 14, least=11, bold=True, on=t.stage, name="theme contact",
               align="right", valign="middle")
        c.text(subtitle, LEFT, 3.5, 11, 0.7, 20, color=t.faint(t.stage), on=t.stage, name="subtitle")
    else:
        top, side = 5.2, 0.85
        c.box(0, top, WIDTH, HEIGHT - top, t.strong)
        for i, color in enumerate((t.main if t.strong != t.main else t.dark, t.soft, t.accent)):
            c.box(WIDTH - (3 - i) * side, top - side, side, side, color, ("leaf", "rect", "quarter")[i], radius=side / 2)
        _logo(c, LEFT, 0.65)
        c.text(subtitle, LEFT, top + 0.5, 6.6, 1.3, 20, color=t.faint(t.strong), on=t.strong, name="subtitle")
        c.text(t.contact, 7.8, top + 0.5, RIGHT - 7.8, 0.34, 14, least=11, bold=True, on=t.strong, name="theme contact",
               align="right", valign="middle")


def caption(c: Canvas, below: list[tuple[str | None, float, int, str]]) -> None:
    """The panel under a title on a photo, as high as its words need."""
    t = c.theme
    x, w, y = LEFT + 0.45, 6.3, 5.4
    below = [entry for entry in below if entry[0]]
    tall = [c.height([words], w, h, size) + 0.15 for words, h, size, _ in below]
    drop = 6.5 - y - sum(tall)  # the words end at the same height on every slide
    c.move_title(drop)
    c.box(LEFT, y - c.title_height - 0.4 + drop, w + 0.9, c.title_height + 0.4 + sum(tall) + 0.4, t.strong, "round")
    c.behind_title()
    y += drop + 0.15
    for (words, h, size, name), room in zip(below, tall):
        c.text(words, x, y, w, h, size, least=12, on=t.strong, color=t.faint(t.strong), name=name)
        y += room


def _beside(c: Canvas, name: str | None, x: float, top: float, h: float) -> None:
    """An illustration at the right. On the white ground of a formal deck it gets a panel."""
    t = c.theme
    if t.stage == WHITE:
        c.box(x, top, WIDTH - x, HEIGHT - top, t.scene)
    illustrate(c, name, x, h, on=t.scene)


@element("closing", "Last slide. Its title asks for the next step; the program adds the contact of the theme.",
         {"text": Text(130), "illustration": ILLUSTRATION}, layout="Closing", source=False)
def closing(c: Canvas, p: dict) -> None:
    t = c.theme
    _beside(c, p.get("illustration"), 6.95, 0, 6)
    c.text(p["text"], LEFT, 4, 5.5, 1.4, 19, color=t.faint(t.stage), on=t.stage, name="text")
    if t.contact:
        c.box(LEFT, 5.65, 5.2, 0.75, t.accent, "round")
        size = c.size_for([t.contact], 4.9, 0.3, 17, 11, bold=True)  # on one line when that can be read
        c.text(t.contact, 0.9, 5.65, 4.9, 0.75, size, least=11, bold=True, color=WHITE, on=t.accent, align="center",
               valign="middle", name="theme contact")


# -- figures --------------------------------------------------------------------------------------------------------


@element("big_number", "The one figure that matters most.",
         {"number": Text(10), "label": Text(60), "text": Text(170), "illustration": ILLUSTRATION}, layout="Dark")
def big_number(c: Canvas, p: dict) -> None:
    t, on = c.theme, c.theme.stage
    _beside(c, p.get("illustration"), 7.35, TOP, 4.6)
    c.text(p["number"], 0.7, 1.95, 6.2, 1.75, 115, least=54, bold=True, color=t.main if on == WHITE else t.ink(on), on=on,
           valign="middle", name="number")
    label = c.height([p["label"]], 6, 0.75, 20, bold=True)
    c.text(p["label"], LEFT, 3.85, 6, label, 20, bold=True, color=t.label(on), on=on, name="label")
    y = 4.05 + label
    c.text(p["text"], LEFT, y, 5.9, 6.55 - y, 18, on=on, name="text")
    c.source(p.get("source"), 6.2, on)


@element("figures", "2-4 key figures side by side.", {"figures": Items(2, 4, Fields({
    "number": Text(8), "label": Text(40), "text": Text(80, optional=True)}))})
def figures(c: Canvas, p: dict) -> None:
    t, entries = c.theme, p["figures"]
    places = strips(c, len(entries))
    grounds = [t.dark, t.main, t.soft, t.pale] if t.mood == "bold" else t.shades(len(entries))
    w, names = places[0][3], every(entries, "label")
    size, label_size = c.size_for(every(entries, "number"), w, 1.1, 66, 28, bold=True), c.size_for(names, w, 0.8, 20, 14, bold=True)
    text_size = c.size_for(every(entries, "text"), w, 1.6, 17, 13)
    tall, rest = c.height(names, w, 0.8, label_size, bold=True), c.height(every(entries, "text"), w, 1.6, text_size)
    y = TOP + (BOTTOM - TOP - 1.25 - tall - (rest + 0.1 if rest else 0)) / 2
    for i, (entry, (x, wide, left, _)) in enumerate(zip(entries, places), 1):
        on = grounds[i - 1]
        strip(c, x, wide, on)
        c.text(entry["number"], left, y, w, 1.1, size, least=28, bold=True, color=t.ink(on), on=on, valign="middle",
               name=f"figures {i} number")
        c.text(entry["label"], left, y + 1.25, w, tall, label_size, least=14, bold=True, color=t.label(on), on=on,
               name=f"figures {i} label")
        c.text(entry.get("text"), left, y + 1.35 + tall, w, rest, text_size, least=13, on=on, name=f"figures {i} text")
    c.source(p.get("source"))


@element("columns", "Amounts of a few periods or groups as bars.", {
    "caption": Text(80), "unit": UNIT, "bars": Items(2, 8, Fields({"label": Text(14), "value": Number()})),
    "highlight": LabelOf("bars", "label"), "takeaway": TAKEAWAY})
def columns(c: Canvas, p: dict) -> None:
    t, bars, says, on = c.theme, p["bars"], p["takeaway"], c.theme.strong
    labels, values = every(bars, "label"), every(bars, "value")
    chosen = p.get("highlight", labels[-1])
    c.text(p["caption"], LEFT, TOP, 7.3, 0.35, 15, least=11, color=t.mute, name="caption")
    c.chart("column", labels, [(p["caption"], values)], 0.55, 2.25, 7.6, 4.35, alt=p["title"], unit=p.get("unit", ""),
            points=[t.main if label == chosen else t.soft for label in labels], name="bars")
    strip(c, 8.6, (WIDTH if t.mood == "bold" else RIGHT) - 8.6, on)
    x, w = 9, 3.3
    label = c.height([says["label"]], w, 0.75, 18, bold=True)
    size = c.size_for([says["text"]], w, 2.2, 20, 14)
    y = TOP + (BOTTOM - TOP - 1.6 - label - c.height([says["text"]], w, 2.2, size)) / 2
    c.text(says["number"], x, y, w, 1.1, 60, least=32, bold=True, color=t.ink(on), on=on, valign="middle",
           name="takeaway number")
    c.text(says["label"], x, y + 1.25, w, label, 18, bold=True, color=t.label(on), on=on, name="takeaway label")
    c.text(says["text"], x, y + 1.6 + label, w, BOTTOM - 0.2 - y - 1.6 - label, size, on=on, name="takeaway text")
    c.source(p.get("source"))


@element("trend", "One thing over time as a line, with what it means below.", {
    "caption": Text(80), "unit": UNIT, "points": Items(3, 12, Fields({"label": Text(9), "value": Number()})),
    "takeaway": TAKEAWAY})
def trend(c: Canvas, p: dict) -> None:
    t, points, says, on, y, h = c.theme, p["points"], p["takeaway"], c.theme.strong, 5.2, 1.4
    c.text(p["caption"], LEFT, TOP - 0.15, ROOM, 0.35, 15, least=11, color=t.mute, name="caption")
    c.chart("line", every(points, "label"), [(p["caption"], every(points, "value"))], 0.55, 2.1, ROOM + 0.4, 2.9,
            alt=p["title"], unit=p.get("unit", ""), name="points")
    strip(c, *((0, WIDTH) if t.mood == "bold" else (LEFT, ROOM)), on, y, h)
    x = LEFT if t.mood == "bold" else LEFT + 0.4
    c.text(says["number"], x, y + 0.2, 2.8, h - 0.4, 54, least=28, bold=True, color=t.ink(on), on=on, valign="middle",
           name="takeaway number")
    left, w = x + 3.1, RIGHT - 0.3 - x - 3.1
    c.text(says["label"], left, y + 0.2, w, 0.34, 17, bold=True, color=t.label(on), on=on, name="takeaway label")
    c.text(says["text"], left, y + 0.58, w, h - 0.75, 17, on=on, name="takeaway text")
    c.source(p.get("source"))


@element("before_after", "Two moments compared. The program works out the changes and marks the largest.", {
    "before_label": Text(25), "after_label": Text(25), "change_label": Text(12), "unit": UNIT,
    "rows": Items(2, 5, Fields({"label": Text(16), "before": Number(), "after": Number()})),
    "highlight": LabelOf("rows", "label")})
def before_after(c: Canvas, p: dict) -> None:
    t, rows, unit = c.theme, p["rows"], p.get("unit", "")
    labels, before, after = every(rows, "label"), every(rows, "before"), every(rows, "after")
    changes = [round(new - old, 2) for old, new in zip(before, after)]
    chosen = labels.index(p["highlight"]) if "highlight" in p else max(range(len(rows)), key=lambda i: abs(changes[i]))
    top, tall, start = 2.4, 4.2, 3.65
    for x, color, key in ((start, t.soft, "before_label"), (start + 3.3, t.main, "after_label")):
        c.box(x, 1.95, 0.2, 0.2, color)
        c.text(p[key], x + 0.3, 1.9, 2.9, 0.32, 15, least=11, name=key)
    c.text(p["change_label"], 10.75, 1.9, 1.85, 0.32, 15, least=10, align="right", color=t.mute, name="change_label")
    c.chart("bar", labels, [(p["before_label"], before), (p["after_label"], after)], 0.65, top, 10.1, tall,
            alt=p["title"], unit=unit, colors=[t.soft, t.main], legend=False, label_size=18, label_room=start - 0.65,
            name="rows")
    # The change of a percentage is in points, not in percent.
    told = [written(change, c.language, "" if unit == "%" else unit, decimals([*before, *after], unit), sign=True)
            for change in changes]
    size, row = c.size_for(told, 1.5, 0.5, 22, 11, bold=True), tall / len(rows)
    for i, change in enumerate(told):
        hot = i == chosen
        y, color = top + (i + 0.5) * row - 0.31, t.accent if hot else t.panel
        c.box(10.95, y, 1.65, 0.62, color, "round", radius=min(0.1, t.radius))
        c.text(change, 11.02, y, 1.51, 0.62, size, least=11, bold=True, align="center", valign="middle",
               color=WHITE if hot else t.dark, on=color, name=f"rows {i + 1} change")
    c.source(p.get("source"))


@element("two_sides", "A contrast of two things. change only when it says more than number.", {
    "unit": UNIT, "sides": Items(2, 2, Fields({
        "label": Text(38), "number": Text(12), "change": Number(optional=True), "text": Text(100)}))})
def two_sides(c: Canvas, p: dict) -> None:
    t, sides, places = c.theme, p["sides"], strips(c, 2, LEFT if c.theme.mood == "bold" else 0.5)
    changes, unit = [], p.get("unit", "")
    digits = decimals([side["change"] for side in sides if "change" in side], unit)
    for side in sides:
        told = written(side["change"], c.language, unit, digits, sign=True) if "change" in side else ""
        repeated = re.sub(r"\D", "", told) == re.sub(r"\D", "", side["number"])
        changes.append("" if repeated else told)
    w, chip = places[0][3], 0.85 if any(changes) else 0
    size = c.size_for(every(sides, "number"), w, 1.5, 88, 36, bold=True)
    text_size = c.size_for(every(sides, "text"), w, 1.3, 22, 15)
    tall = c.height(every(sides, "text"), w, 1.3, text_size)
    y = TOP + (BOTTOM - TOP - 2.25 - chip - tall) / 2
    for i, (side, (x, wide, left, _), on) in enumerate(zip(sides, places, t.shades(3)[::2]), 1):
        strip(c, x, wide, on)
        c.text(side["label"], left, y, w, 0.4, 20, least=15, bold=True, color=t.label(on), on=on, name=f"sides {i} label")
        c.text(side["number"], left, y + 0.5, w, 1.5, size, least=36, bold=True, color=t.ink(on), on=on, valign="middle",
               name=f"sides {i} number")
        if changes[i - 1]:
            color = t.accent if side["change"] < 0 else t.main if on != t.main else t.dark
            c.box(left, y + 2.15, 1.9, 0.55, color, "round", radius=min(0.1, t.radius))
            c.text(changes[i - 1], left + 0.1, y + 2.15, 1.7, 0.55, 20, least=11, bold=True, color=WHITE, on=color,
                   align="center", valign="middle", name=f"sides {i} change")
        c.text(side["text"], left, y + 2.2 + chip, w, max(tall, 1), text_size, least=15, on=on, name=f"sides {i} text")
    c.source(p.get("source"))


@element("towers", "Sizes or thresholds, the largest first. value sets the height; display replaces how it is written.", {
    "unit": UNIT, "tiers": Items(2, 3, Fields({
        "value": Number(lowest=0), "display": Text(10, optional=True), "text": Text(100)})),
    "illustration": ILLUSTRATION})
def towers(c: Canvas, p: dict) -> None:
    t, tiers, count = c.theme, p["tiers"], len(p["tiers"])
    places = decimals(every(tiers, "value"), p.get("unit", ""))
    shown = [tier.get("display") or written(tier["value"], c.language, p.get("unit", ""), places) for tier in tiers]
    (_street if p.get("illustration") == "city" else _blocks)(c, tiers, shown, [t.main, t.soft, t.pale] if count > 2 else [t.main, t.soft])
    c.box(0, BOTTOM, WIDTH, 0.04, t.soft)
    c.source(p.get("source"))


def _blocks(c: Canvas, tiers: list[dict], shown: list[str], colors: list[str]) -> None:
    """Wide blocks. Their words stand inside, or on top of one that is too low."""
    t, count, full = c.theme, len(tiers), BOTTOM - TOP
    w, pad = (ROOM - 0.3 * (count - 1)) / count, 0.35
    room, largest = w - 2 * pad, max(every(tiers, "value")) or 1
    size = c.size_for(shown, room, 0.85, 54, 20, bold=True)
    heights = [max(0.12, full * tier["value"] / largest) for tier in tiers]
    inside = [h - 2 * pad > full - h - 0.2 for h in heights]
    rooms = [(h - 2 * pad if within else full - h - 0.2) - 0.95 for h, within in zip(heights, inside)]
    text_size = min(c.size_for([tier["text"]], room, tall, 20, 13) for tier, tall in zip(tiers, rooms))
    for i, (tier, h, within, tall) in enumerate(zip(tiers, heights, inside, rooms)):
        x, y = LEFT + i * (w + 0.3), BOTTOM - h
        c.box(x, y, w, h, colors[i], "arch" if t.radius else "rect", radius=t.radius)
        on = colors[i] if within else WHITE
        left = x + pad if within else x
        words = c.height([tier["text"]], room, tall, text_size)
        top = y + pad if within else y - 0.2 - 0.95 - words
        c.text(shown[i], left, top, room, 0.85, size, least=20, bold=True, color=t.ink(on), on=on, valign="middle",
               name=f"tiers {i + 1} display")
        c.text(tier["text"], left, top + 0.95, room, words, text_size, least=13, on=on, name=f"tiers {i + 1} text")


def _street(c: Canvas, tiers: list[dict], shown: list[str], colors: list[str]) -> None:
    t, count, looks = c.theme, len(tiers), house_colors(c.theme)
    column, w = ROOM / count, 1.1 if count > 2 else 2.5
    room, largest = column - w - 0.5, max(every(tiers, "value")) or 1
    size, text_size = c.size_for(shown, room, 0.8, 48, 18, bold=True), c.size_for(every(tiers, "text"), room, 3.2, 20, 13)
    with c.group("Towers"):
        for i, tier in enumerate(tiers):
            house(c, LEFT + i * column + 0.08, BOTTOM, w, max(1, round(6 * tier["value"] / largest)),
                  looks[("main", "soft", "pale")[i]], seed=i, door=1, door_color=None if i else WHITE)
    for i, tier in enumerate(tiers, 1):
        x = LEFT + (i - 1) * column + w + 0.35
        c.text(shown[i - 1], x, 2.2, room, 0.8, size, least=18, bold=True, color=t.dark, valign="middle",
               name=f"tiers {i} display")
        c.text(tier["text"], x, 3.1, room, 3.2, text_size, least=13, name=f"tiers {i} text")


def _as_many_values(p: dict, name: str, report: Report) -> None:
    for at, row in enumerate(p["rows"], 1):
        if len(row["values"]) != len(p["columns"]):
            report(f'"rows {at} values" needs one value for each column: {len(p["columns"])}, not {len(row["values"])}.')


def board(c: Canvas, heads: list[str], labels: list[str], told: list[list[str]], chosen: int, bottom: float,
          sizes: tuple[int, int, int]) -> None:
    """Rows of values under a few heads, with one column in front. ``sizes``: of a value, of a chosen one, the smallest."""
    t, start, head, count = c.theme, 4.3, 0.8, len(told)
    w, tall = (RIGHT - start) / len(heads), (bottom - TOP - head - 0.1) / count
    for j in range(1, count):
        c.box(LEFT, TOP + head + j * tall, ROOM, 0.015, t.soft)
    if chosen >= 0:
        c.box(start + chosen * w, TOP, w, bottom - TOP, t.main, "round")
    size, every_cell = c.size_for(heads, w - 0.2, 0.5, 20, 12, bold=True), sum(told, [])
    for i, label in enumerate(heads):
        hot = i == chosen
        c.text(label, start + i * w + 0.1, TOP + 0.15, w - 0.2, 0.5, size, least=12, bold=True, align="center",
               valign="middle", color=WHITE if hot else t.mute, on=t.main if hot else WHITE, name=f"columns {i + 1}")
    usual, large = (c.size_for(every_cell, w - 0.3, tall - 0.1, s, sizes[2], bold=b) for s, b in zip(sizes, (False, True)))
    label_size = c.size_for(labels, start - 1.1, tall - 0.1, 20, 14, bold=True)
    for j, (label, cells) in enumerate(zip(labels, told)):
        y = TOP + head + j * tall
        c.text(label, LEFT, y + 0.05, start - 1.1, tall - 0.1, label_size, least=14, bold=True, color=t.dark, valign="middle",
               name=f"rows {j + 1} label")
        for i, value in enumerate(cells):
            hot = i == chosen
            c.text(value, start + i * w + 0.15, y + 0.05, w - 0.3, tall - 0.1, large if hot else usual, least=sizes[2],
                   bold=hot, align="center", valign="middle", color=WHITE if hot else t.dark if sizes[0] > 20 else None,
                   on=t.main if hot else WHITE, name=f"rows {j + 1} values {i + 1}")


class Column(LabelOf):
    """Only marks a column, so a name that is none of them marks nothing."""

    def check(self, value: str, whole: dict, name: str, report: Report) -> None:
        if value not in whole[self.field]:
            del whole["highlight"]

    def describe(self) -> str:
        return " (one of columns, never the label of a row)"


def _told(c: Canvas, row: dict) -> list[str]:
    """The numbers of a row with the same decimals."""
    unit = row.get("unit", "")
    places = decimals([v for v in row["values"] if not isinstance(v, str)], unit or row["label"])
    return [v if isinstance(v, str) else written(v, c.language, unit, places) for v in row["values"]]


@element("outlook", "Projections, or a few measures side by side.", {
    "columns": Items(2, 4, Text(12)),
    "rows": Items(1, 3, Fields({"label": Text(18), "unit": UNIT, "values": Items(2, 4, Number())})),
    "highlight": Column("columns"), "text": Text(100)}, check=_as_many_values)
def outlook(c: Canvas, p: dict) -> None:
    heads, rows = p["columns"], p["rows"]
    told = [_told(c, row) for row in rows]
    tall = c.height([p["text"]], ROOM, 0.7, 18)
    largest = {1: (60, 80, 14), 2: (40, 54, 14)}.get(len(rows), (32, 44, 14))
    board(c, heads, every(rows, "label"), told, heads.index(p["highlight"]) if "highlight" in p else 0,
          BOTTOM - tall - 0.3, largest)
    c.text(p["text"], LEFT, BOTTOM - tall, ROOM, tall, 18, name="text")
    c.source(p.get("source"))


class Mark(Cell):
    """A short text, a number, or yes and no, which become signs."""

    def clean(self, value: Any, name: str, report: Report) -> Any:
        return ("✓" if value else "–") if isinstance(value, bool) else super().clean(value, name, report)


def _rows_of_options(p: dict, name: str, report: Report) -> None:
    _as_many_values(p, name, report)
    for at, row in enumerate(p["rows"], 1):
        for value in row["values"]:
            if "unit" in row and isinstance(value, str) and value[-1:].isdigit():
                report(f'"rows {at} unit" is written only after plain numbers: give 4.8, not "{value}".')


@element("comparison", "Options against criteria; highlight the one you recommend. A value is a word or two, or true/false.", {
    "columns": Items(2, 4, Text(16)),
    "rows": Items(2, 6, Fields({"label": Text(24), "unit": UNIT, "values": Items(2, 4, Mark(18))})),
    "highlight": Column("columns")}, check=_rows_of_options)
def comparison(c: Canvas, p: dict) -> None:
    heads, rows = p["columns"], p["rows"]
    told = [_told(c, row) for row in rows]
    board(c, heads, every(rows, "label"), told, heads.index(p["highlight"]) if "highlight" in p else -1, BOTTOM, (20, 22, 12))
    c.source(p.get("source"))


@element("steps", "What to do, in order.", {"steps": Items(3, 4, Fields({"title": Text(26), "text": Text(100)}))})
def steps(c: Canvas, p: dict) -> None:
    t, entries, gap = c.theme, p["steps"], 0.35
    w = (ROOM - gap * (len(entries) - 1)) / len(entries)
    room = w - 0.7
    size = c.size_for(every(entries, "title"), room, 1.05, 22, 15, bold=True)
    title = c.height(every(entries, "title"), room, 1.05, size, bold=True)
    y = 3.5 + title
    text_size = c.size_for(every(entries, "text"), room, BOTTOM - 0.2 - y, 18, 13)
    for i, (entry, on) in enumerate(zip(entries, t.shades(len(entries)))):
        x = LEFT + i * (w + gap)
        c.block(x, TOP, w, BOTTOM - TOP, on)
        c.text(str(i + 1), x + 0.35, 2.1, 1.2, 1, 56, bold=True, color=WHITE if is_dark(on) else t.main, on=on,
               valign="middle", name=f"steps {i + 1}")
        c.text(entry["title"], x + 0.35, 3.3, room, title, size, least=15, bold=True, color=t.ink(on), on=on,
               name=f"steps {i + 1} title")
        c.text(entry["text"], x + 0.35, y, room, BOTTOM - 0.2 - y, text_size, least=13, on=on, name=f"steps {i + 1} text")
    c.source(p.get("source"))
