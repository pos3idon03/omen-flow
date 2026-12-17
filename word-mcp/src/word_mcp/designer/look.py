"""The look of a document as real Word styles, so that a person can restyle the whole file from the menus of Word."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn

from word_mcp.designer.theme import WHITE, Theme

W = nsdecls("w")
MM = 72 / 25.4  # points
PAGES = {"A4": (210, 297), "Letter": (215.9, 279.4)}  # mm
SIDE, TOP, BOTTOM = 22, 27, 22  # mm, the margins
KEY = 0.42  # of the width, for the names beside a pie
BULLET, NUMBER = 91, 92  # the kinds of lists in the numbering of the file

_SLOTS = {"lt1": "background1", "dk1": "text1", "dk2": "text2", "lt2": "background2"}
_REGIONS = {"el": "el-GR", "da": "da-DK", "cs": "cs-CZ", "sv": "sv-SE", "nb": "nb-NO", "uk": "uk-UA", "sr": "sr-Latn-RS",
            "sq": "sq-AL", "et": "et-EE", "sl": "sl-SI", "ja": "ja-JP", "zh": "zh-CN", "ko": "ko-KR"}


def locale(language: str, page_size: str) -> str:
    if language == "en":
        return "en-US" if page_size == "Letter" else "en-GB"
    return _REGIONS.get(language, f"{language}-{language.upper()}")


@dataclass(frozen=True)
class Look:
    """One style. Sizes and spaces are in points."""

    size: float = 10.5
    line: float = 1.3
    bold: bool = False
    color: str = ""
    before: float = 0
    after: float = 0
    keep: bool = False
    head: bool = False  # takes the font of the titles
    align: str = "left"
    on: str = ""  # the ground, with ``pad`` around the words
    pad: float = 0
    rules: str = ""  # sides with a fine line, such as "top bottom"
    left: float = 0
    right: float = 0
    hang: float = 0
    tab: str = ""  # a stop at the right, with "dot" or "none" before it
    stop: float = 0  # where that is, when it is not the edge of the page
    level: int = 0  # in the outline of the document
    list: int = 0
    base: str = "Normal"


def looks(t: Theme, width: float) -> dict[str, Look]:
    """``width`` of the text in points."""
    formal, bold = t.mood == "formal", t.heavy
    ink = t.readable(t.dark, WHITE)
    main, mute = t.readable(t.main, WHITE), t.readable(t.mute, WHITE)
    head = {"bold": bold, "head": True, "keep": True, "color": main if t.mood == "light" else ink}
    note = {"rules": "top bottom", "pad": 9} if formal else {"on": t.pale, "pad": 12}
    claim = {"on": t.main, "pad": 18} if t.mood == "bold" else {"on": t.pale, "pad": 18} if t.mood == "light" else {
        "rules": "top bottom", "pad": 14}
    ground = note.get("on", WHITE), claim.get("on", WHITE)
    return {
        "Normal": Look(after=8, base="", color=t.readable(t.text, WHITE)),
        "Title": Look(34, 1.05, bold, ink, before=36, after=14, head=True, keep=True),
        "Subtitle": Look(14, 1.25, color=mute, after=18),
        "Heading 1": Look(22, 1.1, before=28, after=9, level=1, **{**head, **({"rules": "bottom", "pad": 4} if formal else {})}),
        "Heading 2": Look(14, 1.15, before=18, after=5, level=2, **head),
        "Heading 3": Look(11.5, 1.2, before=12, after=3, level=3, **{**head, "bold": True, "head": False, "color": main}),
        "TOC Heading": Look(22, 1.1, after=12, **head),
        "toc 1": Look(11.5, 1.2, True, ink, before=8, after=2, tab="dot"),
        "toc 2": Look(10.5, 1.2, color=mute, after=2, left=16, tab="dot"),
        "Lead": Look(13.5, 1.35, color=ink, after=12),
        "List Bullet": Look(after=5, left=17, hang=17, list=BULLET),
        "List Number": Look(after=6, left=20, hang=20, list=NUMBER),
        "Caption": Look(10.5, 1.2, True, ink, before=14, after=5, keep=True),
        "Source": Look(8, 1.25, color=mute, before=5, after=14),
        "Picture": Look(line=1.0, after=0),
        "Callout Title": Look(12, 1.25, True, t.readable(t.ink(ground[0]), ground[0]), before=18, keep=True, **note),
        "Callout": Look(10.5, 1.35, color=t.readable(t.body(ground[0]), ground[0]), before=18, after=20, **note),
        "Statement": Look(17, 1.25, bold, t.readable(WHITE if claim.get("on") == t.main else main, ground[1]), before=22, after=24,
                          head=True, **claim),
        "Quote": Look(15, 1.35, color=main, before=18, after=4, left=26, head=True, keep=True),
        "Quote By": Look(9.5, 1.2, True, mute, after=18, left=26),
        "Table Text": Look(9.5, 1.2),
        "Table Head": Look(9.5, 1.2, True, t.readable(WHITE, t.dark), keep=True),
        "Key": Look(10, 1.2, after=5, tab="none", stop=KEY * width),
        "Label": Look(9.5, 1.25, True, main, after=2, keep=True),
        "Number": Look(28, 1.0, True, ink, after=5, keep=True, head=True),
        "Card Title": Look(12, 1.2, True, ink, after=5, keep=True),
        "Card Text": Look(9.5, 1.3, after=0),
        "Address": Look(10.5, 1.3),
        "Subject": Look(13, 1.25, bold, ink, before=24, after=14, head=True, keep=True),
        "Signature": Look(10.5, 1.25, True, ink, before=40),
        "Cover Logo": Look(8.5, 1.0, color=mute, align="center", rules="top left bottom right", pad=10, left=10,
                           right=width - 62 * MM),
        "Contact": Look(9, 1.3, color=mute, align="right"),
        "Logo": Look(8.5, 1.0, color=mute, align="center"),
        "Header": Look(8, 1.0, color=mute, tab="none"),
        "Footer": Look(8, 1.0, color=mute, tab="none"),
        "Gap": Look(1, 1.0),
    }


def style_id(name: str) -> str:
    return "TOC" + name[4:] if name.startswith("toc ") else name.replace(" ", "")


class Paint:
    """Colours as Word writes them: with the name that they have in the theme of the file, where they have one."""

    def __init__(self, theme: Theme):
        self.theme, self.slots = theme, {}
        for slot, color in theme.slots().items():
            self.slots.setdefault(color, _SLOTS.get(slot, slot))

    def color(self, color: str) -> str:
        slot = self.slots.get(color)
        return f'<w:color w:val="{color}"{f' w:themeColor="{slot}"' if slot else ""}/>'

    def ground(self, color: str) -> str:
        slot = self.slots.get(color)
        return f'<w:shd w:val="clear" w:color="auto" w:fill="{color}"{f' w:themeFill="{slot}"' if slot else ""}/>'

    def words(self, color: str, on: str, size: float, bold: bool = False) -> str:
        """A colour for words that can be read on this ground."""
        return self.theme.readable(color, on, large=size >= 18 or bold and size >= 14)


def _style(name: str, s: Look, paint: Paint, width: float) -> str:
    t, sides = paint.theme, ("top", "left", "bottom", "right")
    borders = "".join(f'<w:{side} w:val="single" w:sz="4" w:space="{s.pad:g}" w:color="{s.on or t.soft}"/>'
                      for side in sides if s.on or side in s.rules)
    inset = s.pad if s.on else 0
    tab = f'<w:tabs><w:tab w:val="right"{f' w:leader="{s.tab}"' if s.tab == "dot" else ""} w:pos="{(s.stop or width) * 20:.0f}"/></w:tabs>'
    ppr = [
        "<w:keepNext/>" * s.keep, "<w:keepLines/>" * (s.keep or bool(s.on)), "<w:widowControl/>" * (not s.base),
        f'<w:numPr><w:numId w:val="{s.list}"/></w:numPr>' if s.list else "",
        f"<w:pBdr>{borders}</w:pBdr>" if borders else "", paint.ground(s.on) if s.on else "", tab if s.tab else "",
        f'<w:spacing w:before="{s.before * 20:.0f}" w:after="{s.after * 20:.0f}" w:line="{s.line * 240:.0f}" w:lineRule="auto"/>',
        f'<w:ind w:left="{(s.left + inset) * 20:.0f}" w:right="{(s.right + inset) * 20:.0f}"{f' w:hanging="{s.hang * 20:.0f}"' if s.hang else ""}/>',
        f'<w:jc w:val="{s.align}"/>', f'<w:outlineLvl w:val="{s.level - 1}"/>' if s.level else ""]
    fonts = ('<w:rFonts w:asciiTheme="majorHAnsi" w:hAnsiTheme="majorHAnsi" w:eastAsiaTheme="majorEastAsia" '
             f'w:cs="{t.title_font or t.font}"/>') if s.head else ""
    rpr = [fonts, "<w:b/><w:bCs/>" * s.bold, paint.color(s.color) if s.color else "",
           f'<w:sz w:val="{s.size * 2:.0f}"/><w:szCs w:val="{s.size * 2:.0f}"/>']
    base = f'<w:basedOn w:val="{s.base}"/>' if s.base else ""
    after = '<w:next w:val="Normal"/>' if s.keep and s.base else ""
    shown = {"Heading 1": "heading 1", "Heading 2": "heading 2", "Heading 3": "heading 3", "Caption": "caption",
             "Header": "header", "Footer": "footer"}.get(name, name)
    return (f'<w:style {W} w:type="paragraph"{"" if s.base else ' w:default="1"'} w:styleId="{style_id(name)}">'
            f'<w:name w:val="{shown}"/>{base}{after}<w:uiPriority w:val="1"/><w:qFormat/>'
            f"<w:pPr>{''.join(ppr)}</w:pPr><w:rPr>{''.join(rpr)}</w:rPr></w:style>")


def _table_style(paint: Paint) -> str:
    t = paint.theme
    ink = paint.words(t.dark, WHITE, 9.5, True)
    return f'''<w:style {W} w:type="table" w:customStyle="1" w:styleId="DesignedTable"><w:name w:val="Designed Table"/>
      <w:basedOn w:val="TableNormal"/><w:uiPriority w:val="1"/><w:qFormat/><w:tblPr><w:tblBorders>
      <w:bottom w:val="single" w:sz="8" w:space="0" w:color="{ink}"/><w:insideH w:val="single" w:sz="4" w:space="0" w:color="{t.soft}"/>
      </w:tblBorders></w:tblPr><w:tcPr><w:vAlign w:val="center"/></w:tcPr>
      <w:tblStylePr w:type="firstRow"><w:rPr><w:b/></w:rPr><w:tcPr>{paint.ground(t.dark)}</w:tcPr></w:tblStylePr>
      <w:tblStylePr w:type="lastRow"><w:rPr><w:b/></w:rPr><w:tcPr>{paint.ground(t.pale)}</w:tcPr></w:tblStylePr>
      <w:tblStylePr w:type="firstCol"><w:rPr><w:b/>{paint.color(ink)}</w:rPr></w:tblStylePr></w:style>'''


def empty_document(t: Theme, styles: dict[str, Look], width: float, title: str, language: str, page_size: str) -> Any:
    doc = Document()
    doc._body.clear_content()
    paint, spoken = Paint(t), locale(language, page_size)
    for place in (doc.part.package.rels, doc.part.rels):  # the preview of the empty template, and an old copy of its styles
        for key in [k for k, rel in place.items() if rel.reltype.endswith(("/thumbnail", "/stylesWithEffects"))]:
            del place[key]
    core = doc.core_properties
    core.title, core.language, core.comments = title, spoken, ""
    core.author = core.last_modified_by = t.contact
    section = doc.sections[0]
    size = parse_xml(f'<w:pgSz {W} w:w="{PAGES[page_size][0] * MM * 20:.0f}" w:h="{PAGES[page_size][1] * MM * 20:.0f}"/>')
    section._sectPr.replace(section._sectPr.find(qn("w:pgSz")), size)
    edges = {"top": TOP, "right": SIDE, "bottom": BOTTOM, "left": SIDE, "header": 12, "footer": 10, "gutter": 0}
    margins = section._sectPr.find(qn("w:pgMar"))
    for edge, mm in edges.items():
        margins.set(qn(f"w:{edge}"), f"{mm * MM * 20:.0f}")
    _theme_part(doc, t)
    _settings(doc, spoken)

    root = doc.styles.element
    defaults = root.find(qn("w:docDefaults")).find(qn("w:rPrDefault"))
    defaults.replace(defaults.find(qn("w:rPr")), parse_xml(
        f'<w:rPr {W}><w:rFonts w:asciiTheme="minorHAnsi" w:hAnsiTheme="minorHAnsi" w:eastAsiaTheme="minorEastAsia" w:cs="{t.font}"/>'
        f'<w:sz w:val="21"/><w:szCs w:val="21"/><w:lang w:val="{spoken}" w:eastAsia="{spoken}" w:bidi="ar-SA"/></w:rPr>'))
    ours = {style_id(name) for name in styles}
    for old in root.findall(qn("w:style")):
        link = old.find(qn("w:link"))
        if old.get(qn("w:styleId")) in ours or link is not None and link.get(qn("w:val")) in ours:
            root.remove(old)
    for name, style in styles.items():
        root.append(parse_xml(_style(name, style, paint, width)))
    root.append(parse_xml(_table_style(paint)))
    _lists(doc, paint)
    return doc


def _theme_part(doc: Any, t: Theme) -> None:
    """The colours and the fonts go into the theme of the file: Word offers them in its menus."""
    part = next(rel.target_part for rel in doc.part.rels.values() if rel.reltype.endswith("/theme"))
    xml = part.blob.decode()
    for slot, color in t.slots().items():
        xml = re.sub(rf"(<a:{slot}>).*?(</a:{slot}>)", rf'\g<1><a:srgbClr val="{color}"/>\g<2>', xml, flags=re.S)
    for kind, font in (("major", t.title_font or t.font), ("minor", t.font)):
        xml = re.sub(rf'(<a:{kind}Font>\s*<a:latin typeface=")[^"]*', rf"\g<1>{font}", xml)
    part._blob = xml.encode()


def _settings(doc: Any, spoken: str) -> None:
    """The layout rules of today's Word instead of those of 2010."""
    root = doc.settings.element
    for mode in root.iter(qn("w:compatSetting")):
        if mode.get(qn("w:name")) == "compatibilityMode":
            mode.set(qn("w:val"), "15")
    zoom = root.find(qn("w:zoom"))
    zoom.attrib.clear()
    zoom.set(qn("w:percent"), "100")
    root.find(qn("w:themeFontLang")).set(qn("w:val"), spoken)


def _lists(doc: Any, paint: Paint) -> None:
    root = doc.part.numbering_part.element
    mark = paint.color(paint.words(paint.theme.main, WHITE, 10.5))
    for number, form, words, hang in ((BULLET, "bullet", "•", 17), (NUMBER, "decimal", "%1.", 20)):
        root.insert(0, parse_xml(
            f'<w:abstractNum {W} w:abstractNumId="{number}"><w:multiLevelType w:val="singleLevel"/><w:lvl w:ilvl="0"><w:start w:val="1"/>'
            f'<w:numFmt w:val="{form}"/><w:lvlText w:val="{words}"/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="{hang * 20}" '
            f'w:hanging="{hang * 20}"/></w:pPr><w:rPr><w:b/>{mark}</w:rPr></w:lvl></w:abstractNum>'))
        root.append(parse_xml(f'<w:num {W} w:numId="{number}"><w:abstractNumId w:val="{number}"/></w:num>'))
