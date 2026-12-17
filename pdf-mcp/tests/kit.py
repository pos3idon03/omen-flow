"""What the tests share: plans as long as the model is told, a Gotenberg that is not there, and a look at the drawn boxes."""

import asyncio
import io
import re
from dataclasses import dataclass
from html.parser import HTMLParser

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject

from pdf_mcp import utils
from pdf_mcp.designer import fields, fitting, maker
from pdf_mcp.designer.diagrams import Mark
from pdf_mcp.designer.fields import Cell
from pdf_mcp.designer.parts import PARTS

PDF = "file.pdf"
WORDS = {
    "el": "Οι τιμές των διαμερισμάτων ανέβηκαν και φέτος στην Αθήνα, ενώ η άνοδος στη Θεσσαλονίκη έγινε πιο ήπια. ",
    "en": "The waiting time of our customers went down this year, while the number of tickets went up again. ",
}


def sample(kind, language="en", most=True, name=""):
    """A value for a field, as long as the model is told that it may be."""
    if isinstance(kind, fields.OneKind):
        made = part("chart" if name.endswith("0") else "text", language, most)
        return {**made, "text": made["text"][:400]}
    if isinstance(kind, fields.Fields):
        return {key: sample(inner, language, most, key) for key, inner in kind.fields.items()
                if key not in ("display", "width") and not isinstance(inner, fields.LabelOf)}
    if isinstance(kind, fields.Items):
        count = kind.highest if most else kind.lowest
        return [sample(kind.of, language, most, f"{name}{i}") for i in range(count)]
    if isinstance(kind, fields.Number):
        return min(kind.highest, 42.5)
    if isinstance(kind, fields.Choice):
        return kind.options[0]
    if isinstance(kind, fields.Flag):
        return False
    if name == "unit":
        return "%"
    if name == "image_path":
        return "photo.png"
    if name == "number":
        return "+88.888.888%"[: kind.limit]
    if isinstance(kind, Cell):
        return (WORDS[language] * 2)[: 18 if isinstance(kind, Mark) else 14].strip()
    long = WORDS[language] * 25
    return long[: kind.limit if most else min(kind.limit, 12)].strip()


def part(name, language="en", most=True, **rest):
    made = {"kind": name, **sample(PARTS[name].fields, language, most)}
    if name == "cover":
        made.pop("image_path")
    if name == "comparison":
        made["rows"] = [{**row, "values": row["values"][: len(made["columns"])]} for row in made["rows"]]
    if name == "table":
        count = 5 if most else 2
        made["columns"] = made["columns"][:count]
        made["rows"] = [row[:count] for row in made["rows"]][: 12 if most else 2]
    if name == "chart":
        made["labels"] = [f"{one[:8]}{i}" for i, one in enumerate(made["labels"])]
        made["series"] = made["series"][:2]
    if name == "text" and most:
        made["text"] = made["text"][:900].strip()
    return {**made, **rest}


def page(*parts, **rest):
    own = {"title": "A short title"} if parts and parts[0].get("kind") == "cover" else {}
    return {**own, "parts": list(parts), **rest}


def design(*pages, language="en", theme=None, filename=PDF, title="A title", **rest):
    return asyncio.run(maker.design_pdf(filename, title, language, list(pages), theme, **rest))


def revise(*changes):
    return asyncio.run(maker.revise_pdf(PDF, list(changes)))


def plan_of(filename=PDF):
    return asyncio.run(maker.read_pdf_plan(filename))


class Printer:
    """Stands for Gotenberg: as many pages as the HTML has, with its words as content, and the HTML to look at."""

    def __init__(self, monkeypatch):
        self.html = ""
        monkeypatch.setattr(maker, "to_pdf", self.to_pdf)

    async def to_pdf(self, html):
        self.html = html
        writer = PdfWriter()
        for number, sheet in enumerate(html.split('<article class="page"')[1:]):
            made = writer.add_blank_page(595, 842)
            stream = DecodedStreamObject()
            stream.set_data(f"% {number} {re.sub('<[^>]+>', ' ', sheet)}".encode())
            made[NameObject("/Contents")] = writer._add_object(stream)
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue()


# -- the boxes of the HTML --------------------------------------------------------------------------------------------


@dataclass
class Box:
    page: int
    tag: str
    left: float
    top: float
    right: float
    bottom: float
    ground: str = ""
    ink: str = ""
    size: float = 0
    bold: bool = False
    words: str = ""


class Boxes(HTMLParser):
    """All boxes with their place on the page, in the order in which they are drawn."""

    EMPTY = ("img", "meta", "br", "col", "rect", "ellipse", "path", "polyline")

    def __init__(self, html):
        super().__init__()
        self.found, self.open, self.page, self.scale = [], [], 0, None
        self.feed(html[html.index("<body>"):])

    def handle_starttag(self, tag, attributes):
        own, style = dict(attributes), dict(re.findall(r"([\w-]+):([^;]+)", dict(attributes).get("style") or ""))
        if own.get("class") == "page":
            self.page += 1
        x, y = self.open[-1][1:3] if self.open else (0, 0)
        points = {key: float(value[:-2]) for key, value in style.items() if re.fullmatch(r"-?[\d.]+pt", value)}
        box = None
        if "left" in style:
            x, y = x + points.get("left", 0), y + points.get("top", 0)
            font = re.match(r"(\d+) ([\d.]+)pt", style.get("font", ""))
            box = Box(self.page, tag, x, y, x + points["width"], y + points["height"], style.get("background", "")[1:], style.get("color", "")[1:],
                      float(font[2]) if font else 0, bool(font) and font[1] == "700")
            self.found.append(box)
        elif tag in ("td", "th") and "color" in style:
            box = Box(self.page, tag, 0, 0, 0, 0, "", style["color"][1:], points["font-size"], style["font-weight"] == "700")
            self.found.append(box)
        if tag == "svg":
            view = [float(v) for v in own["viewbox"].split()]
            self.scale = (x, y, view, (box.right - box.left) / view[2] if box else 1)
        if tag in ("rect", "ellipse") and self.scale and "fill" in own:
            left, top, view, share = self.scale
            a = {key: float(value) for key, value in own.items() if re.fullmatch(r"-?[\d.]+", value)}
            if tag == "ellipse":
                a = {"x": a["cx"] - a["rx"], "y": a["cy"] - a["ry"], "width": 2 * a["rx"], "height": 2 * a["ry"]}
            x1, y1 = left + (a["x"] - view[0]) * share, top + (a["y"] - view[1]) * share
            self.found.append(Box(self.page, tag, x1, y1, x1 + a["width"] * share, y1 + a["height"] * share, own["fill"][1:]))
        if tag == "text":
            left, top, _, _ = self.scale
            size, bold = float(own["font-size"]), own["font-weight"] == "700"
            box = Box(self.page, "text", left + float(own["x"]), top + float(own["y"]) - size * 0.75, 0, top + float(own["y"]) + size * 0.22, "",
                      own["fill"][1:], size, bold)
            box.anchor = own["text-anchor"]
            self.found.append(box)
        if tag not in self.EMPTY:
            self.open.append((tag, x, y, box))

    def handle_startendtag(self, tag, attributes):
        self.handle_starttag(tag, attributes)

    def handle_endtag(self, tag):
        while self.open:
            name, _, _, box = self.open.pop()
            if name == "text":
                wide = fitting.width(box.words, box.size, "Arial", box.bold) * 72
                box.left -= {"start": 0, "middle": wide / 2, "end": wide}[box.anchor]
                box.right = box.left + wide
            if name == tag:
                return

    def handle_data(self, data):
        for _, _, _, box in reversed(self.open):
            if box:
                if box.tag not in ("div", "section", "figure", "header", "footer", "ul", "ol", "table", "svg") or box.size:
                    box.words += data
                return


def written(html):
    """The boxes with words, and pictures."""
    return [box for box in Boxes(html).found if box.right and (box.words.strip() or box.tag in ("img", "table"))]


def light(color):
    parts = [int(color[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    parts = [p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
    return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2] + 0.05


def set_workdir(monkeypatch, folder):
    monkeypatch.setattr(utils, "WORKDIR", str(folder))


