"""An empty deck with our layouts, and with the colours and the font of the theme in its own theme part."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from lxml import etree
from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from pptx.util import Inches

from powerpoint_mcp.designer.canvas import HEIGHT, LEFT, ROOM, SLOTS, WIDTH
from powerpoint_mcp.designer.theme import Theme, is_dark


@dataclass(frozen=True)
class Layout:
    ground: str  # the names of colours of the theme, so that the mood decides them
    place: tuple[float, float, float, float]  # of the title
    sizes: tuple[int, int]  # of the title: the largest and the smallest
    numbered: bool = False
    panel: str = ""  # the ground of the title, when that stands on a panel
    low: bool = False  # the title stands on the bottom of its place, close to the text under it


_TOP = (LEFT, 0.6, ROOM, 1.1)
LAYOUTS = {  # at most 11, the layouts of the deck that python-pptx begins with
    "Light": Layout("paper", _TOP, (32, 26), True), "Dark": Layout("stage", _TOP, (32, 26)),
    "Cover split": Layout("paper", (LEFT, 2.1, 5.35, 2.35), (42, 30), low=True),
    "Cover panorama": Layout("stage", (LEFT, 1.65, 11, 1.7), (48, 34), low=True),
    "Cover plain": Layout("paper", (LEFT, 1.9, 10.6, 2.4), (64, 38)),
    "Section": Layout("divider", (LEFT, 2.75, 5.9, 2.1), (46, 30), low=True),
    "Statement": Layout("stage", (LEFT, 1.5, 9.6, 3.2), (54, 34), low=True),
    "Side": Layout("paper", (LEFT, 0.9, 3.3, 3), (32, 22), True, panel="strong"),
    "Half": Layout("paper", (LEFT, 1, 5.25, 1.7), (32, 24), low=True),
    "Photo": Layout("paper", (LEFT + 0.45, 4.2, 6.3, 1.2), (34, 24), panel="strong", low=True),
    "Closing": Layout("stage", (LEFT, 1.6, 5.6, 2.2), (38, 28), low=True),
}


def empty_deck(theme: Theme, title: str) -> Any:
    prs = Presentation()
    stretch = Inches(WIDTH) / prs.slide_width
    prs.slide_width, prs.slide_height = Inches(WIDTH), Inches(HEIGHT)
    master = prs.slide_masters[0]
    for shape in master.placeholders:
        shape.left, shape.width = int(shape.left * stretch), int(shape.width * stretch)
    _set_theme(master.part.part_related_by(RT.THEME), theme)
    for layout in list(prs.slide_layouts)[len(LAYOUTS):]:
        prs.slide_layouts.remove(layout)
    slots = {color: slot for slot, color in reversed(theme.slots().items())}
    for layout, (name, look) in zip(prs.slide_layouts, LAYOUTS.items()):
        ground = getattr(theme, look.ground)
        layout.name = name
        layout._element.set("type", "titleOnly")
        for shape in list(layout.shapes):
            shape._element.getparent().remove(shape._element)
        layout.background.fill.solid()
        layout.background.fill.fore_color.theme_color = SLOTS[slots[ground]]
        layout.shapes._spTree.append(_title(look, theme))
        if look.numbered:
            layout.shapes._spTree.append(number_shape(3, (12.08, 6.9, 0.5, 0.25)))
    prs.core_properties.title = title
    prs.core_properties.author = prs.core_properties.last_modified_by = ""
    return prs


def _set_theme(part: Any, theme: Theme) -> None:
    root = parse_xml(part.blob)
    scheme = root.find(f".//{qn('a:clrScheme')}")
    for name, color in theme.slots().items():
        slot = scheme.find(qn(f"a:{name}"))
        for old in list(slot):
            slot.remove(old)
        etree.SubElement(slot, qn("a:srgbClr")).set("val", color)
    for kind in ("majorFont", "minorFont"):
        root.find(f".//{qn(f'a:{kind}')}/{qn('a:latin')}").set(
            "typeface", kind == "majorFont" and theme.title_font or theme.font)
    part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _placed(place: tuple[float, float, float, float] | None) -> str:
    if not place:
        return "<p:spPr/>"
    x, y, w, h = map(Inches, place)
    return f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm></p:spPr>'


def _title(look: Layout, theme: Theme) -> Any:
    color = "bg1" if is_dark(getattr(theme, look.panel or look.ground)) else "tx2"
    return parse_xml(
        f'<p:sp {nsdecls("p", "a")}><p:nvSpPr><p:cNvPr id="2" name="Title"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        f'<p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>{_placed(look.place)}<p:txBody><a:bodyPr lIns="0" tIns="0" rIns="0" '
        f'bIns="0" anchor="{"b" if look.low else "t"}"><a:noAutofit/></a:bodyPr><a:lstStyle><a:lvl1pPr algn="l"><a:lnSpc>'
        f'<a:spcPct val="100000"/></a:lnSpc><a:defRPr sz="3200" b="{int(theme.heavy)}"><a:solidFill><a:schemeClr val="{color}"/>'
        "</a:solidFill></a:defRPr></a:lvl1pPr></a:lstStyle><a:p><a:r><a:rPr/><a:t>Title</a:t></a:r></a:p></p:txBody></p:sp>")


def number_shape(shape_id: int, place: tuple[float, float, float, float] | None = None) -> Any:
    """The number of the slide. On a slide it has no place of its own and takes that of the layout."""
    return parse_xml(
        f'<p:sp {nsdecls("p", "a")}><p:nvSpPr><p:cNvPr id="{shape_id}" name="Slide Number"/><p:cNvSpPr>'
        '<a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="sldNum" sz="quarter" idx="12"/></p:nvPr></p:nvSpPr>'
        f'{_placed(place)}<p:txBody><a:bodyPr lIns="0" rIns="0" anchor="ctr"/><a:lstStyle><a:lvl1pPr algn="r">'
        '<a:defRPr sz="1100"><a:solidFill><a:schemeClr val="accent6"/></a:solidFill></a:defRPr></a:lvl1pPr></a:lstStyle>'
        '<a:p><a:fld id="{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}" type="slidenum"><a:rPr lang="en-US" sz="1100"><a:solidFill><a:schemeClr val="accent6"/></a:solidFill></a:rPr><a:t>‹#›</a:t></a:fld></a:p>'
        "</p:txBody></p:sp>")
