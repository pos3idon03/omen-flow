"""The slides that tell more than they count: chapters, statements, pictures and people. Made like those in ``elements``."""

from __future__ import annotations

from powerpoint_mcp.designer.canvas import HEIGHT, LEFT, ROOM, WIDTH, Canvas
from powerpoint_mcp.designer.elements import BOTTOM, ILLUSTRATION, RIGHT, TOP, caption, element, every
from powerpoint_mcp.designer.fields import Fields, Flag, Items, Report, Text
from powerpoint_mcp.designer.illustrations import illustrate, tones


@element("agenda", "What the deck covers.", {"items": Items(3, 6, Text(50))}, layout="Side", source=False)
def agenda(c: Canvas, p: dict) -> None:
    t, items, side, x, top = c.theme, p["items"], 4.6, 5.4, 0.9
    k = tones(t, t.strong)
    c.box(0, 0, side, HEIGHT, t.strong)
    for i, (shape, color) in enumerate((("quarter", k.back), ("circle", k.soft), ("leaf", k.back))):
        c.box(i * side / 3, HEIGHT - side / 3, side / 3, side / 3, color, shape, radius=side / 6)
    c.behind_title()
    tall = min(1.4, (BOTTOM - top) / len(items))
    size = c.size_for(items, RIGHT - x - 1.1, tall - 0.2, 24, 16)
    for i, words in enumerate(items, 1):
        y = top + (i - 1) * tall
        if i > 1:
            c.box(x, y, RIGHT - x, 0.015, t.soft)
        c.text(str(i), x, y + 0.1, 0.9, tall - 0.2, 32, bold=True, color=t.main, valign="middle", name=f"number {i}")
        c.text(words, x + 1.1, y + 0.1, RIGHT - x - 1.1, tall - 0.2, size, least=16, color=t.dark, valign="middle",
               name=f"items {i}")


@element("section", "Opens a chapter of a long deck.", {
    "number": Text(3, optional=True), "text": Text(110, optional=True), "illustration": ILLUSTRATION},
         layout="Section", source=False)
def section(c: Canvas, p: dict) -> None:
    t, on = c.theme, c.theme.divider
    illustrate(c, p.get("illustration"), 7.1, 5.2, on=on)
    c.text(p.get("number"), LEFT, 0.6, 3, 1.5, 96, least=40, bold=True, color=t.soft, on=on, valign="middle", name="number")
    c.text(p.get("text"), LEFT, 5.1, 5.6, 1.4, 20, least=15, color=t.faint(on), on=on, name="text")


@element("statement", "One strong sentence as the title. With by it is a quote.", {
    "title": Text(110), "text": Text(140, optional=True), "by": Text(60, optional=True)}, layout="Statement", source=False)
def statement(c: Canvas, p: dict) -> None:
    t, on = c.theme, c.theme.stage
    k, side = tones(t, on), 1.55
    for column, row, shape, color in ((0, 0, "leaf", k.main), (1, 0, "quarter", k.back), (0, 1, "circle", k.accent),
                                      (0, 2, "quarter", k.back)):
        c.box(WIDTH - (column + 1) * side, HEIGHT - (row + 1) * side, side, side, color, shape, radius=side / 2)
    if p.get("by"):
        c.quote_mark(LEFT, 0.75, 0.42, on)
    c.text(p.get("text"), LEFT, 5, 8.6, 0.95, 20, least=15, on=on, color=t.faint(on), name="text")
    c.text(p.get("by"), LEFT, 6.1, 8.6, 0.45, 17, least=13, bold=True, on=on, color=t.label(on), valign="middle", name="by")


def _some_words(p: dict, name: str, report: Report) -> None:
    if not p.get("text") and not p.get("items"):
        report('"text" or "items" is missing.')


@element("image_text", "A picture beside text or a list.", {
    "image_path": Text(), "alt": Text(150), "whole": Flag(), "text": Text(200, optional=True),
    "items": Items(2, 4, Text(50), optional=True)}, layout="Half", check=_some_words)
def image_text(c: Canvas, p: dict) -> None:
    t, whole = c.theme, p.get("whole", False)
    place = (6.75, 0, WIDTH - 6.75, HEIGHT) if t.mood == "bold" else (6.75, 0.75, RIGHT - 6.75, HEIGHT - 1.65)
    if whole:
        x, y, w, h = place
        c.block(*place, t.quiet, "round" if t.mood != "bold" else "rect")
        place = (x + 0.4, y + 0.4, w - 0.8, h - 0.8)
    c.picture(p["image_path"], p["alt"], *place, whole=whole, middle=True,
              shape="round" if t.mood == "light" and not whole else None)
    y, w, words, items = 2.95, 5.25, p.get("text"), p.get("items")
    size = c.size_for([words], w, 3.5 if not items else 1.6, 20, 14)
    tall = c.height([words], w, 3.5 if not items else 1.6, size)
    c.text(words, LEFT, y, w, tall or 1, size, name="text")
    if items:
        top = y + tall + (0.3 if words else 0)
        c.bullets(items, LEFT, top, w, BOTTOM - top, 20, least=14, gap=0.5)
    c.source(p.get("source"), 5.5)


@element("image_full", "A photo over the whole slide; the title stands on a panel.", {
    "image_path": Text(), "alt": Text(150), "text": Text(120, optional=True)}, layout="Photo", source=False)
def image_full(c: Canvas, p: dict) -> None:
    c.picture(p["image_path"], p["alt"], 0, 0, WIDTH, HEIGHT)
    caption(c, [(p.get("text"), 0.95, 19, "text")])


@element("team", "People with their role; initials stand in for a photo.", {"people": Items(2, 6, Fields({
    "name": Text(26), "role": Text(32), "text": Text(60, optional=True), "image_path": Text(optional=True)}))})
def team(c: Canvas, p: dict) -> None:
    t, people = c.theme, p["people"]
    beside = len(people) > 4  # two rows, with the words beside the portrait
    each, gap = 3 if beside else len(people), 0.4
    w = (ROOM - gap * (each - 1)) / each
    side = 1.25 if beside else 2.4 if each < 4 else 2
    room = w - side - 0.25 if beside else w
    size = c.size_for(every(people, "name"), room, 0.65, 22 if not beside else 18, 13, bold=True)
    role_size = c.size_for(every(people, "role"), room, 0.7, 18 if not beside else 15, 11)
    text_size = c.size_for(every(people, "text"), room, 1.25 if not beside else 0.75, 16, 11)
    name, role, text = (c.height(every(people, key), room, most, s, key == "name")
                        for key, most, s in (("name", 0.65, size), ("role", 0.7, role_size), ("text", 0.75 if beside else 1.25, text_size)))
    words = name + role + (text + 0.12 if text else 0)
    tall = max(side, words) if beside else side + 0.3 + words
    rows = 2 if beside else 1
    space = (BOTTOM - TOP - rows * tall) / (rows + 1)
    for i, person in enumerate(people, 1):
        x, top = LEFT + (i - 1) % each * (w + gap), TOP + space + (i - 1) // each * (tall + space)
        _portrait(c, person, x, top, side, i)
        left, y = (x + side + 0.25, top + (tall - words) / 2) if beside else (x, top + side + 0.3)
        c.text(person["name"], left, y, room, name, size, least=13, bold=True, color=t.dark, name=f"people {i} name")
        c.text(person["role"], left, y + name, room, role, role_size, least=11, bold=role_size >= 14, color=t.main,
               name=f"people {i} role")
        c.text(person.get("text"), left, y + name + role + 0.12, room, text, text_size, least=11, name=f"people {i} text")
    c.source(p.get("source"))


def _portrait(c: Canvas, person: dict, x: float, y: float, side: float, number: int) -> None:
    t = c.theme
    shape = "rect" if t.mood == "formal" else "circle"
    if person.get("image_path"):
        return c.picture(person["image_path"], person["name"], x, y, side, side, shape=shape)
    on = (t.main, t.dark, t.soft, t.pale)[(number - 1) % 4]
    initials = "".join(word[0] for word in person["name"].split()[:2]).upper()
    c.box(x, y, side, side, on, shape)
    c.text(initials, x + side * 0.15, y + side * 0.25, side * 0.7, side * 0.5, int(side * 24), least=12, bold=True,
           color=t.ink(on), on=on, align="center", valign="middle", name=f"people {number} initials")
