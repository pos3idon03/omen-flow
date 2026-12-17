"""Puts the parts on pages. A page of a brochure or a flyer is one sheet, whose parts share its height. A report flows."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from html import escape
from typing import Any

from pdf_mcp.designer.canvas import Canvas
from pdf_mcp.designer.parts import EVERY, PARTS, compose, growth
from pdf_mcp.designer.pictures import Pictures
from pdf_mcp.designer.theme import WHITE, Theme

A4, LETTER = (595.28, 841.89), (612.0, 792.0)  # points
PAPERS = {"A4": A4, "A4 landscape": A4[::-1], "Letter": LETTER, "Letter landscape": LETTER[::-1]}
MARGIN, TOP = 51.0, 48.0
SCALES = (1.16, 1.1, 1.05, 1, 0.96, 0.92, 0.88, 0.84)  # of all texts of a page
RIGHT_TO_LEFT = ("ar", "he", "fa", "ur")
Problem = Callable[[int, str], None]


@dataclass
class Block:
    """One part of a page, ready to be drawn at any size."""

    page: int
    name: str
    p: dict
    head: dict | None = None
    ground: str | None = None
    height: float = 0
    above: float = 0
    below: float = 0
    grow: float = 0

    @property
    def part(self):
        return PARTS[self.p["kind"]]

    @property
    def most(self) -> float:
        return growth(self.p)


@dataclass
class Sheet:
    """One page of paper."""

    html: list[str] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    used: float = 0
    full: bool = False  # nothing may follow


class Layout:
    def __init__(self, plan: dict[str, Any], theme: Theme, pictures: Pictures, problem: Problem):
        self.plan, self.theme, self.pictures, self.problem = plan, theme, pictures, problem
        self.w, self.h = PAPERS[plan["paper"]]
        self.report = plan["format"] == "report"
        self.margin = 64.0 if self.report else MARGIN
        self.room = self.w - 2 * self.margin

    def pages(self, good: list[bool]) -> list[str]:
        """The sheets as HTML. Only the pages whose fields are right are drawn."""
        numbered = [(number, page) for number, page in enumerate(self.plan["pages"], 1) if good[number - 1]]
        return self._flow(numbered) if self.report else self._designed(numbered)

    def _canvas(self, k: float, report: Callable[[str], None] = lambda _: None, on: str = WHITE) -> Canvas:
        return Canvas(self.theme, self.plan["language"], self.pictures, report, w=self.room, k=k, on=on)

    def _blocks(self, number: int, page: dict) -> list[Block]:
        found = []
        for at, p in enumerate(page["parts"], 1):
            part, head = PARTS[p["kind"]], None
            if at == 1 and p["kind"] == "cover":
                p = {"subtitle": page.get("text"), **p, "title": page.get("title", "")}
            elif at == 1 and (page.get("title") or page.get("text")) and p["kind"] != "certificate":
                head = {"title": page.get("title"), "text": page.get("text"), "tag": "h2"}
            if at == 1 and p["kind"] == "picture" and not head and not p.get("title") and not p.get("whole") and not self.report:
                p = {**p, "full": True}
            found.append(Block(number, f"parts {at}", p, head, part.ground(self.theme) if part.ground else None))
        return found

    # -- a brochure or a flyer --------------------------------------------------------------------------------------------

    def _designed(self, pages: list[tuple[int, dict]]) -> list[str]:
        made = {number: self._blocks(number, page) for number, page in pages}
        for number, page in pages:
            self._bands(made[number])
        largest = {number: next((k for k in SCALES if self._needs(made[number], page, k) <= self.h), 0) for number, page in pages}
        usual = [k for number, k in largest.items() if k and not all(b.part.whole for b in made[number])]
        most = min(usual, default=1) + 0.1  # the texts of two pages are of about the same size
        html = []
        for number, page in pages:
            k = min(largest[number], 1 if all(b.part.whole for b in made[number]) else most)
            if k:
                html.append(self._sheet(number, page, made[number], k))
            else:
                self._too_much(number, page, made[number])
        return html

    def _bands(self, blocks: list[Block]) -> None:
        """Parts on white get a pale band here and there, so that the page has a rhythm."""
        def plain(b: Block) -> bool:
            return not b.ground and not b.part.whole and not (b.part.edge and self.theme.mood == "bold")

        t = self.theme
        if t.mood == "formal":
            return
        for before, b, after in zip([None, *blocks], blocks, [*blocks[1:], None]) if t.mood == "bold" else ():
            if b.ground and (before and (before.ground == b.ground or self._edge(before))):  # two bands that touch differ
                b.ground = t.main if b.ground == t.dark or after and after.part.whole else t.dark
        for at in range(len(blocks) - 1, 0, -1):
            if all(plain(b) for b in blocks[at - 1:at + 2]):
                blocks[at].ground = self.theme.pale

    def _pads(self, blocks: list[Block], page: dict, k: float) -> float:
        """Sets the space around each part, and tells the height of the line at the foot."""
        foot = self._foot_height(page)
        for at, b in enumerate(blocks):
            def apart(other: Block | None) -> bool:
                return bool(other and (other.ground or other.part.whole or self._edge(other)))
            before, after = blocks[at - 1] if at else None, blocks[at + 1] if at + 1 < len(blocks) else None
            titled = bool(b.head or b.p.get("title") or b.p.get("text") and b.part.fields.fields.get("text") is EVERY["text"])
            if b.part.whole:
                b.above = b.below = 0
            elif b.ground:
                b.above, b.below = TOP if not at else 28, (28 if after else 18 + foot)
            elif self._edge(b):
                b.above, b.below = TOP if not at else 28 if titled else 0, 0 if after else 14
            else:
                b.above = (0 if b.p.get("full") else TOP) if not at else 26 if apart(before) else 13
                b.below = 12 if not after else 26 if apart(after) else 13
        return 0 if blocks[-1].ground or blocks[-1].part.whole else foot

    def _edge(self, b: Block) -> bool:
        return b.part.edge and self.theme.mood == "bold"

    def _foot_height(self, page: dict) -> float:
        tall = self._canvas(1).height(page.get("source"), self.room - 40, 8)
        return max(tall, 10) + 26 if page.get("source") or self._numbered() else 26

    def _numbered(self) -> bool:
        return len(self.plan["pages"]) > 1

    def _draw(self, b: Block, k: float, grow: float, report: Callable[[str], None], foot: float) -> tuple[Canvas, float]:
        c = self._canvas(k, report)
        if b.part.whole:
            return compose(c, {**b.p, "edge": self.margin, "foot": foot}, self.w, grow, b.name)
        sizes = (24.0, 14.0) if self.report else (29.0, 19.0 if b.ground or not b.head else 13.0)
        edge = 0 if self.report or b.part.edge and not self._edge(b) else self.margin
        p = {**b.p, "low": b.below} if b.p["kind"] == "statement" else b.p
        inset = 20 if self.report and b.ground else 0
        return compose(c, p, self.room - 2 * inset, grow, b.name, head=b.head, on=b.ground, edge=edge, sizes=sizes)

    def _needs(self, blocks: list[Block], page: dict, k: float) -> float:
        foot = self._pads(blocks, page, k)
        for b in blocks:
            b.grow = 0
            b.height = self._draw(b, k, 0, lambda _: None, self._foot_height(page))[1]
        return sum(b.above + b.height + b.below for b in blocks) + foot

    def _sheet(self, number: int, page: dict, blocks: list[Block], k: float) -> str:
        spare, last = self.h - self._needs(blocks, page, k), blocks[-1]
        spare = _share(blocks, spare)
        free = any(b.most > 1000 for b in blocks)
        if not free and spare > self.h * 0.42:
            self.problem(number, f"would be nearly empty: its parts fill only {round(100 - 100 * spare / self.h)}% of it. "
                                 "Add a part, or put these on another page.")
        slots = [(b, side) for b in blocks if not b.part.whole for side in ("above", "below")
                 if getattr(b, side) and not (b is blocks[0] and side == "above" and b.p.get("full"))]
        if slots:
            more = min(spare / len(slots), 24)
            for b, side in slots:
                setattr(b, side, getattr(b, side) + more)
            spare -= more * len(slots)
        if last.ground:
            last.above, last.below = last.above + spare * 0.35, last.below + spare * 0.65
        out, y = [], 0.0
        for b in blocks:
            drawn, tall = self._draw(b, k, b.grow, lambda sentence: self.problem(number, sentence), self._foot_height(page))
            whole = b.above + tall + b.below
            if b.ground:
                out.append(_box(0, y, self.w, whole if b is not last else self.h - y, b.ground))
                if b.ground == WHITE and b is not blocks[0]:
                    out.append(_box(self.margin, y, self.room, 0.75, self.theme.soft))
            out.append(_placed(drawn, 0 if b.part.whole else self.margin, y + b.above, tall))
            y += whole
        if last.p["kind"] not in ("cover", "certificate"):
            out.append(self._foot(page, number, last))
        return self._paper(out)

    def _foot(self, page: dict, number: int, last: Block) -> str:
        t, closing = self.theme, last.p["kind"] == "closing"
        on = t.stage if closing else last.ground or WHITE
        c = self._canvas(1, lambda sentence: self.problem(number, sentence), on)
        w = self.w - self.margin - min(230, self.w * 0.38) - 24 - self.margin if closing else self.room - 110
        size = 8 if c.height(page.get("source"), w, 8) < 40 or not closing else 7
        tall = c.text(page.get("source"), 0, 0, w, size, color=t.faint(on), name="source", most=4)
        if self._numbered() and not closing and page["parts"][0]["kind"] != "cover":
            aside = 60 if last.p["kind"] == "statement" else 0  # its shapes stand in the corner
            c.text(str(number), self.room - 30 - aside, max(0, tall - 11.6), 30, 8, color=t.faint(on), align="end")
        return _placed(c, self.margin, self.h - 24 - max(tall, 11.6), max(tall, 11.6), "footer")

    def _too_much(self, number: int, page: dict, blocks: list[Block]) -> None:
        """Says which text must become shorter, and how much of it fits."""
        k, share = SCALES[-1], self._needs(blocks, page, SCALES[-1]) / self.h
        texts = sorted(_texts(page, ""), key=lambda found: -len(found[1]))
        for name, words, put in texts[:1]:
            low, high = 0, len(words)
            while low < high:
                middle = (low + high + 1) // 2
                put(words[:middle].strip())
                trial = self._blocks(number, page)
                low, high = (middle, high) if self._needs(trial, page, k) <= self.h else (low, middle - 1)
            put(words)
            if low > max(40, len(words) * 0.35):
                return self.problem(number, f'"{name}" is too long ({len(words)} characters). Use at most {int(low * 0.97)}, '
                                            "or put a part on another page.")
        biggest = max(blocks, key=lambda b: b.height)
        self.problem(number, f"holds too much: it needs {round(share * 100)}% of the height there is. Shorten its texts, or put "
                             f'"{biggest.name}" ({biggest.p["kind"]}) on another page.')

    # -- a report ---------------------------------------------------------------------------------------------------------

    def _flow(self, pages: list[tuple[int, dict]]) -> list[str]:
        tries = []
        for k in (1, 0.97, 0.94, 1.04):  # the size at which nothing is too high, and the last page not nearly empty
            sheets, wrong = self._paginate(pages, k)
            tries.append((-len(wrong), min(0.3, self._filled(sheets[-1])), -len(tries), k, sheets, wrong))
            if not wrong and (self._filled(sheets[-1]) > 0.3 or len(sheets) == 1):
                break
        *_, k, sheets, wrong = max(tries, key=lambda one: one[:3])
        for number, sentence in wrong:
            self.problem(number, sentence)
        starts = {}
        for at, sheet in enumerate(sheets, 1):
            for b in sheet.blocks:
                starts.setdefault(b.page, at)
        self.entries = [(page["title"], starts.get(number, "")) for number, page in self._chapters(pages)]
        return [self._finish(sheet, at, k, at == len(sheets)) for at, sheet in enumerate(sheets, 1)]

    @staticmethod
    def _chapters(pages: list[tuple[int, dict]]) -> list[tuple[int, dict]]:
        return [(number, page) for number, page in pages if page.get("title") and page["parts"][0]["kind"] != "cover"
                and not any(p["kind"] == "contents" for p in page["parts"])]

    def _filled(self, sheet: Sheet) -> float:
        return 1 if sheet.full else (sheet.used - 60) / (self.h - 130)

    def _paginate(self, pages: list[tuple[int, dict]], k: float) -> tuple[list[Sheet], list[tuple[int, str]]]:
        top, bottom = 62.0, self.h - 62
        self.entries = [(page["title"], 0) for _, page in self._chapters(pages)]
        sheets, wrong = [Sheet(used=top)], []

        def tall(b: Block) -> float:
            return self._draw(b, k, 0, lambda _: None, 40)[1] + (36 if b.ground else 0) + self._source(b, k)

        def fresh() -> Sheet:
            if sheets[-1].blocks:
                sheets.append(Sheet(used=top))
            return sheets[-1]

        if pages and pages[0][1]["parts"][0]["kind"] not in ("cover", "certificate"):
            sheets[-1].used += self._masthead(k)[1] + 28
        for number, page in pages:
            blocks = self._blocks(number, page)
            if page.get("source"):
                blocks[-1].p = {**blocks[-1].p, "source": page["source"]}
            for at, b in enumerate(blocks):
                if any(p["kind"] == "contents" for p in [b.p]):
                    b.p = {**b.p, "entries": self.entries}
                sheet = sheets[-1]
                if b.p["kind"] in ("cover", "certificate"):
                    sheet = fresh()
                    sheet.blocks, sheet.full = [b], True
                    b.grow = self.h - self._draw(b, k, 0, lambda _: None, 40)[1]
                    if b.grow < -1:
                        wrong.append((number, f'"{b.name}" ({b.p["kind"]}) holds too much for one page. Shorten its texts.'))
                    b.grow = max(0, b.grow)
                    continue
                if sheet.full or not at and sheet.used > top + (bottom - top) * 0.68:
                    sheet = fresh()
                while True:
                    b.above = 0 if not sheet.blocks else 32 if b.head else 22
                    b.height = tall(b)
                    end = self.h if b.part.whole else bottom
                    room = end - sheet.used - b.above
                    if b.height <= room:
                        break
                    cut = b.part.split and room > 110 and b.part.split(
                        b.p, lambda p, b=b, room=room: tall(Block(b.page, b.name, {**p, "source": None}, b.head)) <= room)
                    if cut:
                        first = Block(b.page, b.name, {**cut[0], "source": None}, b.head, above=b.above)
                        first.height = tall(first)
                        sheet.blocks.append(first)
                        sheet.used += first.above + first.height
                        b = Block(b.page, b.name, {**cut[1], "source": b.p.get("source")})
                    elif not sheet.blocks:
                        wrong.append((number, f'"{b.name}" ({b.p["kind"]}) is higher than a page. Use fewer entries or shorter texts.'))
                        break
                    sheet = fresh()
                sheet.blocks.append(b)
                if b.part.whole:
                    b.grow, sheet.full = max(0, room - b.height), True
                sheet.used += b.above + b.height
        self._fill_last(sheets, top, bottom)
        return sheets, wrong

    def _fill_last(self, sheets: list[Sheet], top: float, bottom: float) -> None:
        """The end of a report does not stand alone on its page: it takes parts of the page before it along."""
        if len(sheets) < 2 or sheets[-1].blocks[0].p["kind"] in ("cover", "certificate"):
            return
        before, last = sheets[-2:]
        ends = last.blocks[-1].part.whole
        while len(before.blocks) > 1 and not before.full and last.used - top < (bottom - top) * 0.45:
            b = before.blocks[-1]
            if before.used - b.height - b.above < top + (bottom - top) * 0.5 or last.used + b.height + 32 > bottom:
                return
            before.blocks.pop()
            before.used -= b.height + b.above
            last.blocks[0].above = 32 if last.blocks[0].head else 22
            last.used += b.height + last.blocks[0].above
            b.above = 0
            last.blocks.insert(0, b)
            if ends:
                last.blocks[-1].grow = max(0, self.h - last.used)

    def _source(self, b: Block, k: float) -> float:
        return self._canvas(1).height(b.p.get("source"), self.room, 8) + 9 if b.p.get("source") and not b.part.whole else 0

    def _masthead(self, k: float) -> tuple[Canvas, float]:
        t, c = self.theme, self._canvas(1)
        y = c.text(self.plan["title"], 0, 0, self.room, 30, tag="h1", bold=t.heavy, color=t.main, leading=1.1, title=True, name="title",
                   most=4, least=18, role="title")
        if t.contact:
            y += 8 + c.text(t.contact, 0, y + 8, self.room, 10, color=t.mute, name="theme contact")
        c.rule(0, y + 14, self.room, t.main, 2)
        return c, y + 16

    def _finish(self, sheet: Sheet, at: int, k: float, last: bool) -> str:
        out, y, blocks = [], 62.0, sheet.blocks
        first = at == 1 and blocks and blocks[0].p["kind"] not in ("cover", "certificate")
        if first:
            head, tall = self._masthead(k)
            out.append(_placed(head, self.margin, y, tall))
            y += tall + 28
        if not sheet.full:
            spare = self.h - 62 - sheet.used
            if not last or spare < 150:
                spare = _share(blocks, spare)
                more = min(14, spare / len(blocks)) if not last else 0
                for b in blocks[1:]:
                    b.above += more
        for b in blocks:
            if b.p["kind"] == "contents":
                b.p = {**b.p, "entries": self.entries}
            whole, closing = b.part.whole, b.p["kind"] == "closing"
            drawn, tall = self._draw(b, k, b.grow, lambda sentence, b=b: self.problem(b.page, sentence), 40 if not closing else 30)
            y = 0 if whole and not closing else y + b.above
            if closing:
                y = self.h - tall
            if b.ground:
                out.append(_box(self.margin, y, self.room, tall + 36, b.ground, self.theme.radius * 42,
                                self.theme.soft if b.ground == WHITE else ""))
                out.append(_placed(drawn, self.margin + 20, y + 18, tall))
                tall += 36
            else:
                out.append(_placed(drawn, 0 if whole else self.margin, y, tall))
            if b.p.get("source") and not whole:
                c = self._canvas(1, lambda sentence, b=b: self.problem(b.page, sentence))
                low = c.text(b.p["source"], 0, 0, self.room, 8, color=self.theme.mute, name="source", most=4)
                out.append(_placed(c, self.margin, y + tall + 9, low))
                tall += low + 9
            y += tall
        if not sheet.full:
            c = self._canvas(1)
            c.rule(0, 0, self.room)
            c.text(str(at), self.room - 40, 7, 40, 8.5, bold=True, color=self.theme.main, align="end")
            size = c.size_for([self.plan["title"]], self.room - 60, 8.5, 8, most=1)
            if c.height(self.plan["title"], self.room - 60, size, exact=True) < size * 2:
                c.text(self.plan["title"], 0, 7, self.room - 60, size, exact=True, color=self.theme.mute)
            out.append(_placed(c, self.margin, self.h - 42, 20, "footer"))
        return self._paper(out)

    def _paper(self, out: list[str]) -> str:
        return f'<article class="page" style="width:{self.w}pt;height:{self.h}pt">{"".join(out)}</article>'


def _share(blocks: list[Block], spare: float) -> float:
    """Lets the parts grow that can, and tells what is left."""
    for b in blocks:
        b.grow = 0.0
    if spare <= 0:
        return 0.0
    free = [b for b in blocks if b.most > 1000]
    if free:  # the cover, the closing or a picture takes all; charts beside them a little
        others = [b for b in blocks if b.most and b not in free]
        for b in others:
            b.grow = min(b.most * 0.4, spare * 0.3 / len(others))
            spare -= b.grow
        for b in free:
            b.grow = spare / len(free)
        return 0.0
    left = [b for b in blocks if b.most]
    while left and spare > 0.5:
        each = spare / sum(b.most for b in left)
        for b in list(left):
            more = min(each * b.most, b.most - b.grow)
            b.grow, spare = b.grow + more, spare - more
            if b.grow >= b.most - 0.01:
                left.remove(b)
    return max(0.0, spare)


def _texts(value: Any, name: str):
    """Each running text of a page: where it stands, its words, and how to change it."""
    entries = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for key, inner in entries:
        told = key + 1 if isinstance(key, int) else key
        where = f"{name} {told}".strip()
        if isinstance(inner, str) and key not in ("kind", "image_path", "alt"):
            yield where, inner, lambda words, key=key: value.__setitem__(key, words)
        else:
            yield from _texts(inner, where)


def _box(x: float, y: float, w: float, h: float, color: str, radius: float = 0, frame: str = "") -> str:
    line = f";border:.75pt solid #{frame}" if frame else ""
    return (f'<div class="box" style="left:{x:.2f}pt;top:{y:.2f}pt;width:{w:.2f}pt;height:{h:.2f}pt;background:#{color};'
            f'border-radius:{radius:.2f}pt{line}"></div>')


def _placed(c: Canvas, x: float, y: float, tall: float, tag: str = "div") -> str:
    return f'<{tag} style="left:{x:.2f}pt;top:{y:.2f}pt;width:{c.w:.2f}pt;height:{tall:.2f}pt">{"".join(c.out)}</{tag}>'


def document(plan: dict[str, Any], pages: list[str]) -> str:
    """The whole HTML. The policy forbids scripts and all that would be loaded; pictures lie in the page itself."""
    w, h = PAPERS[plan["paper"]]
    side = ' dir="rtl"' if plan["language"] in RIGHT_TO_LEFT else ""
    return f"""<!doctype html><html lang="{escape(plan["language"])}"{side}><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{escape(plan["title"])}</title><style>
@page{{size:{w}pt {h}pt;margin:0}}
*{{box-sizing:border-box;margin:0;padding:0}}
html{{print-color-adjust:exact;-webkit-print-color-adjust:exact}}
body{{width:{w}pt;direction:ltr}}
.page{{position:relative;overflow:hidden;break-after:page;break-inside:avoid}} .page:last-child{{break-after:auto}}
.page div,.page section,.page figure,.page header,.page footer,.page p,.page h1,.page h2,.page h3,.page ul,.page ol,.page li,.page svg,.page img,.page table{{position:absolute}}
.page [dir]>p{{position:static}}
ul,ol{{list-style:none}} .title{{letter-spacing:-.012em;text-wrap:balance}} .huge{{letter-spacing:-.035em;white-space:nowrap}}
table{{border-collapse:collapse;table-layout:fixed}} td,th{{line-height:1.3;vertical-align:middle}}
p,li,h1,h2,h3,td,th{{overflow-wrap:break-word}}
</style></head><body>{"".join(pages)}</body></html>"""


