"""Writes a document from top to bottom: paragraphs, tables, pictures and fields. It keeps count of the pages.

All texts of a plan go through ``escape`` into plain runs, so that none of them can become a field, a link or XML.
"""

from __future__ import annotations

import hashlib
import io
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.text.paragraph import Paragraph

from word_mcp.designer import fitting
from word_mcp.designer.flow import Flow
from word_mcp.designer.look import BOTTOM, MM, PAGES, SIDE, TOP, W, Look, Paint, empty_document, looks, style_id
from word_mcp.designer.pictures import Picture, PictureError, check
from word_mcp.designer.theme import WHITE, Theme

ALL = nsdecls("w", "wp", "a", "pic", "r")
EMU = 12700  # in a point
_LINES = {"calibri": 1.22, "cambria": 1.17, "verdana": 1.22, "tahoma": 1.21, "segoe ui": 1.33, "aptos": 1.28}  # 1.15 for Arial
_CHART = "http://schemas.openxmlformats.org/drawingml/2006/chart"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_BLOCKS = ("Callout Title", "Callout", "Statement")  # paragraphs with a ground and lines of their own
_MARKED = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", re.S)
_GLUE = re.compile(r"(?<![\d.,/-])(\d{1,2}) (?=[^\W\d_]{2,})|(΄|\bN\.|\bΝ\.|\bNo\.) (?=\S)")  # 9 May, Γ΄ τρίμηνο, Ν. 5100
# "Page 2 of 8" in the language of the document; others get "2 / 8".
_PAGE = {
    "en": ("Page", "of"), "el": ("Σελίδα", "από"), "de": ("Seite", "von"), "fr": ("Page", "sur"), "es": ("Página", "de"),
    "it": ("Pagina", "di"), "pt": ("Página", "de"), "nl": ("Pagina", "van"), "ro": ("Pagina", "din"), "da": ("Side", "af"),
    "nb": ("Side", "av"), "sv": ("Sida", "av"), "pl": ("Strona", "z"), "cs": ("Strana", "z"), "bg": ("Страница", "от"),
    "ru": ("Страница", "из"), "hr": ("Stranica", "od"), "fi": ("Sivu", "/"), "tr": ("Sayfa", "/"), "hu": ("Oldal", "/"),
    "uk": ("Сторінка", "з"), "sr": ("Strana", "od"), "sq": ("Faqja", "nga"),
}


@dataclass(frozen=True)
class Line:
    """A paragraph inside a cell. What is left out comes from its style."""

    style: str
    text: str = ""
    color: str = ""
    size: float = 0
    align: str = ""
    before: float | None = None
    after: float | None = None
    marker: int = 0  # the number of its list
    drawing: str = ""  # XML that stands before the text
    tall: float = 0  # the height of the drawing
    xml: str = ""  # more runs, after the text


@dataclass(frozen=True)
class Cell:
    lines: list[Line]
    on: str = WHITE
    edges: dict[str, str] = field(default_factory=dict)  # side: colour of a line there
    valign: str = "top"


def run(text: str, properties: str = "") -> str:
    """Plain words, with their line breaks."""
    inner = "<w:br/>".join(f'<w:t xml:space="preserve">{escape(line)}</w:t>' for line in text.split("\n"))
    return f"<w:r>{f'<w:rPr>{properties}</w:rPr>' if properties else ''}{inner}</w:r>"


def glued(text: str) -> str:
    """A day stays on one line with its month."""
    return _GLUE.sub(lambda found: f"{found[1] or found[2]}\u00a0", text)


def field_code(code: str, shown: str) -> str:
    """Only for codes of this program, never for words of a plan."""
    def char(kind: str) -> str:
        return f'<w:r><w:fldChar w:fldCharType="{kind}"/></w:r>'
    return (f'{char("begin")}<w:r><w:instrText xml:space="preserve"> {code} </w:instrText></w:r>{char("separate")}'
            f"<w:r><w:t>{shown}</w:t></w:r>{char('end')}")


class Writer:
    def __init__(self, theme: Theme, language: str, title: str, page_size: str, heads: list[tuple[str, int]], strict: bool,
                 pictures: Callable[[str], bytes], report: Callable[[str], None]):
        wide, high = PAGES[page_size]
        self.theme, self.language, self.title, self.heads = theme, language, title, heads
        self.page_w, self.page_h, self.side = wide * MM, high * MM, SIDE * MM
        self.width = (wide - 2 * SIDE) * MM
        self.styles = looks(theme, self.width)
        self.paint = Paint(theme)
        self.doc = empty_document(theme, self.styles, self.width, title, language, page_size)
        self.flow = Flow((high - TOP - BOTTOM) * MM, strict)
        self.pictures, self.report = pictures, report
        self.used: dict[str, str] = {}  # the pictures of this part: name and hash of what lies in the file
        self.ends: list[int] = []  # how many things the body had after each part, for the marks of the plan
        self.head = 0  # how many headings there are so far
        self._break = False  # the next thing begins a page
        self._after_table = self._after_block = False
        self._drawings = 0

    # -- measures -----------------------------------------------------------------------------------------------------

    def font(self, style: Look) -> str:
        return style.head and self.theme.title_font or self.theme.font

    def rows(self, text: str, style: Look, width: float, size: float = 0) -> int:
        """How many lines these words take. A word wider than its place is broken."""
        font, size, room = self.font(style), size or style.size, (width - style.left - (2 * style.pad if style.on else 0)) / 72
        count, bold = 0, style.bold or bool(_MARKED.fullmatch(text))
        for words in _MARKED.sub(r"\1", text).split("\n"):
            lines = fitting.lines(words, size, room / 0.97, font, bold)  # without the margin that slides need
            count += lines if lines < 999 else int(fitting.width(words, size, font, bold) / max(room, 0.1) * 1.15) + 1
        return count

    def tied(self, text: str, name: str, width: float, size: float = 0) -> str:
        """Titles and labels do not end with one short word alone on its line."""
        style = self.styles[name]
        if not style.head and name not in ("Subtitle", "Label", "Card Title") or "**" in text or "\n" in text:
            return text
        return fitting.joined(text, size or style.size, (width - 2 * (style.pad if style.on else 0)) / 72, self.font(style), style.bold)

    def row_height(self, style: Look, size: float = 0) -> float:
        return (size or style.size) * style.line * _LINES.get(self.font(style).lower(), 1.15)

    def line_height(self, line: Line, width: float) -> float:
        style = self.styles[line.style]
        tall = self.rows(line.text, style, width, line.size) * self.row_height(style, line.size) if line.text else 0
        return max(tall, line.tall) + (style.before if line.before is None else line.before) + (
            style.after if line.after is None else line.after)

    def fitted(self, texts: list[str], style: str, width: float, least: float) -> float:
        """The size at which all these short texts stand on one line, at most that of the style."""
        look = self.styles[style]
        size = look.size
        while size > least and max(fitting.width(t, size, self.font(look), look.bold) for t in texts) * 72 > width * 0.97:
            size -= 1
        return size

    def splits(self, text: str, style: str, width: float, size: float = 0) -> bool:
        """Whether a word is wider than its place, so that Word would go on with the rest of it on the next line."""
        look = self.styles[style]
        return any(fitting.lines(part, size or look.size, width / 72, self.font(look), look.bold or "**" in text) >= 999
                   for part in _MARKED.sub(r"\1", glued(text)).split("\n"))

    def unbroken(self, lines: list[Line], width: float) -> dict[str, float] | None:
        """For each style the size, down to four fifths, at which no word of these lines is split. None when there is none."""
        found = {}
        for name in {line.style for line in lines}:
            texts, size = [line.text for line in lines if line.style == name], max(line.size or self.styles[name].size for line in lines if line.style == name)
            least = max(8, size * 0.8)
            while any(self.splits(text, name, width, size) for text in texts):
                size -= 0.5
                if size < least:
                    return None
            found[name] = size
        return found

    # -- paragraphs ---------------------------------------------------------------------------------------------------

    def runs(self, text: str, color: str = "", size: float = 0) -> str:
        """The words; **bold** is the one mark that is known."""
        look = (self.paint.color(color) if color else "") + (f'<w:sz w:val="{size * 2:.0f}"/><w:szCs w:val="{size * 2:.0f}"/>' if size else "")
        return "".join(run(bit, "<w:b/><w:bCs/>" * (i % 2) + look) for i, bit in enumerate(_MARKED.split(text)) if bit)

    def _paragraph(self, style: str, inner: str, *, keep: bool | None = None, start: bool = False, marker: int = 0,
                   before: float | None = None, after: float | None = None, align: str = "") -> str:
        space = "".join(f' w:{name}="{value * 20:.0f}"' for name, value in (("before", before), ("after", after)) if value is not None)
        ppr = "".join([
            f'<w:pStyle w:val="{style_id(style)}"/>', "" if keep is None else f'<w:keepNext w:val="{int(keep)}"/>',
            "<w:pageBreakBefore/>" * start, f'<w:numPr><w:ilvl w:val="0"/><w:numId w:val="{marker}"/></w:numPr>' if marker else "",
            f"<w:spacing{space}/>" if space else "", f'<w:jc w:val="{align}"/>' if align else ""])
        return f"<w:p><w:pPr>{ppr}</w:pPr>{inner}</w:p>"

    def write(self, style: str, text: str, *, color: str = "", size: float = 0, keep: bool | None = None, marker: int = 0,
              before: float | None = None, after: float | None = None, inner: str = "", tall: float = 0, head: bool = False,
              low: float = 0) -> Any:
        """A paragraph of the body. ``inner`` is XML that stands before the words, ``tall`` its height."""
        look = self.styles[style]
        text = self.tied(glued(text), style, self.width - 2 * look.left, size)
        if before is None and self._after_block and style in _BLOCKS:  # Word joins the grounds of two of them
            self._body(self._paragraph("Gap", "", keep=True))
            self.flow.add([1.2], keep=True)
            before = 0
        if before is None and self._after_table and not look.before:
            before = 16
        before = look.before if before is None else before
        element = self._body(self._paragraph(style, inner + self.runs(text, color, size), keep=keep, marker=marker,
                                             before=before if before != look.before else None, after=after))
        self._after_block = style in _BLOCKS
        row = self.row_height(look, size)
        count = self.rows(text, look, self.width, size) if text else 0
        held = look.keep if keep is None else keep
        extra = (look.pad + 0.5) * (2 if look.on else len(look.rules.split()))
        if style == "Callout Title" or style == "Callout" and not before:  # the two share one ground
            extra /= 2
        if tall or count < 4 or held or look.on:
            heights = [max(tall, count * row) + extra]
        else:
            heights = [2 * row, *[row] * (count - 4), 2 * row]
        self.flow.add(heights, before, look.after if after is None else after, keep=held, first=element,
                      head=self.head if head else None, low=low)
        return element

    def _body(self, xml: str) -> Any:
        element = parse_xml(xml.replace("<w:p>", f"<w:p {ALL}>", 1) if xml.startswith("<w:p>") else xml)
        self.doc.element.body.insert_element_before(element, "w:sectPr")
        if self._break and element.tag == qn("w:p"):
            self._page_before(element)
            self._break = False
        self._after_table = self._after_block = False
        return element

    @staticmethod
    def _page_before(element: Any) -> None:
        Paragraph(element, None).paragraph_format.page_break_before = True

    def new_page(self) -> None:
        if not self._break:
            self.flow.new_page()
        self._break = True

    def hold_last(self) -> None:
        """What was written last stays with what follows, such as a closing sentence with a signature."""
        last = self.doc.element.body[-2] if len(self.doc.element.body) > 1 else None
        if last is not None and last.tag == qn("w:p"):
            Paragraph(last, None).paragraph_format.keep_with_next = True

    def a_list(self, base: int) -> int:
        """A new list of this kind, which counts from one."""
        root = self.doc.part.numbering_part.element
        number = max(int(num.get(qn("w:numId"))) for num in root.findall(qn("w:num"))) + 1
        root.append(parse_xml(f'<w:num {W} w:numId="{number}"><w:abstractNumId w:val="{base}"/><w:lvlOverride w:ilvl="0">'
                              '<w:startOverride w:val="1"/></w:lvlOverride></w:num>'))
        return number

    def bookmark(self, element: Any) -> None:
        """The place of a heading, for the contents."""
        name = f"_Toc{1000 + self.head}"
        element[0].addnext(parse_xml(f'<w:bookmarkStart {W} w:id="{self.head}" w:name="{name}"/>'))
        element.append(parse_xml(f'<w:bookmarkEnd {W} w:id="{self.head}"/>'))

    def contents(self, title: str) -> None:
        """A real field of Word with its lines already in it. Their numbers come at the end, from the count of the pages."""
        heading = self.write("TOC Heading", title)
        found = [(number, text, level) for number, (text, level) in enumerate(self.heads, 1) if level < 3]
        rows = []
        for i, (number, text, level) in enumerate(found):
            style, mark = self.styles[f"toc {level}"], f"_Toc{1000 + number}"
            start = ('<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> TOC \\o "1-2" \\h \\z \\u '
                     '</w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r>') if i == 0 else ""
            end = '<w:r><w:fldChar w:fldCharType="end"/></w:r>' if i == len(found) - 1 else ""
            link = (f'<w:hyperlink w:anchor="{mark}" w:history="1">{run(text)}<w:r><w:tab/></w:r>'
                    f"{field_code(f'PAGEREF {mark} \\h', '1')}</w:hyperlink>")
            rows.append(self._paragraph(f"toc {level}", start + link + end))
            self.flow.add([self.rows(text, style, self.width - 24) * self.row_height(style)], style.before, style.after)
        block = parse_xml(
            f'<w:sdt {ALL}><w:sdtPr><w:docPartObj><w:docPartGallery w:val="Table of Contents"/><w:docPartUnique/></w:docPartObj></w:sdtPr>'
            f"<w:sdtContent>{''.join(rows)}</w:sdtContent></w:sdt>")
        heading.addnext(block)
        block.find(qn("w:sdtContent")).insert(0, heading)

    # -- tables -------------------------------------------------------------------------------------------------------

    def _cell(self, cell: Cell, width: float, pads: tuple[float, float, float, float], keep: bool, styled: bool) -> str:
        left, top, right, bottom = pads
        room = width - left - right
        edges = "".join(f'<w:{side} w:val="single" w:sz="6" w:space="0" w:color="{cell.edges[side]}"/>'
                        for side in ("top", "left", "bottom", "right") if side in cell.edges)
        properties = "".join([
            f'<w:tcW w:w="{width * 20:.0f}" w:type="dxa"/>', f"<w:tcBorders>{edges}</w:tcBorders>" if edges else "",
            self.paint.ground(cell.on) if cell.on != WHITE else "",
            f'<w:tcMar><w:top w:w="{top * 20:.0f}" w:type="dxa"/><w:left w:w="{left * 20:.0f}" w:type="dxa"/>'
            f'<w:bottom w:w="{bottom * 20:.0f}" w:type="dxa"/><w:right w:w="{right * 20:.0f}" w:type="dxa"/></w:tcMar>',
            "" if styled else f'<w:vAlign w:val="{cell.valign}"/>'])
        lines = "".join(self._paragraph(
            line.style, line.drawing + self.runs(self.tied(glued(line.text), line.style, room, line.size), line.color, line.size) + line.xml, keep=keep, marker=line.marker,
            before=line.before, after=line.after, align=line.align) for line in cell.lines)
        return f"<w:tc><w:tcPr>{properties}</w:tcPr>{lines}</w:tc>"

    def table(self, rows: list[list[Cell]], widths: list[float], *, pads: list[tuple[float, float, float, float]], style: str = "",
              heads: int = 0, total: bool = False, least: tuple[float, ...] = (), keep: bool = False, alt: str = "",
              lines: str = "", into: Any = None) -> float:
        """Rows that never break over a page. ``pads``: left, top, right, bottom inside the cells of each column.
        ``least``: the height of each row. ``into`` is another place than the body, which the count of the pages leaves out."""
        edges = [round(sum(widths[:i])) for i in range(len(widths))] + [sum(widths)]  # whole points leave no gaps between grounds
        widths = [end - start for start, end in zip(edges, edges[1:])]
        # Word gives all cells of a row the largest space above and the largest below.
        above, below = max(pad[1] for pad in pads), max(pad[3] for pad in pads)
        heights = [max([low, *(sum(self.line_height(line, w - pad[0] - pad[2]) for line in cell.lines) + above + below
                               for cell, w, pad in zip(row, widths, pads))])
                   + (0.5 if style else 0.7 * max(len(cell.edges.keys() & {"top", "bottom"}) for cell in row))
                   for row, low in zip(rows, least or (0,) * len(rows))]
        together = into is None and sum(heights) < self.flow.room * 0.45
        last = len(rows) - 1
        xml = []
        for i, row in enumerate(rows):
            held = (keep or i < last) if together else i < max(heads, 1) + 1 or i == last - 1 or keep and i == last
            cells = "".join(self._cell(cell, w, pad, held, bool(style)) for cell, w, pad in zip(row, widths, pads))
            tall = f'<w:trHeight w:val="{least[i] * 20:.0f}" w:hRule="atLeast"/>' if least else ""
            xml.append(f"<w:tr><w:trPr><w:cantSplit/>{tall}{'<w:tblHeader/>' if i < heads else ''}</w:trPr>{cells}</w:tr>")
        look = {"firstRow": int(heads > 0), "lastRow": int(total), "firstColumn": int(bool(style)), "lastColumn": 0, "noHBand": 1,
                "noVBand": 1}
        grid = "".join(f'<w:gridCol w:w="{w * 20:.0f}"/>' for w in widths)
        flags = "".join(f' w:{name}="{value}"' for name, value in look.items())
        table = parse_xml(
            f'<w:tbl {ALL}><w:tblPr>{f'<w:tblStyle w:val="{style}"/>' if style else ""}<w:tblW w:w="{sum(widths) * 20:.0f}" w:type="dxa"/>'
            f'{f"<w:tblBorders>{lines}</w:tblBorders>" if lines else ""}<w:tblLayout w:type="fixed"/>'
            f'<w:tblCellMar><w:left w:w="0" w:type="dxa"/><w:right w:w="0" w:type="dxa"/></w:tblCellMar>'
            f'<w:tblLook w:val="0000"{flags}/>{f"<w:tblDescription w:val={quoteattr(alt)}/>" if alt else ""}</w:tblPr>'
            f"<w:tblGrid>{grid}</w:tblGrid>{''.join(xml)}</w:tbl>")
        if into is not None:
            into.append(table)
            return sum(heights)
        if self._after_table or self._break:  # Word joins two tables, and a table cannot begin a page by itself
            first = self._body(self._paragraph("Gap", "", keep=True, before=12))
            self.flow.add([1.2], 12, 0, keep=True, first=first)
        self.doc.element.body.insert_element_before(table, "w:sectPr")
        if together:
            self.flow.add([sum(heights)], keep=keep)
        else:
            top, end = max(heads, 1) + 1, len(heights) - 2
            groups = [sum(heights[:top]), *heights[top:end], sum(heights[max(end, top):])] if len(heights) > top else [sum(heights)]
            self.flow.add(groups, keep=keep, repeated=sum(heights[:heads]))
        self._after_table, self._after_block = True, False
        return sum(heights)

    # -- pictures -----------------------------------------------------------------------------------------------------

    def load(self, name: str) -> Picture | None:
        """The checked file. A problem with it is reported."""
        try:
            found = check(self.pictures(name), name)
        except PictureError as exc:
            return self.report(str(exc))
        self.used[name] = hashlib.sha1(found.blob).hexdigest()
        return found

    def picture(self, name: str, alt: str, w: float, h: float, part: Any = None, upscale: bool = False) -> tuple[str, float]:
        """A whole picture at most this large, as XML, and its height. Nothing when there is a problem with it."""
        found = self.load(name)
        if not found:
            return "", 0
        share = min(w / found.width, h / found.height, 99 if upscale else 0.75)  # not larger than on a screen
        return self.inline(found.blob, alt, found.width * share, found.height * share, part), found.height * share

    def _image(self, blob: bytes, w: float, h: float, part: Any, crop: str = "") -> str:
        rid, _ = (part or self.doc.part).get_or_add_image(io.BytesIO(blob))
        return (f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
                f'<pic:nvPicPr><pic:cNvPr id="0" name="Picture"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="{rid}"/>'
                f'{crop}<a:stretch><a:fillRect/></a:stretch></pic:blipFill><pic:spPr><a:xfrm><a:off x="0" y="0"/>'
                f'<a:ext cx="{w * EMU:.0f}" cy="{h * EMU:.0f}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
                "</pic:pic></a:graphicData></a:graphic>")

    def _named(self, alt: str) -> str:
        """``alt`` is empty for what only decorates."""
        self._drawings += 1
        number = self._drawings
        if alt:
            return f'<wp:docPr id="{number}" name="Picture {number}" descr={quoteattr(alt)}/>'
        return (f'<wp:docPr id="{number}" name="Decoration {number}"><a:extLst><a:ext uri="{{C183D7F6-B498-43B3-948B-1728B52AA6E4}}">'
                '<adec:decorative xmlns:adec="http://schemas.microsoft.com/office/drawing/2017/decorative" val="1"/>'
                "</a:ext></a:extLst></wp:docPr>")

    def inline(self, blob: bytes, alt: str, w: float, h: float, part: Any = None) -> str:
        return (f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{w * EMU:.0f}" cy="{h * EMU:.0f}"/>'
                f"{self._named(alt)}<wp:cNvGraphicFramePr/>{self._image(blob, w, h, part)}</wp:inline></w:drawing></w:r>")

    def behind(self, blob: bytes, alt: str, h: float, size: tuple[int, int]) -> str:
        """A picture as wide as the page, at its foot and ``h`` high. What stands out is cut off."""
        w, wide, place = self.page_w, size[0] / size[1], self.page_w / h
        cut = (1 - place / wide if wide > place else 1 - wide / place) / 2 * 100000
        crop = f'<a:srcRect l="{cut:.0f}" r="{cut:.0f}"/>' if wide > place else f'<a:srcRect t="{cut:.0f}" b="{cut:.0f}"/>'
        return (f'<w:r><w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="1" behindDoc="1" '
                f'locked="0" layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="page">'
                f'<wp:posOffset>0</wp:posOffset></wp:positionH><wp:positionV relativeFrom="page"><wp:posOffset>'
                f'{(self.page_h - h) * EMU:.0f}</wp:posOffset></wp:positionV><wp:extent cx="{w * EMU:.0f}" cy="{h * EMU:.0f}"/>'
                f'<wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/>{self._named(alt)}<wp:cNvGraphicFramePr/>'
                f"{self._image(blob, w, h, None, crop)}</wp:anchor></w:drawing></w:r>")

    def chart(self, xml: Callable[[str], str], book: bytes, alt: str, w: float, h: float) -> str:
        """A chart of Word with its numbers in a workbook inside. ``xml`` gets the name of the link to that."""
        package = self.doc.part.package
        number = 1 + sum(part.partname.startswith("/word/charts/") for part in package.iter_parts())
        part = Part(PackURI(f"/word/charts/chart{number}.xml"),
                    "application/vnd.openxmlformats-officedocument.drawingml.chart+xml", b"", package)
        data = Part(PackURI(f"/word/embeddings/chart{number}.xlsx"),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", book, package)
        part._blob = xml(part.relate_to(data, f"{_REL}/package")).encode()
        link = self.doc.part.relate_to(part, f"{_REL}/chart")
        return (f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{w * EMU:.0f}" cy="{h * EMU:.0f}"/>'
                f'{self._named(alt)}<wp:cNvGraphicFramePr/><a:graphic><a:graphicData uri="{_CHART}">'
                f'<c:chart xmlns:c="{_CHART}" r:id="{link}"/></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>')

    # -- what stands on every page ------------------------------------------------------------------------------------

    def running(self, first: str) -> None:
        """``first`` is the kind of the first page: a cover has nothing there, a letter only its sender."""
        section = self.doc.sections[0]
        section.different_first_page_header_footer = True
        left, pages = self.theme.contact, max(1, self.flow.page)
        page, of = _PAGE.get(self.language, ("", "/"))

        def foot(number: int) -> str:
            return self.runs(left) + f"<w:r><w:tab/></w:r>{run(f'{page} '.lstrip())}{field_code('PAGE', str(number))}" \
                                     f"{run(f' {of} ')}{field_code('NUMPAGES', str(pages))}"
        self._fill(section.header, "Header", self.runs(self.title))
        self._fill(section.footer, "Footer", foot(2))
        self._fill(section.first_page_footer, "Footer", "" if first == "cover" or first == "letter_head" and pages == 1 else foot(1))
        if first == "cover":
            self._fill(section.first_page_header, "Header", "")

    def sender(self, logo: Cell, lines: Cell, rule: str) -> None:
        """The head of the first page: the logo at the left, and who writes at the right. A fine line closes it."""
        header = self.doc.sections[0].first_page_header._element
        empty, none = header[0], (0, 0, 0, 0)
        tall = self.table([[logo, Cell([Line("Gap")]), lines]], [52 * MM, 8 * MM, self.width - 60 * MM],
                          pads=[(6, 0, 6, 0) if logo.edges else none, none, none], into=header)
        header.append(empty)
        empty.getparent().replace(empty, parse_xml(
            f'<w:p {W}><w:pPr><w:pStyle w:val="Gap"/><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="8" w:color="{rule}"/></w:pBdr>'
            "</w:pPr></w:p>"))
        self.flow.add([max(0.0, (12 - TOP) * MM + tall + 18)])
        self.flow.add([0], 0, 0)

    def _fill(self, place: Any, style: str, inner: str) -> None:
        old = place.paragraphs[0]._p
        old.getparent().replace(old, parse_xml(self._paragraph(style, inner).replace("<w:p>", f"<w:p {ALL}>", 1)))

    # -- the end ------------------------------------------------------------------------------------------------------

    def finish(self) -> None:
        """Ends the last page, sets the new pages that the count asked for, and writes the numbers of the contents."""
        if self._after_table:
            self._body(self._paragraph("Gap", "", before=0))
        self.flow.add([0])
        for element in self.flow.breaks:
            self._page_before(element)
        for link in self.doc.element.body.iter(qn("w:hyperlink")):
            number = int(link.get(qn("w:anchor")).removeprefix("_Toc")) - 1000
            link.findall(f".//{qn('w:t')}")[-1].text = str(self.flow.pages.get(number, 1))

