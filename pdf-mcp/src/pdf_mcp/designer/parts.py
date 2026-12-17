"""What a page can hold: its frame, and all that shows figures. ``stories`` and ``diagrams`` add more.

To add a part, write a function that draws it from the top of its canvas and returns its height, and put it here with
``@part``: its name, what it is for (one line for the model) and its fields. The check of a plan and the description of
the tool come from that. A function is called several times: first to see how high the part is, at several sizes, then
with the room it gets. ``c.grow`` is what it may add to its height.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pdf_mcp.designer import charts
from pdf_mcp.designer.canvas import INCH, Canvas, count_lines
from pdf_mcp.designer.fields import Choice, Fields, Items, LabelOf, Number, Report, Text
from pdf_mcp.designer.figures import decimals, written
from pdf_mcp.designer.illustrations import ILLUSTRATIONS, house, house_colors
from pdf_mcp.designer.svg import Drawing
from pdf_mcp.designer.theme import WHITE, Theme

FREE = 10_000.0  # grows as far as there is room
EVERY = {"title": Text(60, optional=True), "text": Text(250, optional=True)}  # the fields that parts have above them
ILLUSTRATION = Choice(tuple(ILLUSTRATIONS), optional=True, note="illustration")


class Short(Text):
    """Stands in a drawing, on one line. A longer one is a problem before anything is drawn."""

    def clean(self, value: Any, name: str, report: Report) -> str | None:
        text = super().clean(value, name, report)
        if text and len(text) > self.limit:
            return report(f'"{name}" is too long ({len(text)} characters). Use at most {self.limit}.')
        return text.replace("\n", " ") if text else text


UNIT = Short(8, optional=True)


@dataclass(frozen=True)
class Part:
    draw: Callable[[Canvas, dict[str, Any]], float]
    line: str
    fields: Fields
    ground: Callable[[Theme], str] | None  # the band behind it, from edge to edge
    grows: float | Callable[[dict], float]  # by how many points at most
    edge: bool  # its blocks reach the edges of the paper, in the bold mood
    whole: bool  # draws its own ground and its own title
    beside: bool  # may stand in a row
    split: Callable[[dict, Callable[[dict], bool]], tuple[dict, dict] | None] | None  # what goes on this page, what on the next


PARTS: dict[str, Part] = {}


def part(name: str, line: str, fields: dict[str, Any], *, ground=None, grows: float | Callable[[dict], float] = 0, edge: bool = False,
         whole: bool = False, beside: bool = True, split=None, check: Callable[[dict, str, Report], None] | None = None):
    def register(draw):
        common = {} if whole else EVERY
        PARTS[name] = Part(draw, line, Fields({**common, **fields}, check=check), ground, grows, edge, whole, beside, split)
        return draw
    return register


def growth(p: dict) -> float:
    """By how many points this part may grow."""
    grows = PARTS[p["kind"]].grows
    return grows(p) if callable(grows) else grows


def every(entries: list[dict], key: str) -> list[str | None]:
    return [entry.get(key) for entry in entries]


def strips(c: Canvas, count: int, pad: float = 18) -> list[tuple[float, float, float, float]]:
    """Places side by side: left, width, and those of the text inside. Bold ones reach the edges of the paper."""
    if not c.before:
        gap = 12
        w = (c.w - gap * (count - 1)) / count
        return [(i * (w + gap), w, i * (w + gap) + pad, w - 2 * pad) for i in range(count)]
    inner = (c.w - 2 * pad * (count - 1)) / count
    found, x = [], -c.before
    for i in range(count):
        before, after = c.before if i == 0 else pad, c.after if i == count - 1 else pad
        found.append((x, before + inner + after, x + before, inner))
        x += before + inner + after
    return found


def strip(c: Canvas, x: float, y: float, w: float, h: float, color: str) -> None:
    if c.before:
        c.box(x, y, w, h, color)
    else:
        c.block(x, y, w, h, color)


def grounds(c: Canvas, count: int) -> list[str]:
    t = c.theme
    found = [t.dark, t.main, t.soft, t.pale][:count] if t.mood == "bold" else t.shades(count)
    return [c.card(one) if one != WHITE else one for one in found]


def compose(c: Canvas, p: dict, w: float, grow: float, name: str = "", *, head: dict | None = None, on: str | None = None,
            edge: float = 0, sizes: tuple[float, float] = (29, 13)) -> tuple[Canvas, float]:
    """A part with its titles above it. ``head`` has the title of the page; ``sizes`` are of that and of the part's own."""
    def report(sentence: str) -> None:
        c.report(f'"{name} {sentence[1:]}' if name and sentence.startswith('"') and not sentence.startswith('"theme ') else sentence)

    part, y = PARTS[p["kind"]], 0.0
    d = Canvas(c.theme, c.language, c.pictures, c.report, w=w, k=c.k, on=on or c.on)
    if head:
        if head.get("title"):
            y += d.text(head["title"], 0, 0, w, sizes[0], tag=head["tag"], bold=c.theme.heavy, color=c.theme.ink(d.on), leading=1.12,
                        title=True, name="title", most=4, least=18, role="title") + 8
        if head.get("text"):
            y += d.text(head["text"], 0, y + 2, min(w, 470), 11.5, name="text") + 10
        y += 10
    d.report = report
    own = part.fields.fields
    if p.get("title") and own.get("title") is EVERY["title"]:
        y += d.text(p["title"], 0, y, w, sizes[1], tag="h3", bold=c.theme.heavy or sizes[1] < 15, title=sizes[1] >= 15,
                    color=c.theme.ink(d.on), leading=1.2, name="title", most=3) + sizes[1] * 0.65
    if p.get("text") and own.get("text") is EVERY["text"]:
        y += d.text(p["text"], 0, y, min(w, 440), 10.5, name="text") + 11
    e = Canvas(c.theme, c.language, c.pictures, report, w=w, k=c.k, grow=grow, on=d.on, before=edge, after=edge)
    tall = part.draw(e, p)
    d.put(e, 0, y, w, tall, "figure" if p["kind"] in ("chart", "before_after", "picture") else "section")
    return d, y + tall


# -- the frame of a document --------------------------------------------------------------------------------------------


def logo(c: Canvas, x: float, y: float, on: str) -> float:
    t, w, h = c.theme, 150, 44
    if t.image_path:
        if on != WHITE:
            c.box(x, y, w, h, WHITE, 4)
            c.picture(t.image_path, "Logo", x + 8, y + 6, w - 16, h - 12, whole=True)
        else:
            c.picture(t.image_path, "Logo", x, y, w, h, whole=True, align="left")
    elif t.logo_text:
        c.box(x, y, w, h, on, frame=t.soft, dashed=True)
        size = c.size_for([t.logo_text], w - 12, 9, 6)
        c.text(t.logo_text, x + 6, y + (h - size * 1.45) / 2, w - 12, size, exact=True, on=on, color=t.faint(on), align="center",
               name="theme logo_text")
    else:
        return 0
    return h


def button(c: Canvas, words: str, x: float, y: float, w: float) -> float:
    """The contact on a panel as wide as its words."""
    size = c.size_for([words], w - 40, 13.5, 9, bold=True)
    wide = min(w, charts._width(c, words, size, True) / 0.95 + 40)
    tall = size * 1.4 * (1 if wide < w or charts._width(c, words, size, True) < w - 40 else 2) + 24
    c.box(x, y, wide, tall, c.theme.accent, min(8, c.radius()))
    c.text(words, x + 20, y + 12, wide - 40, size, exact=True, bold=True, color=WHITE, on=c.theme.accent, align="center",
           leading=1.4, name="theme contact", most=2)
    return tall


@part("cover", "Opens the document and fills the room that is left, so on a flyer other parts may follow. The page title is its "
               "headline. style: panorama, split or plain, by the mood when left out. image_path makes a photo cover", {
    "subtitle": Text(200, optional=True), "label": Text(40, optional=True), "illustration": ILLUSTRATION,
    "style": Choice(("panorama", "split", "plain"), optional=True, note="panorama|split|plain"),
    "image_path": Text(optional=True)}, whole=True, grows=FREE, beside=False)
def cover(c: Canvas, p: dict) -> float:
    """``c`` is as wide as the paper here, and ``p["edge"]`` is the margin."""
    t, m, wide = c.theme, p["edge"], c.w > 650
    style = "photo" if p.get("image_path") else p.get("style") or (
        ("split" if p.get("illustration") else "plain") if t.mood == "formal" else "panorama")
    size = 36 if style == "photo" else 49 if style == "panorama" or not wide else 40

    def words(d: Canvas, w: float, name: float, *, rest: bool = True) -> float:
        """The label, the title and what stands below them; returns their height."""
        y = 0.0
        if p.get("label"):
            y += d.text(p["label"], 0, 0, w, 11, bold=True, color=t.label(d.on), name="label", most=2) + 12
        real = d.size_for([p["title"]], w, name, 24, bold=t.heavy, title=True, most=4)
        rows = [count_lines(p["title"], size, w / INCH, d.font(True), t.heavy) for size in (real, real * 0.86)]
        real = real * 0.86 if rows == [3, 2] else real  # two lines look better than three
        y += d.text(p["title"], 0, y, w, real, exact=True, tag="h1", bold=t.heavy, color=t.ink(d.on), leading=1.05, title=True,
                    name="title", most=5, role="title")
        if rest and p.get("subtitle"):
            y += 18 + d.text(p["subtitle"], 0, y + 18, min(w, 400), 14, color=t.faint(d.on), name="subtitle", most=8)
        if rest and t.contact:
            y += 18 + d.text(t.contact, 0, y + 18, w, 10.5, bold=True, name="theme contact", most=2)
        return y

    def measured(on: str, w: float, **rest) -> tuple[Canvas, float]:
        d = c.inside(w, on)
        return d, words(d, w, size, **rest)

    mark = 44 + 40 if t.image_path or t.logo_text else 0
    if style == "photo":
        panel = min(c.w - 2 * m, 390)
        d, tall = measured(t.strong, panel - 48)
        need = m + mark + 60 + tall + 48 + m * 0.8
        h = need + c.grow
        c.picture(p["image_path"], p["title"], 0, 0, c.w, h)
        logo(c, m, m * 0.9, t.strong)
        c.box(m, h - m * 0.8 - tall - 48, panel, tall + 48, t.strong, c.radius())
        c.put(d, m + 24, h - m * 0.8 - tall - 24, panel - 48, tall)
        return h
    if style == "panorama":
        on = t.stage
        d, tall = measured(on, min(c.w - 2 * m, 470 if not wide else 600))
        need = m + mark + tall + 30 + (150 if not wide else 120)
        h = need + c.grow
        c.box(0, 0, c.w, h, on)
        if on == WHITE:
            c.box(0, h - 10, c.w, 10, t.main)
        logo(c, m, m, on)
        room = h - m - mark - tall
        scene = min(room - 30, c.w * (0.56 if not wide else 0.4))
        c.put(d, m, m + mark + min(max(0, room - scene - 30) * 0.45, 90), d.w, tall, "header")
        c.illustration(p.get("illustration"), 0, h - scene + 0.4, c.w, scene, 7.65 if not wide else WIDE, on)
        return h
    if style == "split":
        if wide:
            left = c.w * 0.5
            d, tall = measured(WHITE, left - m - 30)
            h = m + mark + tall + m + c.grow
            c.box(left, 0, c.w - left, h, t.scene)
            logo(c, m, m, WHITE)
            c.put(d, m, max(m + mark, (h - tall) / 2), d.w, tall, "header")
            side = c.w - left
            c.illustration(p.get("illustration"), left, h - min(h * 0.86, side * 0.95), side, min(h * 0.86, side * 0.95), 6, t.scene)
            return h
        d, tall = measured(WHITE, c.w - 2 * m)
        h = m + mark + tall + 34 + 190 + c.grow
        scene = h - m - mark - tall - 34 - min(80, max(0, c.grow * 0.25))
        logo(c, m, m, WHITE)
        c.put(d, m, m + mark + (h - scene - 34 - m - mark - tall) * 0.6, d.w, tall, "header")
        c.box(0, h - scene, c.w, scene, t.scene)
        seen = min(scene * 0.88, c.w * 0.7)
        c.illustration(p.get("illustration"), 0, h - seen + 0.4, c.w, seen, 7.65, t.scene)
        return h
    # plain: white, with a band that holds the rest and three shapes above it
    d, tall = measured(WHITE, min(c.w - 2 * m, 470 if not wide else 620), rest=False)
    e = c.inside(min(c.w - 2 * m, 400), t.strong)
    low = e.text(p.get("subtitle"), 0, 0, e.w, 14, color=t.faint(t.strong), name="subtitle", most=8)
    if t.contact:
        low += (16 if low else 0) + e.text(t.contact, 0, low + (16 if low else 0), e.w, 10.5, bold=True, name="theme contact", most=2)
    side = 62
    need = m + mark + tall + 40 + side + 36 + max(low, 20) + m * 0.8
    h = need + c.grow
    band = min(h * 0.3, need * 0.4 + c.grow * 0.22) if c.grow else 36 + max(low, 20) + m * 0.8
    band = max(band, 36 + max(low, 20) + m * 0.8)
    c.box(0, h - band, c.w, band, t.strong)
    shapes = Drawing(t)
    for i, color in enumerate((t.main if t.strong != t.main else t.dark, t.soft, t.accent)):
        shapes.box(i * side, 0, side, side, color, ("leaf", "rect", "quarter")[i], radius=side / 2)
    c.svg(shapes, c.w - 3 * side, h - band - side, 3 * side, side)
    logo(c, m, m, WHITE)
    c.put(d, m, m + mark + max(0, h - band - side - 40 - m - mark - tall) * 0.45, d.w, tall, "header")
    c.put(e, m, h - band + 36, e.w, low)
    return h


WIDE = 13.3


@part("closing", "Last part of the document: its title asks for the next step, the program adds the contact of the theme. items: "
                 "address, hours, web. It fills the rest of its page, best below one or two other parts", {
    "title": Text(60), "text": Text(150, optional=True), "items": Items(1, 4, Text(60), optional=True),
    "illustration": ILLUSTRATION}, whole=True, grows=FREE, beside=False)
def closing(c: Canvas, p: dict) -> float:
    t, m, on = c.theme, p["edge"], c.theme.stage
    side = min(230, c.w * 0.38)
    w = c.w - m - side - 20
    d = c.inside(w, on)
    y = d.text(p["title"], 0, 0, w, 27, tag="h2", bold=t.heavy, color=t.ink(on), leading=1.1, title=True, name="title", most=4,
               least=17, role="title")
    if p.get("text"):
        y += 12 + d.text(p["text"], 0, y + 12, min(w, 300), 11.5, color=t.faint(on), name="text", most=8)
    for number, item in enumerate(p.get("items", []), 1):
        y += (14 if number == 1 else 3) + d.text(item, 0, y + (14 if number == 1 else 3), w, 10.5, name=f"items {number}", most=2)
    if t.contact:
        y += 20 + button(d, t.contact, 0, y + 20, w)
    h = 38 + y + 24 + p["foot"] + c.grow
    c.box(0, 0, c.w, h, on)
    if on == WHITE:  # on the white ground of a formal document the illustration gets a panel
        c.box(0, 0, c.w, 0.75, t.soft)
        c.box(c.w - side, 0, side, h, t.scene)
    seen = min(h * 0.86, side * 1.05)
    c.illustration(p.get("illustration"), c.w - side, h - seen + 0.4, side, seen, 5.1, t.scene if on == WHITE else on)
    c.put(d, m, 38 + max(0, (c.grow - 60) * 0.35), w, y)
    return h


# -- figures ------------------------------------------------------------------------------------------------------------


@part("big_number", "The one figure that matters most, on a strong band", {
    "number": Text(10), "label": Text(60), "text": Text(250, optional=True)}, ground=lambda t: t.stage)
def big_number(c: Canvas, p: dict) -> float:
    t, beside = c.theme, c.w > 380
    w = c.w * 0.54 if beside else c.w
    size = c.size_for([p["number"]], w, 112 if beside else 64, 30, bold=True)
    d = c.inside(c.w - w - 24 if beside else c.w)
    tall = d.text(p["label"], 0, 0, d.w, 13, bold=True, color=t.label(c.on), leading=1.3, name="label", most=4)
    if p.get("text"):
        tall += 7 + d.text(p["text"], 0, tall + 7, d.w, 11, name="text")
    high = c.height(p["number"], w, size, exact=True, bold=True, leading=0.95)
    h = max(high, tall) if beside else high + 8 + tall
    c.text(p["number"], 0, h - high if beside else 0, w, size, exact=True, bold=True, leading=0.95, name="number", most=1, role="huge",
           color=t.main if c.on == WHITE else t.ink(c.on))
    c.put(d, w + 24 if beside else 0, h - tall - (high * 0.12 if beside and tall < high * 0.8 else 0), d.w, tall)
    return h


@part("figures", "2-4 key figures side by side", {"figures": Items(2, 4, Fields({
    "number": Text(10), "label": Text(40), "text": Text(90, optional=True)}))}, edge=True, grows=40)
def figures(c: Canvas, p: dict) -> float:
    entries, per = p["figures"], len(p["figures"]) if c.w / len(p["figures"]) > (118 if c.before else 130) else 2 if c.w > 200 else 1
    y, places = 0.0, strips(c, per)
    w, tones, rows = places[0][3], grounds(c, len(entries)), -(-len(entries) // per)
    size = c.size_for(every(entries, "number"), w, 44, 12, bold=True)
    for at in range(0, len(entries), per):
        row, made = entries[at:at + per], []
        for i, entry in enumerate(row, at + 1):
            d = c.inside(w, tones[i - 1])
            tall = d.text(entry["number"], 0, 0, w, size, exact=True, bold=True, leading=1.05, name=f"figures {i} number", most=1,
                          role="huge", color=c.theme.ink(d.on))
            tall += 5 + d.text(entry["label"], 0, tall + 5, w, 11.5, bold=True, color=c.theme.label(d.on), leading=1.3,
                               name=f"figures {i} label", most=4)
            if entry.get("text"):
                tall += 5 + d.text(entry["text"], 0, tall + 5, w, 10, name=f"figures {i} text")
            made.append((d, tall))
        pad = 24 if c.before else 18
        h = max(tall for _, tall in made) + 2 * pad + c.grow / rows
        for i, ((d, tall), (x, wide, left, _)) in enumerate(zip(made, places)):
            strip(c, x, y, wide, h, d.on)
            c.put(d, left, y + pad + c.grow / rows / 2, w, tall)
        y += h + (0 if c.before else 12)
    return y - (0 if c.before else 12)


@part("two_sides", "A contrast of two things", {"sides": Items(2, 2, Fields({
    "label": Text(38), "number": Text(12, optional=True), "text": Text(200, optional=True),
    "items": Items(1, 5, Text(60), optional=True)}))}, edge=True, grows=50, beside=False)
def two_sides(c: Canvas, p: dict) -> float:
    t, sides, places = c.theme, p["sides"], strips(c, 2, 24)
    w, made = places[0][3], []
    tones = [t.main, t.pale] if t.mood == "bold" else t.shades(2)
    size = c.size_for(every(sides, "number"), w, 44, 18, bold=True)
    for i, (side, on) in enumerate(zip(sides, tones), 1):
        d = c.inside(w, c.card(on) if on != WHITE else on)
        y = d.text(side["label"], 0, 0, w, 13, bold=True, color=t.ink(d.on), leading=1.25, name=f"sides {i} label", most=3)
        if side.get("number"):
            y += 8 + d.text(side["number"], 0, y + 8, w, size, exact=True, bold=True, color=t.ink(d.on), leading=1.05, role="huge",
                            name=f"sides {i} number", most=1)
        if side.get("text"):
            y += 7 + d.text(side["text"], 0, y + 7, w, 10.5, name=f"sides {i} text")
        if side.get("items"):
            y += 9 + d.bullets(side["items"], 0, y + 9, w, 10.5, name=f"sides {i} items")
        made.append((d, y))
    h = max(y for _, y in made) + 52 + c.grow
    for (d, y), (x, wide, left, _) in zip(made, places):
        strip(c, x, 0, wide, h, d.on)
        c.put(d, left, 26 + c.grow / 2, w, y)
    return h


def _full_series(p: dict, name: str, report: Report) -> None:
    for at, series in enumerate(p["series"], 1):
        if len(series["values"]) != len(p["labels"]):
            report(f'"{name} series {at} values" needs one value for each label: {len(p["labels"])}, '
                   f'not {len(series["values"])}.')
    values = [value for series in p["series"] for value in series["values"]]
    if p["chart"] in ("pie", "stacked") and (min(values) < 0 or not any(values)):
        report(f'"{name}": a {p["chart"]} chart cannot show negative values, or only zeros. Use a column chart.')
    if p["chart"] == "pie" and (len(p["series"]) > 1 or len(p["labels"]) > 6):
        report(f'"{name}": a pie chart shows one series with at most 6 labels.')


@part("chart", "pie: one series, at most 6 labels. highlight marks the one that matters", {
    "chart": Choice(charts.KINDS), "unit": UNIT, "labels": Items(2, 12, Short(16)),
    "series": Items(1, 4, Fields({"name": Short(25), "values": Items(2, 12, Number())})),
    "highlight": LabelOf("labels")}, grows=lambda p: 20 if p["chart"] == "pie" else 130, check=_full_series)
def chart(c: Canvas, p: dict) -> float:
    count = len(p["labels"]) * (len(p["series"]) if p["chart"] == "bar" else 1)
    h = {"bar": max(90, 24 * count + 20), "pie": max(120, 20 * count)}.get(p["chart"], 165) + c.grow
    charts.chart(c, p, 0, h, "chart")
    return h


@part("before_after", "Two moments compared. The program works out the changes and marks the largest", {
    "before_label": Short(25), "after_label": Short(25), "change_label": Short(20), "unit": UNIT,
    "rows": Items(2, 6, Fields({"label": Short(20), "before": Number(), "after": Number()})),
    "highlight": LabelOf("rows", "label")}, grows=60, beside=False)
def before_after(c: Canvas, p: dict) -> float:
    top = charts.falls_legend(c, p)
    row = 38 + c.grow / len(p["rows"])
    charts.falls(c, p, top, row)
    return top + row * len(p["rows"])


@part("towers", "Amounts or thresholds as heights, the largest first; illustration city draws houses. value sets the height, "
                "display replaces how it is written", {
    "unit": UNIT, "tiers": Items(2, 4, Fields({
        "value": Number(lowest=0), "display": Short(12, optional=True), "text": Text(100)})),
    "illustration": ILLUSTRATION}, grows=110, beside=False)
def towers(c: Canvas, p: dict) -> float:
    t, tiers, gap, city = c.theme, p["tiers"], 18, p.get("illustration") == "city"
    places = decimals(every(tiers, "value"), p.get("unit", ""))
    shown = [tier.get("display") or written(tier["value"], c.language, p.get("unit", ""), places) for tier in tiers]
    w = (c.w - gap * (len(tiers) - 1)) / len(tiers)
    size, largest, full = c.size_for(shown, w, 23, 11, bold=True), max(every(tiers, "value")) or 1, 120 + c.grow
    made = []
    for i, (tier, told) in enumerate(zip(tiers, shown), 1):
        d = c.inside(w)
        y = d.text(told, 0, 0, w, size, exact=True, bold=True, color=t.ink(c.on), leading=1.15, name=f"tiers {i} display", most=1)
        y += 2 + d.text(tier["text"], 0, y + 2, w, 10, leading=1.35, name=f"tiers {i} text")
        floors = max(2, round(6 * tier["value"] / largest))
        made.append((d, y, full * (floors * 0.62 + 0.35) / 4.07 if city else max(5, full * tier["value"] / largest), floors))
    h = max(y + 9 + tall for _, y, tall, _ in made)
    looks = house_colors(t)
    for i, (d, y, tall, floors) in enumerate(made):
        x = i * (w + gap)
        c.put(d, x, h - tall - 9 - y, w, y)
        drawing = Drawing(t)
        if city:
            unit = tall / (floors * 0.62 + 0.35)
            house(drawing, 0.1, floors * 0.62 + 0.35, 1.1, floors, looks["main" if not i else "soft"], seed=floors, door=1)
            c.svg(drawing, x, h - tall, 1.3 * unit, tall, view=(0, 0, 1.3, floors * 0.62 + 0.35))
        else:
            c.box(x, h - tall, w, tall, (t.main, t.soft, t.dark, t.mute)[i] if i != 1 or c.on != t.soft else t.dark,
                  corners="{0}pt {0}pt 0 0".format(min(6, c.radius())))
    c.box(0, h, c.w, 1.5, t.soft)
    return h + 1.5
