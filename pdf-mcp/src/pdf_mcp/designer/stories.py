"""The parts that tell more than they count: text, pictures, facts and people. Made like those in ``parts``."""

from __future__ import annotations

import re

from pdf_mcp.designer.canvas import BODY, Canvas
from pdf_mcp.designer.fields import Choice, Fields, Flag, Items, Text
from pdf_mcp.designer.parts import FREE, every, logo, part
from pdf_mcp.designer.svg import Drawing
from pdf_mcp.designer.theme import WHITE, is_dark

MEASURE = 440  # a line of running text is not longer, so that the eye finds the next one


def _cut(units: list, fits) -> int:
    """How many of the units fit, from the first on."""
    low, high = 0, len(units)
    while low < high:
        middle = (low + high + 1) // 2
        low, high = (middle, high) if fits(units[:middle]) else (low, middle - 1)
    return low


def _split_text(p: dict, fits) -> tuple[dict, dict] | None:
    """Between two sentences."""
    units = re.findall(r"[^\n]*?(?:[.!?;·。！？…]+[»”\"')]*\s+|\n+|$)", p["text"])
    units = [unit for unit in units if unit]
    count = _cut(units, lambda some: fits({**p, "text": "".join(some).strip()}))
    first, rest = "".join(units[:count]).strip(), "".join(units[count:]).strip()
    if len(first) < 160 or len(rest) < 120:
        return None
    return {**p, "text": first}, {"kind": p["kind"], "text": rest}


@part("text", "Running text, a title and 1-5 paragraphs; a line break starts a paragraph", {"text": Text(2000)}, split=_split_text)
def text(c: Canvas, p: dict) -> float:
    return c.text(p["text"], 0, 0, min(c.w, MEASURE * max(1, c.k)), BODY, leading=1.5, name="text")


def _split_items(p: dict, fits) -> tuple[dict, dict] | None:
    count = _cut(p["items"], lambda some: fits({**p, "items": some}))
    if count < 2 or len(p["items"]) - count < 2:
        return None
    return {**p, "items": p["items"][:count]}, {"kind": p["kind"], "items": p["items"][count:]}


@part("bullets", "", {"items": Items(2, 12, Text(160))}, split=_split_items)
def bullets(c: Canvas, p: dict) -> float:
    items = p["items"]
    if c.w < 420 or len(items) < 4 or max(map(len, items)) > 75:
        return c.bullets(items, 0, 0, min(c.w, MEASURE * max(1, c.k)), BODY)
    half, w = -(-len(items) // 2), (c.w - 28) / 2
    heights = []
    for at in (0, 1):
        d, some = c.inside(w), items[at * half:(at + 1) * half]
        heights.append(d.bullets(some, 0, 0, w, BODY))
        c.put(d, at * (w + 28), 0, w, heights[-1])
    return max(heights)


@part("statement", "One strong sentence on a band. With by it is a quote", {
    "text": Text(200), "by": Text(60, optional=True)}, ground=lambda t: t.stage if t.mood != "bold" else t.main, grows=70)
def statement(c: Canvas, p: dict) -> float:
    t, side, y = c.theme, 52 if c.before and c.w > 400 else 0, 0.0
    w = c.w - (side * 2 + 10 if side else 0)
    lines = c.height(p["text"], w, 22, bold=t.heavy, title=True, leading=1.25, most=8, least=12)
    tall = lines + (34 if p.get("by") else 0) + (12 + 15 * c.k if p.get("by") else 0)
    h = max(tall, side * 2) + c.grow
    if side:
        d, on = Drawing(t), c.on
        back = t.pale if on == WHITE else t.dark if on == t.main else t.soft if not is_dark(on) else t.night
        for column, row, shape, color in ((1, 1, "leaf", t.soft if on != t.soft else t.main), (0, 1, "quarter", back),
                                          (1, 0, "circle", t.accent if on != t.accent else WHITE)):
            d.box(column * side, row * side, side, side, color, shape, radius=side / 2)
        c.svg(d, c.w + c.after - 2 * side, h - 2 * side + p.get("low", 0), 2 * side, 2 * side)
    y = (h - tall) / 2
    if p.get("by"):
        c.quote_mark(0, y, 18)
        y += 34
    y += c.text(p["text"], 0, y, w, 22, bold=t.heavy, title=True, color=t.ink(c.on), leading=1.25, name="text", most=8, least=12)
    if p.get("by"):
        c.text(p["by"], 0, y + 12, w, 11, bold=True, color=t.label(c.on), name="by", most=2)
    return h


# -- pictures -----------------------------------------------------------------------------------------------------------


@part("picture", "A PNG or JPEG file, cut to fill its place; whole for a plan or a screenshot. As first part of a page without a "
                 "title it reaches the edges", {
    "image_path": Text(), "alt": Text(150), "caption": Text(120, optional=True), "whole": Flag()}, grows=FREE)
def picture(c: Canvas, p: dict) -> float:
    under = c.height(p.get("caption"), c.w, 9) + 6 if p.get("caption") else 0
    h = (150 if c.w > 300 else 120) + max(0, c.grow)
    whole, full = p.get("whole", False), p.get("full", False)
    if whole:
        c.block(0, 0, c.w, h, c.card(c.theme.quiet) if c.theme.quiet != WHITE else WHITE)
        c.picture(p["image_path"], p["alt"], 10, 10, c.w - 20, h - 20, whole=True)
    elif full:
        c.picture(p["image_path"], p["alt"], -c.before, 0, c.w + c.before + c.after, h)
    else:
        c.picture(p["image_path"], p["alt"], 0, 0, c.w, h, radius=c.radius())
    c.text(p.get("caption"), 0, h + 6, c.w, 9, color=c.theme.faint(c.on), name="caption")
    return h + under


@part("gallery", "2-6 photos together", {"pictures": Items(2, 6, Fields({
    "image_path": Text(), "alt": Text(150), "caption": Text(40, optional=True)}))}, grows=260)
def gallery(c: Canvas, p: dict) -> float:
    shown, gap, radius = p["pictures"], 9, c.radius()
    numbered = list(enumerate(shown, 1))
    under = 17 * c.k if any(every(shown, "caption")) else 0

    def one(number: int, entry: dict, x: float, y: float, w: float, h: float) -> None:
        c.picture(entry["image_path"], entry["alt"], x, y, w, h - under, radius=radius)
        size = c.size_for([entry.get("caption")], w, 9)
        c.text(entry.get("caption"), x, y + h - under + 4, w, size, exact=True, color=c.theme.faint(c.on), leading=1.2,
               name=f"pictures {number} caption", most=1)

    if len(shown) == 3 and c.w > 300:  # a large one and two small ones
        h, large = 190 + c.grow, (c.w - gap) * 0.62
        one(*numbered[0], 0, 0, large, h)
        for at in (0, 1):
            one(*numbered[at + 1], large + gap, at * (h + gap) / 2, c.w - large - gap, (h - gap) / 2)
        return h
    rows = {2: [2], 3: [3], 4: [2, 2], 5: [2, 3], 6: [3, 3]}[len(shown)]
    tall, at = 105 + under + c.grow / len(rows), 0
    for r, count in enumerate(rows):
        w = (c.w - gap * (count - 1)) / count
        for i in range(count):
            one(*numbered[at + i], i * (w + gap), r * (tall + gap), w, tall)
        at += count
    return len(rows) * (tall + gap) - gap


# -- facts and people ---------------------------------------------------------------------------------------------------

ICONS = {
    "area": "M4 9V4h5M20 15v5h-5M4 4l16 16", "bed": "M3 18v-6h18v6M4 12V6M7 12V9h6v3M3 18v2M21 18v2",
    "bath": "M3 12h18v3a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4zM6 12V6a2 2 0 0 1 4 0M7 19v2M17 19v2",
    "floor": "M4 20h4v-4h4v-4h4V8h4", "home": "M4 11l8-7 8 7v9H4zM10 20v-6h4v6",
    "calendar": "M4 6h16v14H4zM4 10h16M8 3v5M16 3v5", "car": "M4 17v-5l2-5h12l2 5v5zM4 12h16M7 17v2M17 17v2",
    "energy": "M13 3L6 13h5l-1 8 8-11h-5z", "heating": "M12 3c1 4 5 6 5 11a5 5 0 0 1-10 0c0-2 1-3 2-4 1 1 1 2 2 2 1-3 0-6 1-9z",
    "price": "M4 4h8l8 8-8 8-8-8zM8 8h.01",
    "place": "M12 21s-7-6-7-11a7 7 0 0 1 14 0c0 5-7 11-7 11zM12 7.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z",
    "clock": "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 8v4l3 2", "person": "M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM5 20a7 7 0 0 1 14 0",
    "phone": "M6 3h4l1 5-2 1a12 12 0 0 0 6 6l1-2 5 1v4a2 2 0 0 1-2 2A16 16 0 0 1 4 5a2 2 0 0 1 2-2z",
    "mail": "M4 6h16v12H4zM4 7l8 6 8-6", "view": "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
    "tree": "M12 21v-6M12 3l6 7h-3l4 5H5l4-5H6z", "check": "M4 12l5 5L20 6",
}


@part("facts", "Labelled values: the facts of a property, or date, time and place of an event", {"facts": Items(2, 12, Fields({
    "label": Text(22), "value": Text(40), "icon": Choice(tuple(ICONS), optional=True, note="below")}))}, grows=40)
def facts(c: Canvas, p: dict) -> float:
    t, entries = c.theme, p["facts"]
    per = 1 if c.w < 230 else 2 if c.w < 400 or len(entries) in (2, 4) else 3 if c.w < 650 or len(entries) in (3, 6, 9) else 4
    gap, rows = 18, -(-len(entries) // per)
    w = (c.w - gap * (per - 1)) / per
    icons = any(every(entries, "icon"))
    left = 38 if icons else 0
    size = c.size_for(every(entries, "value"), w - left, 13, 10, bold=True, most=2)
    made = []
    for i, entry in enumerate(entries, 1):
        d = c.inside(w - left)
        y = d.text(entry["label"], 0, 0, d.w, 8.5, color=t.faint(c.on), leading=1.3, name=f"facts {i} label", most=2)
        y += 1 + d.text(entry["value"], 0, y + 1, d.w, size, exact=True, bold=True, color=t.ink(c.on), leading=1.2,
                        name=f"facts {i} value", most=3)
        made.append((d, y))
    y = 0.0
    for r in range(rows):
        row = made[r * per:(r + 1) * per]
        tall = max([28 if icons else 0, *(high for _, high in row)]) + c.grow / rows
        if r:
            c.rule(0, y - 8.5, c.w)
        for i, (d, high) in enumerate(row):
            x, icon = i * (w + gap), entries[r * per + i].get("icon")
            if icon:
                on = c.card(t.pale)
                c.box(x, y + (tall - 28) / 2, 28, 28, on, 28 if t.radius else 0)
                c.icon(ICONS[icon], x + 6, y + (tall - 28) / 2 + 6, 16, t.readable(t.main, on))
            c.put(d, x + left, y + (tall - high) / 2, d.w, high)
        y += tall + 17
    return y - 17


@part("team", "People with their role; initials stand in for a photo", {"people": Items(1, 6, Fields({
    "name": Text(30), "role": Text(40), "text": Text(90, optional=True), "image_path": Text(optional=True)}))}, beside=True)
def team(c: Canvas, p: dict) -> float:
    t, people = c.theme, p["people"]
    per = 1 if c.w < 340 or len(people) == 1 else 3 if c.w > 650 and len(people) != 4 else 2
    gap, side, made = 22, 58, []
    w = (c.w - gap * (per - 1)) / per
    room = w - side - 14
    size, role_size = c.size_for(every(people, "name"), room, 13, 9, bold=True, most=2), c.size_for(every(people, "role"), room, 10, 8, bold=True, most=2)
    for i, person in enumerate(people, 1):
        d = c.inside(room)
        y = d.text(person["name"], 0, 0, room, size, exact=True, bold=True, color=t.ink(c.on), leading=1.2, name=f"people {i} name", most=2)
        y += 1 + d.text(person["role"], 0, y + 1, room, role_size, exact=True, bold=True, color=t.label(c.on), leading=1.3,
                        name=f"people {i} role", most=3)
        if person.get("text"):
            y += 4 + d.text(person["text"], 0, y + 4, room, 9.5, leading=1.35, name=f"people {i} text")
        made.append((d, y))
    y = 0.0
    for at in range(0, len(people), per):
        row = made[at:at + per]
        tall = max(side, *(high for _, high in row))
        for i, (d, high) in enumerate(row):
            person, x, top = people[at + i], i * (w + gap), y + (tall - side) / 2 if high < side else y
            round_ = side / 2 if t.mood != "formal" else 0
            if person.get("image_path"):
                c.picture(person["image_path"], person["name"], x, top, side, side, radius=round_)
            else:
                on = c.card((t.main, t.dark, t.soft, t.pale)[(at + i) % 4])
                c.box(x, top, side, side, on, round_)
                initials = "".join(word[0] for word in person["name"].split()[:2]).upper()
                c.text(initials, x, top + side / 2 - 12, side, 20 / c.k, bold=True, color=t.ink(on), on=on, align="center",
                       leading=1.2, name="initials")
            c.put(d, x + side + 14, y + (tall - high) / 2 if high < side else y, room, high)
        y += tall + 18
    return y - 18


@part("contents", "The table of contents of a report, made from the page titles", {})
def contents(c: Canvas, p: dict) -> float:
    """``entries`` come from the program: title and number."""
    y, d, entries = 0.0, c.inside(c.w), p.get("entries", [])
    size, air = (11.5, 7) if len(entries) < 17 else (9.5, 2)
    for name, number in entries:
        tall = d.text(name, 0, y + air, c.w - 50, size, color=c.theme.ink(c.on), tag="li", name="title", leading=1.3)
        d.text(str(number), c.w - 40, y + air, 40, size, bold=True, color=c.theme.label(c.on), align="end", leading=1.3)
        y += tall + 2 * air
        d.rule(0, y, c.w)
    c.put(d, 0, 0, c.w, y, "ol")
    return y



@part("certificate", "A whole page: title is what it is called, name who gets it", {
    "title": Text(50), "name": Text(50), "text": Text(220), "date": Text(40, optional=True),
    "signers": Items(1, 3, Fields({"name": Text(40, optional=True), "role": Text(40)}), optional=True)},
      whole=True, grows=FREE, beside=False)
def certificate(c: Canvas, p: dict) -> float:
    t, w = c.theme, c.w - 2 * 64 - 40
    d = c.inside(w)
    y = d.text(p["title"], 0, 0, w, 38, tag="h1", bold=t.heavy, title=True, color=t.main, leading=1.1, align="center", name="title", most=3,
               least=20, role="title")
    y += 26 + d.text(p["name"], 0, y + 26, w, 30, bold=True, color=t.ink(WHITE), leading=1.15, align="center", name="name", most=2, least=16)
    d.rule(w * 0.3, y + 10, w * 0.4, t.accent, 1.5)
    inner = min(w, 400)
    y += 26 + d.text(p["text"], (w - inner) / 2, y + 26, inner, 13, align="center", leading=1.5, name="text")
    e, signers = c.inside(w), p.get("signers", [])
    low, each = 0.0, w / max(1, len(signers))
    for i, signer in enumerate(signers):
        room = min(each - 24, 180)
        x = i * each + (each - room) / 2
        e.rule(x, 0, room, t.mute)
        high = e.text(signer.get("name"), x, 7, room, 10.5, bold=True, align="center", leading=1.3, name=f"signers {i + 1} name", most=2)
        low = max(low, 7 + high + e.text(signer["role"], x, 7 + high, room, 9.5, align="center", color=t.faint(WHITE), leading=1.3,
                                         name=f"signers {i + 1} role", most=2))
    date = c.height(p.get("date"), w, 11)
    top = 44 + (44 + 20 if t.image_path or t.logo_text else 0)
    need = 2 * 36 + top + y + date + 60 + low + 40
    h = need + c.grow
    c.box(0, 0, c.w, h, t.strong if t.mood == "bold" else t.main if t.mood == "formal" else t.pale)
    c.box(22, 22, c.w - 44, h - 44, WHITE, c.radius())
    c.box(30, 30, c.w - 60, h - 60, WHITE, c.radius() * 0.7, t.soft)
    shapes, side = Drawing(t), 46
    for i, (shape, color) in enumerate((("quarter", t.pale), ("leaf", t.soft))):
        shapes.box(i * side, side, side, side, color, shape, radius=side / 2)
    shapes.box(side, 0, side, side, t.accent, "circle")
    c.svg(shapes, c.w - 22 - 2 * side - 8, h - 22 - 2 * side - 8, 2 * side, 2 * side)
    logo(c, (c.w - 150) / 2, 36 + 34, WHITE)
    space = h - 72 - top - 40 - y - date - low
    start = 36 + top + space * 0.36
    c.put(d, (c.w - w) / 2, start, w, y)
    c.text(p.get("date"), (c.w - w) / 2, start + y + 18, w, 11, color=t.faint(WHITE), align="center", name="date", most=1)
    c.put(e, (c.w - w) / 2, h - 36 - 40 - low, w, low)
    return h


