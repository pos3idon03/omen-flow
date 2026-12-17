"""The plan inside the .pptx, so that a later request can go on from it.

It lies in a custom XML part, which PowerPoint keeps when somebody saves the file. Beside it lie marks of what the
slides held, so that we notice when somebody changed them, and the hashes of the pictures, which are taken from the
file itself: a name in a plan that somebody sent never opens a file of the workdir.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any
from xml.sax.saxutils import escape

from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.opc.package import Part
from pptx.opc.packuri import PackURI
from pptx.oxml import parse_xml
from pptx.parts.image import ImagePart

from powerpoint_mcp.designer.pictures import PictureError, Source

_SPACE = "urn:powerpoint-mcp:plan:1"
_LARGEST = 4_000_000


@dataclass(frozen=True)
class Stored:
    plan: dict[str, Any]
    pictures: list[dict[str, str]]  # for each slide, and at the end for the theme: name and hash
    marks: list[str]


def put(prs: Any, plan: dict[str, Any], pictures: list[dict[str, str]]) -> None:
    words = json.dumps({"plan": plan, "pictures": pictures, "marks": _marks(prs)})
    part = Part(PackURI("/customXml/item1.xml"), "application/xml", prs.part.package,
                f'<plan xmlns="{_SPACE}">{escape(words)}</plan>'.encode())
    prs.part.relate_to(part, RT.CUSTOM_XML)


def get(prs: Any) -> Stored | None:
    """None when the file holds no plan of ours."""
    for relation in prs.part.rels.values():
        if relation.reltype != RT.CUSTOM_XML or relation.is_external or len(relation.target_part.blob) > _LARGEST:
            continue
        try:
            root = parse_xml(relation.target_part.blob)
            if root.tag != f"{{{_SPACE}}}plan":
                continue
            stored = Stored(**json.loads(root.text))
            slides = stored.plan["slides"]
            if isinstance(slides, list) and len(stored.pictures) == len(slides) + 1 and all(
                    isinstance(names, dict) for names in stored.pictures) and isinstance(stored.marks, list):
                return stored
        except (SyntaxError, ValueError, TypeError, KeyError, RecursionError):
            continue
    return None


def pictures_of(prs: Any, names: dict[str, str]) -> Source:
    """The pictures of a deck by the names of its plan."""
    def source(name: str) -> bytes:
        # A deck that moved to another conversation has names that got a second tag in front.
        wanted = next((found for known, found in names.items() if name.endswith(known)), None)
        for part in prs.part.package.iter_parts():
            if wanted and isinstance(part, ImagePart) and hashlib.sha1(part.blob).hexdigest() == wanted:
                return part.blob
        raise PictureError(f'the picture "{name}" is no longer in the file. Give the slide or the theme again with a picture.')
    return source


def changed_slides(prs: Any, stored: Stored) -> str | None:
    """What somebody changed since the plan was drawn, for a sentence. None when nothing."""
    now = _marks(prs)
    if len(now) != len(stored.marks):
        return "the number of slides"
    changed = [str(number) for number, (a, b) in enumerate(zip(now, stored.marks), 1) if a != b]
    return f"slide {', '.join(changed)}" if changed else None


def _marks(prs: Any) -> list[str]:
    return [hashlib.sha256(json.dumps(_content(slide)).encode()).hexdigest()[:16] for slide in prs.slides]


def _content(slide: Any) -> list[Any]:
    notes = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
    return [notes.text if notes else "", *(_held(shape) for shape in slide.shapes)]


def _held(shape: Any) -> list[Any]:
    if shape.is_placeholder and shape.placeholder_format.idx == 12:
        return []  # the number of the slide, which PowerPoint writes itself
    held = [shape.left, shape.top, shape.width]
    if shape.has_text_frame:
        held.append(shape.text_frame.text)
    elif getattr(shape, "has_table", False) and shape.has_table:
        held.append([[cell.text for cell in row.cells] for row in shape.table.rows])
    elif getattr(shape, "has_chart", False) and shape.has_chart:
        held.append([[list(plot.categories), [[s.name, list(s.values)] for s in plot.series]] for plot in shape.chart.plots])
    elif hasattr(shape, "image"):
        held.append(hashlib.sha1(shape.image.blob).hexdigest())
    return held
