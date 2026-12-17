"""The parts that a plan can ask for.

To add one, write a function that draws it and put it here with ``@part``: its name, what it is for (one line for the
model) and its fields. The check of a plan and the description of the tool come from that.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from word_mcp.designer import charts, fitting
from word_mcp.designer.art import WIDTH, Canvas
from word_mcp.designer.fields import Cell as Value
from word_mcp.designer.fields import Choice, Fields, Flag, Items, LabelOf, Number, Report, Text
from word_mcp.designer.figures import decimals, told_rows, written
from word_mcp.designer.illustrations import ILLUSTRATIONS, illustrate
from word_mcp.designer.look import BULLET, KEY, MM, NUMBER, TOP
from word_mcp.designer.theme import WHITE, is_dark
from word_mcp.designer.writer import Cell, Line, Writer, glued, run

MAX_ROWS = 200
FIRST = ("cover", "title_block", "letter_head")  # one of them opens every document


@dataclass(frozen=True)
class Part:
    draw: Callable[[Writer, dict[str, Any]], None]
    line: str
    fields: Fields


PARTS: dict[str, Part] = {}


def part(name: str, line: str, fields: dict[str, Any], check: Callable[[dict, str, Report], None] | None = None):
    def register(draw):
        PARTS[name] = Part(draw, line, Fields(fields, check=check))
        return draw
    return register


ILLUSTRATION = Choice(tuple(ILLUSTRATIONS), optional=True, note="illustration")
UNIT = Text(8, optional=True)
TITLE = {"title": Text(100, optional=True)}  # above what shows figures
SOURCE = {"source": Text(250, optional=True)}


# -- the beginning ------------------------------------------------------------------------------------------------------


def _logo(w: Writer, part: Any = None) -> Line | None:
    """The logo as it stands in a paragraph or a cell."""
    t = w.theme
    if t.image_path:
        drawing, tall = w.picture(t.image_path, "Logo", 62 * MM, 17 * MM, part, upscale=True)
        return Line("Normal", drawing=drawing, tall=tall, before=0)
    return Line("Logo", t.logo_text) if t.logo_text else None


def _sender(w: Writer, lines: list[str]) -> None:
    t = w.theme
    logo = _logo(w, w.doc.sections[0].first_page_header.part)
    if logo or lines:
        frame = dict.fromkeys(("top", "left", "bottom", "right"), t.soft) if logo and logo.style == "Logo" else {}
        w.sender(Cell([logo or Line("Contact")], edges=frame, valign="center"),
                 Cell([Line("Contact", one) for one in lines] or [Line("Contact")], valign="center"),
                 t.main if t.mood == "bold" else t.soft)


@part("cover", "A whole first page with the title; for reports, studies and long proposals. image_path makes a photo cover.", {
    "subtitle": Text(200, optional=True), "date": Text(40, optional=True), "illustration": ILLUSTRATION,
    "image_path": Text(optional=True)})
def cover(w: Writer, p: dict) -> None:
    t = w.theme
    high = (148 if t.mood != "formal" else 96) * MM * w.page_h / (297 * MM)
    logo = _logo(w)
    photo = w.load(p["image_path"]) if p.get("image_path") else None
    if photo:
        back = w.behind(photo.blob, w.title, high, (photo.width, photo.height))
    else:
        back = w.behind(_drawn(w, p.get("illustration"), w.page_w / high, 1800), "", high, (1800, round(1800 * high / w.page_w)))
    look = w.styles["Title"]
    room = w.page_h - high - TOP * MM - 12 * MM - (logo.tall or 26 if logo else 0)
    told = [p.get("subtitle", ""), " · ".join(filter(None, (p.get("date"), t.contact)))]
    room -= w.rows(told[0], w.styles["Subtitle"], w.width) * w.row_height(w.styles["Subtitle"]) + 18 + look.before + look.after + 20
    wide = w.width - 16 * MM
    size = next((s for s in range(int(look.size) + 4, 18, -1) if w.rows(w.title, look, wide, s) * w.row_height(look, s) <= room
                 and not w.splits(w.title, "Title", wide, s)), 18)
    title = fitting.joined(w.title, size, wide / 72, w.font(look), look.bold)
    if logo:
        w.write("Cover Logo" if logo.text else logo.style, logo.text, inner=back + logo.drawing, tall=logo.tall)
        w.write("Title", title, size=size)
    else:
        w.write("Title", title, size=size, inner=back, before=0)
    w.write("Subtitle", told[0]) if told[0] else None
    w.write("Label", told[1], color=w.styles["Title"].color, keep=False) if told[1] else None
    w.new_page()


def _drawn(w: Writer, name: str | None, ratio: float, pixels: int) -> bytes:
    """An illustration with its ground, ``ratio`` times as wide as high."""
    wide = (6.7 if name == "city" else 9.0) if ratio > 1.2 else 4.5
    canvas = Canvas(w.theme)
    illustrate(canvas, name, WIDTH - wide, wide / ratio * (0.97 if ratio > 1.2 else 1), on=w.theme.scene)
    return canvas.png(WIDTH - wide, wide / ratio, w.theme.scene, pixels)


@part("title_block", "The title on top of the first page, the text follows at once; for offers, minutes, manuals, short reports. "
      "label says what it is, such as Offer 27-014.",
      {"label": Text(50, optional=True), "subtitle": Text(200, optional=True), "illustration": ILLUSTRATION})
def title_block(w: Writer, p: dict) -> None:
    t = w.theme
    _sender(w, [t.contact] if t.contact else [])
    look = w.styles["Title"]
    formal = t.mood == "formal"
    on = WHITE if formal else t.scene
    side = 0 if formal else 45 * MM
    pads = (0, 0, 0, 0) if formal else (16, 0, 16, 0)
    room = w.width - side - pads[0] - pads[2]
    size = next((s for s in range(26, 17, -1) if w.rows(w.title, look, room, s) <= 3 and not w.splits(w.title, "Title", room, s)), 18)
    lines = []
    if p.get("label"):
        lines.append(Line("Label", p["label"], color=w.paint.words(t.label(on), on, 9.5, True)))
    lines.append(Line("Title", fitting.joined(w.title, size, room / 72, w.font(look), look.bold), size=size, before=0,
                      color=w.paint.words(t.ink(on), on, size, look.bold)))
    if p.get("subtitle"):
        lines.append(Line("Lead", p["subtitle"], size=12, color=w.paint.words(t.faint(on), on, 12)))
    # Word gives all cells of a row the same space above and below, so the words bring theirs and the picture has none.
    lines[0] = replace(lines[0], before=0 if formal else 18)
    lines[-1] = replace(lines[-1], after=14 if formal else 18)
    if formal:
        rule = {"bottom": t.main}
        w.table([[Cell(lines, edges=rule)]], [w.width], pads=[pads])
    else:
        picture = w.inline(_drawn(w, p.get("illustration"), 1, 560), "", side, side)
        w.table([[Cell(lines, on, valign="center"), Cell([Line("Picture", drawing=picture, tall=side)], on, valign="bottom")]],
                [w.width - side, side], pads=[pads, (0, 0, 0, 0)], least=(side,))


@part("letter_head", "Opens a letter: the program adds logo and contact. Then come the greeting and the text as paragraphs, and signatures.", {
    "sender": Items(1, 5, Text(60), optional=True), "recipient": Items(1, 6, Text(60)), "date": Text(60),
    "reference": Text(60, optional=True), "subject": Text(120, optional=True)})
def letter_head(w: Writer, p: dict) -> None:
    _sender(w, p.get("sender") or ([w.theme.contact] if w.theme.contact else []))
    right = [Line("Address", p["date"], align="right")]
    if p.get("reference"):
        right.append(Line("Address", p["reference"], align="right", color=w.styles["Source"].color))
    w.table([[Cell([Line("Address", one) for one in p["recipient"]]), Cell(right)]], [w.width * 0.58, w.width * 0.42],
            pads=[(0, 16, 8, 6), (0, 16, 0, 6)], alt="")
    if p.get("subject"):
        w.write("Subject", p["subject"])


@part("contents", "The table of contents, made from the headings; for documents with a cover. title is its name in the language.",
      {"title": Text(40)})
def contents(w: Writer, p: dict) -> None:
    w.contents(p["title"])


# -- words ----------------------------------------------------------------------------------------------------------------


@part("heading", "level 1 is a chapter, 2 and 3 are below it.", {"text": Text(100), "level": Number(optional=True, lowest=1, highest=3)})
def heading(w: Writer, p: dict) -> None:
    level = p.get("level", 1)
    style = w.styles[f"Heading {level}"]
    w.head += 1
    text = fitting.joined(p["text"], style.size, w.width / 72, w.font(style), style.bold)
    w.bookmark(w.write(f"Heading {level}", text, head=True, low=(0.2, 0.14, 0)[level - 1]))


@part("paragraph", "lead is for the first lines of a document or chapter.", {"text": Text(1500), "lead": Flag()})
def paragraph(w: Writer, p: dict) -> None:
    for words in filter(None, (one.strip() for one in p["text"].split("\n"))):
        w.write("Lead" if p.get("lead") else "Normal", words)


@part("list", "numbered for an order or for points to refer to.", {"items": Items(2, 20, Text(400)), "numbered": Flag()})
def a_list(w: Writer, p: dict) -> None:
    numbered, last = p.get("numbered"), len(p["items"]) - 1
    marker = w.a_list(NUMBER) if numbered else 0
    for i, item in enumerate(p["items"]):
        w.write("List Number" if numbered else "List Bullet", item, marker=marker, after=10 if i == last else None)


@part("callout", "A tinted box: a warning, a condition, what it means for the reader.", {"title": Text(80, optional=True), "text": Text(600)})
def callout(w: Writer, p: dict) -> None:
    if p.get("title"):
        w.write("Callout Title", p["title"])
    w.write("Callout", p["text"], before=0 if p.get("title") else None)


@part("statement", "The one sentence to remember, large; at most two in a document.", {"text": Text(200)})
def statement(w: Writer, p: dict) -> None:
    w.write("Statement", p["text"])


@part("quote", "", {"text": Text(400), "by": Text(80, optional=True)})
def quote(w: Writer, p: dict) -> None:
    before, after = {"el": "«»", "fr": "«»", "ru": "«»", "uk": "«»", "de": "„“", "bg": "„“", "cs": "„“", "pl": "„”", "ro": "„”",
                     "hu": "„”"}.get(w.language, "“”")
    w.write("Quote", before + p["text"].strip("\"'«»“”„‘’ ") + after, keep=bool(p.get("by")), after=None if p.get("by") else 18)
    if p.get("by"):
        w.write("Quote By", p["by"])


# -- figures --------------------------------------------------------------------------------------------------------------


def _source(w: Writer, p: dict) -> None:
    if p.get("source"):
        w.write("Source", p["source"])


def _caption(w: Writer, p: dict) -> None:
    if p.get("title"):
        w.write("Caption", p["title"])


def _cards(w: Writer, cards: list[tuple[str, list[Line]]], keep: bool) -> None:
    """Filled blocks side by side. Those on white stand under a line instead. When a long word does not fit even in small letters,
    four stand two by two, and others one below the other."""
    t, pad, gap = w.theme, 12, 10
    ruled = all(on == WHITE for on, _ in cards)
    for count in (4, 2, 1) if len(cards) == 4 else (len(cards), 1):
        sizes = w.unbroken([line for _, inner in cards for line in inner], w.width / count - 2 * pad - gap)
        if sizes:
            break
    cells = [Cell([replace(line, size=sizes[line.style]) if sizes else line for line in inner], on,
                  {"top": w.styles["Title"].color, "bottom": t.soft} if ruled else {}) for on, inner in cards]
    if ruled:
        pads = [(0 if i == 0 else pad, 10, 0 if i == count - 1 else pad, 6) for i in range(count)]
        lines = ""
    else:  # the space between them is a white line, of which each cell has a half
        pads = [(pad + gap / 2 * (i > 0), 13, pad + gap / 2 * (i < count - 1), 13) for i in range(count)]
        lines = "".join(f'<w:inside{way} w:val="single" w:sz="{gap * 8}" w:space="0" w:color="FFFFFF"/>' for way in "HV")
    w.table([cells[at:at + count] for at in range(0, len(cells), count)], [w.width / count] * count, pads=pads, lines=lines, keep=keep)


@part("figures", "2-4 key figures side by side, the most important first.", {"figures": Items(2, 4, Fields({
    "number": Text(12), "label": Text(50), "text": Text(120, optional=True)})), **SOURCE})
def figures(w: Writer, p: dict) -> None:
    t, entries = w.theme, p["figures"]
    count = len(entries)
    grounds = [WHITE] * count if t.mood == "formal" else [t.main] + [t.pale] * (count - 1)
    room = w.width / count - 34
    size = w.fitted([entry["number"] for entry in entries], "Number", room, 13)
    cards = []
    for entry, on in zip(entries, grounds):
        loud = t.main if on == WHITE else t.ink(on)
        number = re.sub(r"^-(?=[\d.,$€£])", "−", entry["number"])
        lines = [Line("Number", number, w.paint.words(loud, on, size, True), size, before=0),
                 Line("Label", entry["label"], w.paint.words(t.ink(on), on, 9.5, True))]
        if entry.get("text"):
            lines.append(Line("Card Text", entry["text"], w.paint.words(t.body(on), on, 9.5)))
        cards.append((on, lines))
    _cards(w, cards, bool(p.get("source")))
    _source(w, p)


def _full_series(p: dict, name: str, report: Report) -> None:
    for at, series in enumerate(p["series"], 1):
        if len(series["values"]) != len(p["labels"]):
            report(f'"series {at} values" needs one value for each label: {len(p["labels"])}, not {len(series["values"])}.')
    values = [value for series in p["series"] for value in series["values"]]
    if p["chart"] in ("pie", "stacked") and (min(values) < 0 or not any(values)):
        report(f'a {p["chart"]} chart cannot show negative values, or only zeros. Use a column chart.')
    if p["chart"] == "pie" and (len(p["series"]) > 1 or len(p["labels"]) > 6):
        report("a pie chart shows one series with at most 6 labels.")
    if "highlight" in p and (len(p["series"]) > 1 or p["chart"] not in ("column", "bar")):
        report('"highlight" is only for a column or bar chart with one series.')


@part("chart", "bar for long labels; line for time; pie: one series, at most 6 labels.", {
    **TITLE, "chart": Choice(charts.KINDS), "unit": UNIT, "labels": Items(2, 12, Text(30)),
    "series": Items(1, 4, Fields({"name": Text(40), "values": Items(2, 12, Number())})),
    "highlight": LabelOf("labels"), **SOURCE}, check=_full_series)
def chart(w: Writer, p: dict) -> None:
    kind, labels, unit = p["chart"], p["labels"], p.get("unit", "")
    series = [(s["name"], s["values"]) for s in p["series"]]
    title = p.get("title") or series[0][0]
    book, alt = charts.workbook(labels, series), charts.told(title, labels, series, w.language, unit)
    if kind not in ("pie", "bar") and not charts.labels_fit(labels, w.width, w.theme.font):
        w.report('the "labels" are too long to stand side by side. Use "chart": "bar", or shorter or fewer labels.')
    _caption(w, p)

    def drawn(wide: float, high: float) -> str:
        return w.chart(lambda link: charts.chart_xml(kind, labels, series, w.theme, w.language, unit, wide, high, link,
                                                     p.get("highlight")), book, alt, wide, high)
    if kind == "pie":
        return _pie(w, p, labels, series[0][1], unit, drawn)
    high = 62 * MM
    if kind == "bar":
        high = (14 + len(labels) * max(8, 6.5 * len(series))) * MM
    left = w.flow.left() - (30 if p.get("source") else 0)
    if high * 0.72 < left < high:  # a little lower, when that saves an empty foot
        high = left
    w.write("Picture", "", inner=drawn(w.width, high), tall=high, keep=bool(p.get("source")), after=None if p.get("source") else 14)
    _source(w, p)


def _pie(w: Writer, p: dict, labels: list[str], values: list[float], unit: str, drawn: Callable[[float, float], str]) -> None:
    """The names and the numbers stand beside the pie, so that those of small slices never touch."""
    side, colors, places = 50 * MM, charts.colors(w.theme), decimals(values, unit)
    key = [Line("Key", label, drawing=run("■  ", w.paint.color(colors[i])),
                xml=f"<w:r><w:tab/></w:r>{run(written(v, w.language, unit, places), '<w:b/>')}")
           for i, (label, v) in enumerate(zip(labels, values))]
    inner = w.width * KEY
    w.table([[Cell([Line("Picture", drawing=drawn(side, side), tall=side)]), Cell(key, valign="center")]],
            [w.width - inner - 16, inner + 16], pads=[((w.width - inner - 16 - side) / 2, 4, 0, 4), (0, 4, 16, 4)],
            keep=bool(p.get("source")))
    _source(w, p)


_NUMBER = re.compile(r"\W*\d[\d.,\s]*\W*\w{0,3}|[-–]")  # a column with mostly such cells stands to the right


def _full_rows(p: dict, name: str, report: Report) -> None:
    for at, row in enumerate(p["rows"], 1):
        if len(row) != len(p["columns"]):
            report(f'"rows {at}" needs {len(p["columns"])} cells, one for each column, not {len(row)}.')


@part("table", "Cells are texts or plain numbers; an empty text for none. total: the last row is a sum. highlight: one column.", {
    **TITLE, "columns": Items(2, 7, Text(40), blank=True), "rows": Items(1, MAX_ROWS, Items(2, 7, Value(300), blank=True)), "total": Flag(),
    "highlight": LabelOf("columns"), **SOURCE}, check=_full_rows)
def table(w: Writer, p: dict) -> None:
    t, columns = w.theme, p["columns"]
    rows = told_rows(columns, p["rows"], w.language)
    right = [i > 0 and sum(bool(_NUMBER.fullmatch(row[i])) for row in rows) * 2 > sum(bool(row[i]) for row in rows) for i in range(len(columns))]
    chosen = columns.index(p["highlight"]) if "highlight" in p else -1
    pad, size = 6.5, 9.5 if len(columns) < 6 else 8.5
    # smaller letters, when the longest words of all columns do not fit side by side
    size = next((s for s in (size, size - 0.5, size - 1, 8, 7.5) if sum(_longest(w, [columns, *rows], s, pad)) <= w.width), size)
    widths = _widths(w, [columns, *rows], size, pad)
    bright = t.main
    cells = [[Cell([Line("Table Head", words, size=size if size != 9.5 else 0, align="right" if right[i] else "")], t.dark)
              for i, words in enumerate(columns)]]
    for r, row in enumerate(rows):
        ground = t.pale if p.get("total") and r == len(rows) - 1 else WHITE
        cells.append([])
        for i, words in enumerate(row):
            hot = i == chosen
            on = bright if hot else ground
            words = f"**{words}**" if words and (hot or i == 0 or ground != WHITE) and "**" not in words else words
            color = w.paint.words(WHITE if hot else t.ink(on) if i == 0 else t.body(on), on, size)
            cells[-1].append(Cell([Line("Table Text", words, color, size if size != 9.5 else 0, "right" if right[i] else "")], on))
    _caption(w, p)
    w.table(cells, widths, pads=[(pad, 4.5, pad, 4.5)] * len(columns), style="DesignedTable", heads=1, total=p.get("total", False),
            keep=bool(p.get("source")), alt=p.get("title") or ", ".join(columns))
    _source(w, p)


def _longest(w: Writer, rows: list[list[str]], size: float, pad: float) -> list[float]:
    """The room that the longest word of each column takes."""
    return [max(fitting.width(one, size, w.theme.font, True) for row in rows for one in re.split("[ \n]", glued(row[i]))) * 72 + 2 * pad + 4
            for i in range(len(rows[0]))]


def _widths(w: Writer, rows: list[list[str]], size: float, pad: float) -> list[float]:
    """Each column gets what its words need. Those with sentences share what is left."""
    font, count = w.theme.font, len(rows[0])

    def measure(words: str) -> float:
        return fitting.width(words, size, font, True) * 72
    whole = [max(measure(line) for row in rows for line in row[i].split("\n")) + 2 * pad + 4 for i in range(count)]
    word = _longest(w, rows, size, pad)
    if sum(word) > w.width:
        word = [min(one, w.width / count * 1.3) for one in word]
    if sum(whole) <= w.width:
        spare = (w.width - sum(whole)) / sum(whole)
        return [one * (1 + spare) for one in whole]
    if sum(word) >= w.width:
        return [one * w.width / sum(word) for one in word]
    # Between its longest word and its longest line, by the square root, so that one long cell does not take all.
    wish = [max(0.0, one - least) ** 0.5 for one, least in zip(whole, word)]
    spare = (w.width - sum(word)) / sum(wish)
    return [least + one * spare for one, least in zip(wish, word)]


@part("steps", "What to do, in order, side by side. More than 4 steps: a numbered list.", {"steps": Items(2, 4, Fields({"title": Text(40), "text": Text(160)}))})
def steps(w: Writer, p: dict) -> None:
    t, entries = w.theme, p["steps"]
    grounds = [WHITE] * len(entries) if t.mood == "formal" else t.shades(len(entries))
    cards = []
    for i, (entry, on) in enumerate(zip(entries, grounds), 1):
        loud = t.ink(on) if is_dark(on) else t.main
        cards.append((on, [Line("Number", str(i), w.paint.words(loud, on, 28, True), before=0),
                           Line("Card Title", entry["title"], w.paint.words(t.ink(on), on, 12, True)),
                           Line("Card Text", entry["text"], w.paint.words(t.body(on), on, 9.5))]))
    _cards(w, cards, False)


@part("details", "Short facts as label and value: the data of an offer, the people and place of a meeting.", {
    **TITLE, "rows": Items(1, 15, Fields({"label": Text(40), "value": Value(300)}))})
def details(w: Writer, p: dict) -> None:
    t, rows = w.theme, [(row["label"], _told(w, row)) for row in p["rows"]]
    _caption(w, p)
    names, values = ([fitting.width(words, 9.5, t.font, bold) * 72 for words in column] for column, bold in zip(zip(*rows), (True, False)))
    wide, half = max(max(names) + 20, w.width * 0.16), w.width / 2
    pairs = len(rows) > 3 and wide + max(values) + 22 < half and not any("\n" in value for _, value in rows)
    if pairs:  # short facts stand two by two
        rows += [("", "")] * (len(rows) % 2)
        rows = [a + b for a, b in zip(rows[::2], rows[1::2])]
        widths = [wide, half - wide] * 2
    else:
        wide = min(max(wide, w.width * 0.22), w.width * 0.4)
        widths = [wide, w.width - wide]
    edge = {"bottom": t.soft}
    cells = [[Cell([Line("Table Text" if i % 2 else "Label", words, before=0)], edges=edge) for i, words in enumerate(row)] for row in rows]
    w.table(cells, widths, pads=[(0, 4.5, 8, 3), (0, 4.5, 12, 4.5)] * (1 + pairs), alt=p.get("title", ""))


def _told(w: Writer, row: dict) -> str:
    value = row["value"]
    return value if isinstance(value, str) else written(value, w.language, "", decimals([value], row["label"]))


# -- arrangement ------------------------------------------------------------------------------------------------------------


@part("image", "A PNG or JPEG file. alt says what it shows; title stands above it.", {
    **TITLE, "image_path": Text(), "alt": Text(200), "small": Flag(), **SOURCE})
def image(w: Writer, p: dict) -> None:
    _caption(w, p)
    most = w.width * (0.5 if p.get("small") else 1)
    drawing, tall = w.picture(p["image_path"], p["alt"], most, 120 * MM)
    left = w.flow.left() - (30 if p.get("source") else 0)
    if tall * 0.75 < left < tall:
        drawing, tall = w.picture(p["image_path"], p["alt"], most, left)
    w.write("Picture", "", inner=drawing, tall=tall, keep=bool(p.get("source")), after=None if p.get("source") else 14)
    _source(w, p)


def _some_words(p: dict, name: str, report: Report) -> None:
    for at, side in enumerate(p["sides"], 1):
        if not side.keys() & {"text", "items", "image_path"}:
            report(f'"sides {at}" needs a text, items or an image_path.')
        if "image_path" in side and "alt" not in side:
            report(f'"sides {at} alt" is missing.')


@part("two_columns", "Two things side by side: options, for and against, a picture with its text.", {"sides": Items(2, 2, Fields({
    "title": Text(60, optional=True), "text": Text(700, optional=True), "items": Items(1, 8, Text(160), optional=True),
    "image_path": Text(optional=True), "alt": Text(200, optional=True)}))}, check=_some_words)
def two_columns(w: Writer, p: dict) -> None:
    half, gap = w.width / 2, 12
    cells = []
    for side in p["sides"]:
        lines = []
        if side.get("title"):
            lines.append(Line("Card Title", side["title"]))
        if side.get("image_path"):
            drawing, tall = w.picture(side["image_path"], side.get("alt", ""), half - gap, 90 * MM)
            lines.append(Line("Normal", drawing=drawing, tall=tall))
        lines += [Line("Normal", words) for words in side.get("text", "").split("\n") if words.strip()]
        lines += [Line("List Bullet", item, marker=BULLET) for item in side.get("items", [])]
        cells.append(Cell(lines or [Line("Gap")]))
    w.table([cells], [half, half], pads=[(0, 6, gap, 0), (gap, 6, 0, 0)])


@part("page_break", "Only where a new page is a must: text flows on by itself.", {})
def page_break(w: Writer, p: dict) -> None:
    w.new_page()


@part("signatures", "Places to sign, or the name below a letter.", {"people": Items(1, 3, Fields({
    "label": Text(60, optional=True), "name": Text(50), "role": Text(80, optional=True)}))})
def signatures(w: Writer, p: dict) -> None:
    people = p["people"]
    w.hold_last()
    if len(people) == 1 and not people[0].get("label"):  # a letter: room for the hand, and no line
        w.write("Signature", people[0]["name"], keep=bool(people[0].get("role")))
        if people[0].get("role"):
            w.write("Address", people[0]["role"], color=w.styles["Source"].color)
        return
    count, gap, blank = max(2, len(people)), 24, Cell([Line("Gap")])
    labels, names, widths = [], [], []
    for i in range(count):
        one = people[i] if i < len(people) else None
        labels.append(Cell([Line("Label", one.get("label", ""))]) if one else blank)
        names.append(Cell([Line("Card Title", one["name"], size=10.5, before=5), *(
            [Line("Card Text", one["role"], w.styles["Source"].color)] if one.get("role") else [])],
            edges={"top": w.styles["Title"].color}) if one else blank)
        widths.append((w.width - gap * (count - 1)) / count)
        if i < count - 1:
            for row, wide in ((labels, 0), (names, 0), (widths, gap)):
                row.append(wide or blank)
    w.table([labels, names], widths, pads=[(0, 0, 0, 0)] * len(widths), least=(24 * MM, 0))
