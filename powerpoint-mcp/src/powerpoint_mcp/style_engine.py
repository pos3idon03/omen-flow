"""Low-level OOXML styling primitives for professional PowerPoint output.

These functions manipulate the underlying XML of python-pptx objects to apply
visual effects that are not natively exposed by the python-pptx API: shadows,
gradients, line spacing, paragraph spacing, bullet indentation, text margins,
rounded corners, and shape transparency.
"""

from __future__ import annotations

import math

from lxml import etree
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt


def _ensure_spPr(shape) -> etree._Element:
    """Return the shape's ``<a:spPr>`` element, creating it if missing."""
    sp = shape._element
    spPr = sp.find(qn("p:spPr"))
    if spPr is None:
        spPr = sp.find(qn("a:spPr"))
    if spPr is None:
        spPr = sp.makeelement(qn("p:spPr"), {})
        sp.append(spPr)
    return spPr


# ---------------------------------------------------------------------------
# Shadow
# ---------------------------------------------------------------------------

def apply_shadow(
    shape,
    *,
    color: str = "000000",
    blur_pt: float = 4.0,
    offset_pt: float = 3.0,
    angle_deg: float = 315,
    alpha_pct: int = 40,
) -> None:
    """Apply an outer drop shadow to *shape* via ``a:effectLst > a:outerShdw``.

    Args:
        color: Shadow color as a 6-char hex string (no ``#``).
        blur_pt: Blur radius in points.
        offset_pt: Shadow offset distance in points.
        angle_deg: Shadow direction in degrees (0 = right, 90 = down).
        alpha_pct: Shadow opacity 0-100.
    """
    spPr = _ensure_spPr(shape)

    old = spPr.find(qn("a:effectLst"))
    if old is not None:
        spPr.remove(old)

    effect_lst = spPr.makeelement(qn("a:effectLst"), {})

    angle_60k = int(angle_deg * 60000)
    dist_emu = int(Pt(offset_pt))
    blur_emu = int(Pt(blur_pt))

    outer_shdw = effect_lst.makeelement(qn("a:outerShdw"), {
        "blurRad": str(blur_emu),
        "dist": str(dist_emu),
        "dir": str(angle_60k),
        "rotWithShape": "0",
    })

    srgb = outer_shdw.makeelement(qn("a:srgbClr"), {"val": color.lstrip("#")})
    alpha_val = max(0, min(100000, alpha_pct * 1000))
    alpha_el = srgb.makeelement(qn("a:alpha"), {"val": str(alpha_val)})
    srgb.append(alpha_el)
    outer_shdw.append(srgb)

    effect_lst.append(outer_shdw)
    spPr.append(effect_lst)


# ---------------------------------------------------------------------------
# Gradient fill
# ---------------------------------------------------------------------------

def apply_gradient_fill(
    shape,
    colors: list[str] | tuple[str, str],
    *,
    angle_deg: float = 270,
) -> None:
    """Replace the shape/background fill with a linear gradient.

    Works on shapes that have a ``<a:spPr>`` (including slide backgrounds
    passed as ``slide.background``).

    Args:
        colors: Two or more hex color strings forming the gradient stops.
        angle_deg: Gradient direction in degrees (270 = top-to-bottom).
    """
    spPr = _ensure_spPr(shape)

    for tag in ("a:solidFill", "a:gradFill", "a:noFill", "a:pattFill"):
        old = spPr.find(qn(tag))
        if old is not None:
            spPr.remove(old)

    grad_fill = spPr.makeelement(qn("a:gradFill"), {"rotWithShape": "1"})
    gs_lst = grad_fill.makeelement(qn("a:gsLst"), {})

    n = len(colors)
    for i, hex_color in enumerate(colors):
        pos = int((i / max(n - 1, 1)) * 100000)
        gs = gs_lst.makeelement(qn("a:gs"), {"pos": str(pos)})
        srgb = gs.makeelement(qn("a:srgbClr"), {"val": hex_color.lstrip("#")})
        gs.append(srgb)
        gs_lst.append(gs)

    grad_fill.append(gs_lst)

    angle_60k = int(angle_deg * 60000)
    lin = grad_fill.makeelement(qn("a:lin"), {
        "ang": str(angle_60k),
        "scaled": "1",
    })
    grad_fill.append(lin)

    prstGeom = spPr.find(qn("a:prstGeom"))
    if prstGeom is not None:
        spPr.insert(list(spPr).index(prstGeom), grad_fill)
    else:
        xfrm = spPr.find(qn("a:xfrm"))
        if xfrm is not None:
            spPr.insert(list(spPr).index(xfrm) + 1, grad_fill)
        else:
            spPr.insert(0, grad_fill)


def apply_gradient_background(slide, colors: list[str] | tuple[str, str], *, angle_deg: float = 270) -> None:
    """Apply a gradient fill to a slide background.

    This manipulates the slide's ``<p:bg>`` element directly because
    ``slide.background`` may not expose a shape-like API for gradients.
    """
    bg = slide.background
    bgPr = bg._element.find(qn("p:bgPr"))
    if bgPr is None:
        bgPr = bg._element.makeelement(qn("p:bgPr"), {})
        bg._element.append(bgPr)

    for tag in ("a:solidFill", "a:gradFill", "a:noFill", "a:pattFill"):
        old = bgPr.find(qn(tag))
        if old is not None:
            bgPr.remove(old)

    grad_fill = bgPr.makeelement(qn("a:gradFill"), {"rotWithShape": "1"})
    gs_lst = grad_fill.makeelement(qn("a:gsLst"), {})

    n = len(colors)
    for i, hex_color in enumerate(colors):
        pos = int((i / max(n - 1, 1)) * 100000)
        gs = gs_lst.makeelement(qn("a:gs"), {"pos": str(pos)})
        srgb = gs.makeelement(qn("a:srgbClr"), {"val": hex_color.lstrip("#")})
        gs.append(srgb)
        gs_lst.append(gs)

    grad_fill.append(gs_lst)

    angle_60k = int(angle_deg * 60000)
    lin = grad_fill.makeelement(qn("a:lin"), {"ang": str(angle_60k), "scaled": "1"})
    grad_fill.append(lin)

    bgPr.insert(0, grad_fill)


# ---------------------------------------------------------------------------
# Text formatting
# ---------------------------------------------------------------------------

def set_line_spacing(text_frame, spacing_pt: float) -> None:
    """Set the line spacing for every paragraph in *text_frame*.

    Uses ``a:lnSpc > a:spcPts`` for absolute point spacing.
    """
    spacing_hundredths = int(spacing_pt * 100)

    for para in text_frame.paragraphs:
        pPr = para._p.find(qn("a:pPr"))
        if pPr is None:
            pPr = para._p.makeelement(qn("a:pPr"), {})
            para._p.insert(0, pPr)

        old = pPr.find(qn("a:lnSpc"))
        if old is not None:
            pPr.remove(old)

        lnSpc = pPr.makeelement(qn("a:lnSpc"), {})
        spcPts = lnSpc.makeelement(qn("a:spcPts"), {"val": str(spacing_hundredths)})
        lnSpc.append(spcPts)
        pPr.append(lnSpc)


def set_paragraph_spacing(
    paragraph,
    *,
    before_pt: float | None = None,
    after_pt: float | None = None,
) -> None:
    """Set space before / after a single paragraph via ``a:spcBef`` / ``a:spcAft``."""
    pPr = paragraph._p.find(qn("a:pPr"))
    if pPr is None:
        pPr = paragraph._p.makeelement(qn("a:pPr"), {})
        paragraph._p.insert(0, pPr)

    if before_pt is not None:
        old = pPr.find(qn("a:spcBef"))
        if old is not None:
            pPr.remove(old)
        spcBef = pPr.makeelement(qn("a:spcBef"), {})
        spcPts = spcBef.makeelement(qn("a:spcPts"), {"val": str(int(before_pt * 100))})
        spcBef.append(spcPts)
        pPr.append(spcBef)

    if after_pt is not None:
        old = pPr.find(qn("a:spcAft"))
        if old is not None:
            pPr.remove(old)
        spcAft = pPr.makeelement(qn("a:spcAft"), {})
        spcPts = spcAft.makeelement(qn("a:spcPts"), {"val": str(int(after_pt * 100))})
        spcAft.append(spcPts)
        pPr.append(spcAft)


def set_bullet_indent(
    paragraph,
    level: int,
    indent_per_level_emu: int = 457200,
) -> None:
    """Set bullet indentation for a paragraph at the given nesting *level*.

    Args:
        level: 0-based bullet level (0 = top-level bullet).
        indent_per_level_emu: Indentation per level in EMU (default 0.5in = 457200).
    """
    pPr = paragraph._p.find(qn("a:pPr"))
    if pPr is None:
        pPr = paragraph._p.makeelement(qn("a:pPr"), {})
        paragraph._p.insert(0, pPr)

    margin_left = indent_per_level_emu * (level + 1)
    indent = -indent_per_level_emu  # hanging indent for bullet

    pPr.set("lvl", str(level))
    pPr.set("marL", str(margin_left))
    pPr.set("indent", str(indent))


def set_text_margin(
    text_frame,
    *,
    left_inches: float | None = None,
    top_inches: float | None = None,
    right_inches: float | None = None,
    bottom_inches: float | None = None,
) -> None:
    """Set internal margins (insets) of a text frame via ``a:bodyPr`` attributes.

    PowerPoint stores these as EMUs in ``lIns``, ``tIns``, ``rIns``, ``bIns``.
    """
    bodyPr = text_frame._txBody.find(qn("a:bodyPr"))
    if bodyPr is None:
        bodyPr = text_frame._txBody.makeelement(qn("a:bodyPr"), {})
        text_frame._txBody.insert(0, bodyPr)

    if left_inches is not None:
        bodyPr.set("lIns", str(int(Emu(left_inches * 914400))))
    if top_inches is not None:
        bodyPr.set("tIns", str(int(Emu(top_inches * 914400))))
    if right_inches is not None:
        bodyPr.set("rIns", str(int(Emu(right_inches * 914400))))
    if bottom_inches is not None:
        bodyPr.set("bIns", str(int(Emu(bottom_inches * 914400))))


# ---------------------------------------------------------------------------
# Shape effects
# ---------------------------------------------------------------------------

def apply_rounded_corners(shape, radius_emu: int = 91440) -> None:
    """Set the corner radius on a ``roundRect`` or rectangle shape.

    If the shape's current preset geometry is ``rect``, it is converted to
    ``roundRect`` so the radius can take effect.

    Args:
        radius_emu: Corner radius in EMU (91440 ≈ 0.1 inch).
    """
    spPr = _ensure_spPr(shape)

    prstGeom = spPr.find(qn("a:prstGeom"))
    if prstGeom is None:
        prstGeom = spPr.makeelement(qn("a:prstGeom"), {"prst": "roundRect"})
        spPr.append(prstGeom)
    else:
        prst = prstGeom.get("prst")
        if prst == "rect":
            prstGeom.set("prst", "roundRect")
        elif prst != "roundRect":
            return

    avLst = prstGeom.find(qn("a:avLst"))
    if avLst is None:
        avLst = prstGeom.makeelement(qn("a:avLst"), {})
        prstGeom.append(avLst)
    else:
        for child in list(avLst):
            avLst.remove(child)

    max_dim = min(shape.width, shape.height) if hasattr(shape, 'width') and shape.width and shape.height else 914400
    fmla_val = int((radius_emu / max_dim) * 50000) if max_dim > 0 else 16667

    gd = avLst.makeelement(qn("a:gd"), {
        "name": "adj",
        "fmla": f"val {fmla_val}",
    })
    avLst.append(gd)


def set_shape_transparency(shape, percent: float) -> None:
    """Set the fill transparency of *shape* (0 = opaque, 100 = invisible).

    Modifies the ``a:alpha`` child of the fill's color element. Only works
    on shapes with a solid fill.
    """
    spPr = _ensure_spPr(shape)

    solid_fill = spPr.find(qn("a:solidFill"))
    if solid_fill is None:
        return

    color_el = solid_fill.find(qn("a:srgbClr"))
    if color_el is None:
        color_el = solid_fill.find(qn("a:schemeClr"))
    if color_el is None:
        return

    old_alpha = color_el.find(qn("a:alpha"))
    if old_alpha is not None:
        color_el.remove(old_alpha)

    alpha_val = max(0, min(100000, int((100 - percent) * 1000)))
    alpha_el = color_el.makeelement(qn("a:alpha"), {"val": str(alpha_val)})
    color_el.append(alpha_el)
