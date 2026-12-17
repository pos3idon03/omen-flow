"""The plan inside the .docx, so that a later request can go on from it.

It lies in a custom XML part, which Word keeps when somebody saves the file. Beside it lie marks of what the
parts hold, so that we notice when somebody changed them, and the hashes of the pictures, which are taken from the
file itself: a name in a plan that somebody sent never opens a file of the workdir.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any
from xml.sax.saxutils import escape

from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.part import Part
from docx.oxml import parse_xml
from docx.oxml.ns import qn
from docx.parts.image import ImagePart

from word_mcp.designer.pictures import PictureError, Source

_SPACE = "urn:word-mcp:plan:1"
_CHART = "http://schemas.openxmlformats.org/drawingml/2006/chart"
_LARGEST = 4_000_000


@dataclass(frozen=True)
class Stored:
    plan: dict[str, Any]
    pictures: list[dict[str, str]]  # for each part, and at the end for the theme: name and hash
    marks: dict[str, Any]  # sizes: how many things each part made; parts and page: hashes of what they hold


def put(doc: Any, plan: dict[str, Any], pictures: list[dict[str, str]], ends: list[int]) -> None:
    """``ends``: how many things the body had after each part."""
    things = _things(doc)
    made = [[held for held in things[start:end] if held] for start, end in zip([0, *ends], ends)]
    marks = {"sizes": [len(one) for one in made], "parts": [_mark(one) for one in made], "page": _page(doc)}
    words = json.dumps({"plan": plan, "pictures": pictures, "marks": marks})
    part = Part(doc.part.package.next_partname("/customXml/item%d.xml"), "application/xml",
                f'<plan xmlns="{_SPACE}">{escape(words)}</plan>'.encode(), doc.part.package)
    doc.part.relate_to(part, RT.CUSTOM_XML)


def get(doc: Any) -> Stored | None:
    """None when the file holds no plan of ours."""
    for relation in doc.part.rels.values():
        if relation.reltype != RT.CUSTOM_XML or relation.is_external or len(relation.target_part.blob) > _LARGEST:
            continue
        try:
            root = parse_xml(relation.target_part.blob)
            if root.tag != f"{{{_SPACE}}}plan":
                continue
            stored = Stored(**json.loads(root.text))
            if _is_whole(stored):
                return stored
        except (SyntaxError, ValueError, TypeError, KeyError, RecursionError):
            continue
    return None


def _is_whole(stored: Stored) -> bool:
    parts, sizes = stored.plan["parts"], stored.marks["sizes"]
    return (isinstance(parts, list) and isinstance(stored.plan["theme"], dict) and len(stored.pictures) == len(parts) + 1
            and all(isinstance(names, dict) for names in stored.pictures) and all(isinstance(size, int) for size in sizes)
            and len(sizes) == len(stored.marks["parts"]) == len(parts) and "page" in stored.marks)


def pictures_of(doc: Any, names: dict[str, str]) -> Source:
    """The pictures of a document by the names of its plan."""
    def source(name: str) -> bytes:
        # A document that moved to another conversation has names that got a second tag in front.
        wanted = next((found for known, found in names.items() if name.endswith(known)), None)
        for part in doc.part.package.iter_parts():
            if wanted and isinstance(part, ImagePart) and hashlib.sha1(part.blob).hexdigest() == wanted:
                return part.blob
        raise PictureError(f'the picture "{name}" is no longer in the file. Give the part or the theme again with a picture.')
    return source


def changed_parts(doc: Any, stored: Stored) -> str | None:
    """What somebody changed since the plan was drawn, for a sentence. None when nothing."""
    things, sizes, marks = [held for held in _things(doc) if held], stored.marks["sizes"], stored.marks
    if len(things) != sum(sizes):
        return "the number of paragraphs"
    changed, at = [], 0
    for number, size in enumerate(sizes, 1):
        if _mark(things[at:at + size]) != marks["parts"][number - 1]:
            changed.append(str(number))
        at += size
    if changed:
        return f"part {', '.join(changed)}"
    return None if _page(doc) == marks["page"] else "the page, its header or its footer"


def _mark(content: Any) -> str:
    return hashlib.sha256(json.dumps(content).encode()).hexdigest()[:16]


def _things(doc: Any) -> list[Any]:
    """What each thing of the body holds. Nothing for empty paragraphs: Word adds and drops them."""
    names = {style.get(qn("w:styleId")): style.find(qn("w:name")).get(qn("w:val")).lower()
             for style in doc.styles.element.findall(qn("w:style"))}
    found = []
    for element in doc.element.body:
        if element.tag == qn("w:sdt") and element.findall(f".//{qn('w:docPartGallery')}"):
            found.append("contents")  # Word writes them itself
        elif element.tag in (qn("w:p"), qn("w:tbl"), qn("w:sdt")):
            held = _held(element, names, doc.part)
            found.append(held if element.tag != qn("w:p") or len(held) > 1 else None)
        else:
            found.append(None)
    return found


def _page(doc: Any) -> str:
    section = doc.sections[0]
    places = (section.header, section.footer, section.first_page_header, section.first_page_footer)
    size = [round(v / 1000) for v in (section.page_width, section.page_height, section.left_margin, section.top_margin)]
    return _mark([size, len(doc.sections), [_held(place._element, {}, place.part) for place in places]])


_LOOK = {qn(f"w:{name}"): name for name in ("b", "i", "u", "strike", "color", "sz", "highlight")}
_NOTES = {qn(f"w:{name}") for name in ("commentReference", "footnoteReference", "endnoteReference")}


def _held(element: Any, names: dict[str, str], part: Any) -> list[Any]:
    """Words with their look, pictures and the numbers of charts. The numbers of pages are left out."""
    held: list[Any] = []
    inside = 0  # of the result of a field
    for item in element.iter():
        if item.tag == qn("w:p"):
            style = item.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
            align = item.find(f"{qn('w:pPr')}/{qn('w:jc')}")
            key = style.get(qn("w:val")) if style is not None else ""
            held.append(["p", names.get(key, key), align.get(qn("w:val")) if align is not None else ""])
        elif item.tag in (qn("w:tr"), qn("w:tc")):
            held.append(item.tag[-2:])
        elif item.tag == qn("w:fldChar"):
            kind = item.get(qn("w:fldCharType"))
            inside += {"separate": 1, "end": -1}.get(kind, 0)
        elif item.tag == qn("w:r") and not inside:
            properties = item.find(qn("w:rPr"))
            look = sorted([_LOOK[one.tag], one.get(qn("w:val"), "1")] for one in (properties if properties is not None else ()) if one.tag in _LOOK)
            words = "".join(one.text or "" if one.tag == qn("w:t") else "\n" if one.tag == qn("w:br") else "\t" if one.tag == qn("w:tab") else ""
                            for one in item)
            if words and held and held[-1][0] == "r" and held[-1][1] == look:
                held[-1][2] += words  # Word cuts and joins runs as it likes
            elif words:
                held.append(["r", look, words])
        elif item.tag in _NOTES:
            held.append("note")
        elif item.tag == qn("wp:extent"):
            held.append([round(int(item.get(side)) / 10000) for side in ("cx", "cy")])
        elif item.tag == qn("a:blip"):
            held.append(hashlib.sha1(part.related_parts[item.get(qn("r:embed"))].blob).hexdigest())
        elif item.tag == f"{{{_CHART}}}chart":
            root = parse_xml(part.related_parts[item.get(qn("r:id"))].blob)
            held.append([_number(value.text) for value in root.iter(f"{{{_CHART}}}v")])
    return held


def _number(text: str | None) -> Any:
    try:
        return round(float(text or ""), 6)
    except ValueError:
        return text
