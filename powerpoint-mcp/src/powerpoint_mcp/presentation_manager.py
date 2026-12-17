"""Core PowerPoint engine -- stateless functions that operate on .pptx files.

PUBLIC API (intent-based, exposed via MCP):
    - create_presentation
    - inspect_presentation
    - create_deck_from_outline
    - add_executive_summary_slide
    - apply_corporate_scaffolding
    - generate_process_diagram
    - sync_data_to_chart
    - auto_align_and_distribute_elements
    - rebrand_presentation
    - generate_pro_speaker_notes
    - validate_presentation_integrity

PRIVATE HELPERS (internal engine, not exposed):
    - _add_slide, _add_text_box, _add_shape, _add_table, _add_chart, etc.
"""

from __future__ import annotations

import copy
import logging
import math
import os
from typing import Any

from pptx import Presentation
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE, PP_PLACEHOLDER
from pptx.enum.text import PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Length, Pt

from powerpoint_mcp.schemas import (
    AddChartInput,
    AddConnectorInput,
    AddExecutiveSummarySlideInput,
    AddImageInput,
    AddShapeInput,
    AddSlideInput,
    AddSpeakerNotesInput,
    AddTableInput,
    AddTextBoxInput,
    Alignment,
    AlignShapesInput,
    ApplyCorporateScaffoldingInput,
    ApplyThemeInput,
    AutoAlignAndDistributeInput,
    ChartInfoReport,
    ChartSeries,
    ChartType,
    CreateDeckFromOutlineInput,
    CreateDiagramInput,
    CreatePresentationInput,
    DeleteSlideInput,
    DistributeShapesInput,
    DuplicateSlideInput,
    EditPlaceholderInput,
    GenerateProcessDiagramInput,
    GenerateProSpeakerNotesInput,
    ImageInfoReport,
    InspectPresentationInput,
    InspectionReport,
    IntegrityReport,
    MoveShapeInput,
    MoveSlideInput,
    PlaceholderInfo,
    ProcessDirection,
    ProcessStyle,
    RebrandPresentationInput,
    SetSlideBackgroundInput,
    SetSlideDimensionsInput,
    ShapeAlignment,
    ShapeInfo,
    ShapeType,
    SlideDefinition,
    SlideInfo,
    SlideDimensions,
    SlideLayout,
    SpeakerNotesStyle,
    SyncDataToChartInput,
    TableInfoReport,
    ValidatePresentationIntegrityInput,
    ValidationIssue,
    ValidationSeverity,
    VisualType,
)
from powerpoint_mcp.layout_engine import (
    compute_grid_alignment,
    compute_layout,
    compute_process_layout,
)
from powerpoint_mcp.style_engine import (
    apply_gradient_background,
    apply_rounded_corners,
    apply_shadow,
    set_line_spacing,
    set_paragraph_spacing,
    set_text_margin,
)
from powerpoint_mcp.themes import (
    PptxTheme,
    compute_logo_position,
    get_accent_palette,
    get_theme,
)
from powerpoint_mcp.text_parser import (
    apply_parsed_runs,
    parse_markdown_runs,
    strip_bullet_prefix,
)
from powerpoint_mcp.utils import check_package, sanitize_filename, sanitize_image_path, workdir_path

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Mapping helpers
# ---------------------------------------------------------------------------

_ALIGNMENT_MAP = {
    Alignment.LEFT: PP_ALIGN.LEFT,
    Alignment.CENTER: PP_ALIGN.CENTER,
    Alignment.RIGHT: PP_ALIGN.RIGHT,
}

_LAYOUT_INDEX_MAP = {
    SlideLayout.TITLE: 0,
    SlideLayout.TITLE_CONTENT: 1,
    SlideLayout.SECTION_HEADER: 2,
    SlideLayout.TWO_CONTENT: 3,
    SlideLayout.COMPARISON: 4,
    SlideLayout.TITLE_ONLY: 5,
    SlideLayout.BLANK: 6,
}

_CHART_TYPE_MAP = {
    ChartType.BAR: XL_CHART_TYPE.BAR_CLUSTERED,
    ChartType.COLUMN: XL_CHART_TYPE.COLUMN_CLUSTERED,
    ChartType.LINE: XL_CHART_TYPE.LINE,
    ChartType.PIE: XL_CHART_TYPE.PIE,
    ChartType.AREA: XL_CHART_TYPE.AREA,
    ChartType.SCATTER: XL_CHART_TYPE.XY_SCATTER,
    ChartType.DOUGHNUT: XL_CHART_TYPE.DOUGHNUT,
}

_SHAPE_TYPE_MAP = {
    ShapeType.RECTANGLE: MSO_SHAPE.RECTANGLE,
    ShapeType.ROUNDED_RECTANGLE: MSO_SHAPE.ROUNDED_RECTANGLE,
    ShapeType.OVAL: MSO_SHAPE.OVAL,
    ShapeType.TRIANGLE: MSO_SHAPE.ISOSCELES_TRIANGLE,
    ShapeType.RIGHT_ARROW: MSO_SHAPE.RIGHT_ARROW,
    ShapeType.LEFT_ARROW: MSO_SHAPE.LEFT_ARROW,
    ShapeType.UP_ARROW: MSO_SHAPE.UP_ARROW,
    ShapeType.DOWN_ARROW: MSO_SHAPE.DOWN_ARROW,
    ShapeType.STAR_5_POINT: MSO_SHAPE.STAR_5_POINT,
    ShapeType.STAR_6_POINT: MSO_SHAPE.STAR_6_POINT,
    ShapeType.DIAMOND: MSO_SHAPE.DIAMOND,
    ShapeType.HEXAGON: MSO_SHAPE.HEXAGON,
    ShapeType.CHEVRON: MSO_SHAPE.CHEVRON,
    ShapeType.PENTAGON: MSO_SHAPE.PENTAGON,
    ShapeType.CROSS: MSO_SHAPE.CROSS,
    ShapeType.HEART: MSO_SHAPE.HEART,
    ShapeType.CLOUD: MSO_SHAPE.CLOUD,
}

_PROCESS_STYLE_SHAPE_MAP = {
    ProcessStyle.CHEVRON: ShapeType.CHEVRON,
    ProcessStyle.CIRCLE: ShapeType.OVAL,
    ProcessStyle.RECTANGLE: ShapeType.ROUNDED_RECTANGLE,
    ProcessStyle.ARROW: ShapeType.RIGHT_ARROW,
}

# Name of the text boxes that are titles on slides without a title placeholder
_TITLE_BOX = "Slide Title"

_VISUAL_TYPE_LAYOUT_MAP = {
    VisualType.BULLETS: SlideLayout.TITLE_CONTENT,
    VisualType.TWO_COLUMN: SlideLayout.TWO_CONTENT,
    VisualType.CHART: SlideLayout.TITLE_ONLY,
    VisualType.DIAGRAM: SlideLayout.TITLE_ONLY,
    VisualType.IMAGE_ONLY: SlideLayout.BLANK,
    VisualType.BLANK: SlideLayout.BLANK,
}


# ---------------------------------------------------------------------------
# Private utility helpers
# ---------------------------------------------------------------------------

def _hex_to_rgb(hex_color: str) -> RGBColor:
    h = hex_color.lstrip("#")
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _load_presentation(fname: str) -> tuple[Presentation, str]:
    path = workdir_path(fname)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Presentation '{fname}' not found in workdir")
    check_package(path)
    return Presentation(path), path


def _new_presentation(width_inches: float, height_inches: float) -> Presentation:
    """An empty deck whose layouts are stretched to its size; python-pptx has only 4:3 ones."""
    prs = Presentation()
    old_width, old_height = prs.slide_width, prs.slide_height
    prs.slide_width, prs.slide_height = Inches(width_inches), Inches(height_inches)
    scale_x, scale_y = prs.slide_width / old_width, prs.slide_height / old_height
    for part in (prs.slide_master, *prs.slide_layouts):
        for shape in part.shapes:
            if shape._element.spPr.xfrm is None:
                continue  # takes its place from the master
            left, top, width, height = shape.left, shape.top, shape.width, shape.height
            shape.left, shape.width = round(left * scale_x), round(width * scale_x)
            shape.top, shape.height = round(top * scale_y), round(height * scale_y)
    return prs


def _get_slide(prs: Presentation, slide_index: int):
    slides = prs.slides
    if slide_index < 0 or slide_index >= len(slides):
        raise IndexError(
            f"Slide index {slide_index} out of range (0-{len(slides) - 1})"
        )
    return slides[slide_index]


def _emu_to_inches(emu_val) -> float | None:
    if emu_val is None:
        return None
    return round(emu_val / 914400, 2)


def _get_shape_by_index(slide, shape_index: int):
    shapes = list(slide.shapes)
    if shape_index < 0 or shape_index >= len(shapes):
        raise IndexError(
            f"Shape index {shape_index} out of range (0-{len(shapes) - 1})"
        )
    return shapes[shape_index]


def _shape_center(shape) -> tuple[int, int]:
    return (shape.left + shape.width // 2, shape.top + shape.height // 2)


def _choose_connection_sites(src_shape, dst_shape) -> tuple[int, int]:
    sx, sy = _shape_center(src_shape)
    dx, dy = _shape_center(dst_shape)
    delta_x = dx - sx
    delta_y = dy - sy

    _CONNECTION_SITES = {"top": 0, "right": 1, "bottom": 2, "left": 3}

    if abs(delta_y) >= abs(delta_x):
        if delta_y >= 0:
            return _CONNECTION_SITES["bottom"], _CONNECTION_SITES["top"]
        return _CONNECTION_SITES["top"], _CONNECTION_SITES["bottom"]
    else:
        if delta_x >= 0:
            return _CONNECTION_SITES["right"], _CONNECTION_SITES["left"]
        return _CONNECTION_SITES["left"], _CONNECTION_SITES["right"]


def _connection_point(shape, site_idx: int) -> tuple[int, int]:
    if site_idx == 0:
        return (shape.left + shape.width // 2, shape.top)
    elif site_idx == 1:
        return (shape.left + shape.width, shape.top + shape.height // 2)
    elif site_idx == 2:
        return (shape.left + shape.width // 2, shape.top + shape.height)
    else:
        return (shape.left, shape.top + shape.height // 2)


def _next_shape_id(slide) -> int:
    max_id = 0
    for shape in slide.shapes:
        max_id = max(max_id, shape.shape_id)
    return max_id + 1


def _add_slide_from_def(
    prs: Presentation,
    slide_def: SlideDefinition,
    *,
    subtitle: str | None = None,
) -> None:
    layout_idx = _LAYOUT_INDEX_MAP.get(slide_def.layout, 6)
    if layout_idx >= len(prs.slide_layouts):
        layout_idx = min(layout_idx, len(prs.slide_layouts) - 1)

    layout = prs.slide_layouts[layout_idx]
    slide = prs.slides.add_slide(layout)

    if slide_def.title:
        for ph in slide.placeholders:
            if ph.placeholder_format.type in (
                PP_PLACEHOLDER.TITLE,
                PP_PLACEHOLDER.CENTER_TITLE,
            ):
                ph.text = slide_def.title
                _shrink_plain_title(ph)
                break

    body_text = slide_def.body
    if subtitle and not body_text:
        body_text = subtitle

    if body_text:
        for ph in slide.placeholders:
            if ph.placeholder_format.type in (
                PP_PLACEHOLDER.BODY,
                PP_PLACEHOLDER.OBJECT,
                PP_PLACEHOLDER.SUBTITLE,
            ):
                _set_placeholder_with_markdown(ph, body_text)
                break


def _fitting_title_size(shape, size_pt: float) -> float:
    """The largest size up to *size_pt* at which the title should stay inside its box.

    An estimate: the fonts are not known here. PowerPoint shrinks text only when it is edited.
    """
    if not shape.width or not shape.height:
        return size_pt
    width_pt = Emu(shape.width).pt - 30  # text margins
    while size_pt > 20:
        per_line = width_pt / (0.6 * size_pt)
        lines = sum(max(1, math.ceil(len(t) / per_line)) for t in shape.text_frame.text.split("\n"))
        if lines * 1.2 * size_pt <= Emu(shape.height).pt:
            break
        size_pt -= 1
    return size_pt


def _shrink_plain_title(shape) -> None:
    """Make a title without a theme smaller, only if it is too long for its box."""
    size = _fitting_title_size(shape, 40)
    if size < 40:
        for para in shape.text_frame.paragraphs:
            for run in para.runs:
                run.font.size = Pt(size)


def _set_placeholder_with_markdown(placeholder, text: str) -> None:
    """Write *text* into a placeholder, parsing markdown bold/italic."""
    lines = text.split("\n")
    tf = placeholder.text_frame
    for i, line in enumerate(lines):
        line = strip_bullet_prefix(line)
        segments = parse_markdown_runs(line)
        if i == 0:
            p = tf.paragraphs[0]
        else:
            p = tf.add_paragraph()
        apply_parsed_runs(p, segments)


def _add_text_box_to_slide(
    slide,
    text: str,
    left: float,
    top: float,
    width: float,
    height: float,
    *,
    font_name: str | None = None,
    font_size: float | None = None,
    font_color: str | None = None,
    bold: bool | None = None,
    italic: bool | None = None,
    alignment: PP_ALIGN | None = None,
    word_wrap: bool = True,
    margin_left: float | None = None,
    margin_top: float | None = None,
    margin_right: float | None = None,
    margin_bottom: float | None = None,
    name: str | None = None,
) -> None:
    txBox = slide.shapes.add_textbox(
        Inches(left), Inches(top), Inches(width), Inches(height),
    )
    if name:
        txBox.name = name
    tf = txBox.text_frame
    tf.word_wrap = word_wrap

    color_rgb = _hex_to_rgb(font_color) if font_color else None
    size_pt = Pt(font_size) if font_size else None

    paragraphs = text.split("\n")
    for i, para_text in enumerate(paragraphs):
        para_text = strip_bullet_prefix(para_text)
        segments = parse_markdown_runs(para_text)
        if i == 0:
            p = tf.paragraphs[0]
        else:
            p = tf.add_paragraph()
        apply_parsed_runs(
            p, segments,
            font_name=font_name,
            font_size=size_pt,
            font_color_rgb=color_rgb,
            base_bold=bold,
            base_italic=italic,
        )
        if alignment:
            p.alignment = alignment

    if any(v is not None for v in (margin_left, margin_top, margin_right, margin_bottom)):
        set_text_margin(
            tf,
            left_inches=margin_left,
            top_inches=margin_top,
            right_inches=margin_right,
            bottom_inches=margin_bottom,
        )


def _add_shape_to_slide(
    slide,
    shape_type: ShapeType,
    left: float,
    top: float,
    width: float,
    height: float,
    *,
    fill_color: str | None = None,
    border_color: str | None = None,
    border_width: float | None = None,
    text: str | None = None,
    font_size: float | None = None,
    font_color: str | None = None,
    shadow: bool = False,
    shadow_color: str = "000000",
    shadow_blur_pt: float = 4.0,
    shadow_offset_pt: float = 3.0,
    corner_radius_emu: int | None = None,
):
    mso_type = _SHAPE_TYPE_MAP.get(shape_type, MSO_SHAPE.RECTANGLE)
    shape = slide.shapes.add_shape(
        mso_type, Inches(left), Inches(top), Inches(width), Inches(height),
    )

    if fill_color:
        shape.fill.solid()
        shape.fill.fore_color.rgb = _hex_to_rgb(fill_color)

    if border_color:
        shape.line.color.rgb = _hex_to_rgb(border_color)
    if border_width:
        shape.line.width = Pt(border_width)

    if text:
        tf = shape.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        run = p.add_run()
        run.text = text
        if font_size:
            run.font.size = Pt(font_size)
        if font_color:
            run.font.color.rgb = _hex_to_rgb(font_color)

    if shadow:
        apply_shadow(
            shape,
            color=shadow_color,
            blur_pt=shadow_blur_pt,
            offset_pt=shadow_offset_pt,
        )

    if corner_radius_emu is not None:
        apply_rounded_corners(shape, corner_radius_emu)

    return shape


def _add_connector_to_slide(prs, slide, inp: AddConnectorInput) -> None:
    src_shape = _get_shape_by_index(slide, inp.from_shape_index)
    dst_shape = _get_shape_by_index(slide, inp.to_shape_index)

    src_site, dst_site = _choose_connection_sites(src_shape, dst_shape)
    start_x, start_y = _connection_point(src_shape, src_site)
    end_x, end_y = _connection_point(dst_shape, dst_site)

    line_color = inp.line_color or "000000"
    line_width_pt = inp.line_width or 1.5

    off_x = min(start_x, end_x)
    off_y = min(start_y, end_y)
    cx = abs(end_x - start_x)
    cy = abs(end_y - start_y)

    flip_h = "1" if end_x < start_x else "0"
    flip_v = "1" if end_y < start_y else "0"

    cxn_id = _next_shape_id(slide)
    sp_tree = slide.shapes._spTree

    cxn_sp = sp_tree.makeelement(qn("p:cxnSp"), {})

    nv_cxn = cxn_sp.makeelement(qn("p:nvCxnSpPr"), {})
    c_nv_pr = nv_cxn.makeelement(qn("p:cNvPr"), {
        "id": str(cxn_id),
        "name": f"Connector {cxn_id}",
    })
    nv_cxn.append(c_nv_pr)

    c_nv_cxn = nv_cxn.makeelement(qn("p:cNvCxnSpPr"), {})
    st_cxn_el = c_nv_cxn.makeelement(qn("a:stCxn"), {
        "id": str(src_shape.shape_id),
        "idx": str(src_site),
    })
    end_cxn_el = c_nv_cxn.makeelement(qn("a:endCxn"), {
        "id": str(dst_shape.shape_id),
        "idx": str(dst_site),
    })
    c_nv_cxn.append(st_cxn_el)
    c_nv_cxn.append(end_cxn_el)
    nv_cxn.append(c_nv_cxn)

    nv_pr = nv_cxn.makeelement(qn("p:nvPr"), {})
    nv_cxn.append(nv_pr)
    cxn_sp.append(nv_cxn)

    sp_pr = cxn_sp.makeelement(qn("p:spPr"), {})
    xfrm_attrs = {}
    if flip_h == "1":
        xfrm_attrs["flipH"] = "1"
    if flip_v == "1":
        xfrm_attrs["flipV"] = "1"
    xfrm = sp_pr.makeelement(qn("a:xfrm"), xfrm_attrs)
    off = xfrm.makeelement(qn("a:off"), {"x": str(off_x), "y": str(off_y)})
    ext = xfrm.makeelement(qn("a:ext"), {"cx": str(cx), "cy": str(cy)})
    xfrm.append(off)
    xfrm.append(ext)
    sp_pr.append(xfrm)

    prst_geom = sp_pr.makeelement(qn("a:prstGeom"), {"prst": "straightConnector1"})
    av_lst = prst_geom.makeelement(qn("a:avLst"), {})
    prst_geom.append(av_lst)
    sp_pr.append(prst_geom)

    ln = sp_pr.makeelement(qn("a:ln"), {"w": str(int(Pt(line_width_pt)))})
    solid_fill = ln.makeelement(qn("a:solidFill"), {})
    srgb = solid_fill.makeelement(qn("a:srgbClr"), {"val": line_color.lstrip("#")})
    solid_fill.append(srgb)
    ln.append(solid_fill)

    if inp.arrow_head:
        tail_end = ln.makeelement(qn("a:tailEnd"), {"type": "triangle"})
        ln.append(tail_end)

    sp_pr.append(ln)
    cxn_sp.append(sp_pr)
    sp_tree.append(cxn_sp)

    if inp.label:
        mid_x = (start_x + end_x) // 2
        mid_y = (start_y + end_y) // 2
        label_w = Inches(0.8)
        label_h = Inches(0.3)
        label_font = inp.label_font_size or 10

        txBox = slide.shapes.add_textbox(
            mid_x - label_w // 2, mid_y - label_h // 2, label_w, label_h,
        )
        tf = txBox.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        run = p.add_run()
        run.text = inp.label
        run.font.size = Pt(label_font)


def _add_chart_to_slide(
    slide,
    chart_type: ChartType,
    categories: list[str],
    series_list: list[ChartSeries],
    *,
    left: float = 1.0,
    top: float = 1.5,
    width: float = 8.0,
    height: float = 5.0,
    title: str | None = None,
) -> None:
    chart_type_enum = _CHART_TYPE_MAP.get(chart_type)
    if chart_type_enum is None:
        raise ValueError(f"Unsupported chart type: {chart_type}")

    if chart_type == ChartType.SCATTER:
        chart_data = XyChartData()
        for s in series_list:
            xs = chart_data.add_series(s.name)
            for i, val in enumerate(s.values):
                cat_val = float(categories[i]) if i < len(categories) else float(i)
                xs.add_data_point(cat_val, val)
    else:
        chart_data = CategoryChartData()
        chart_data.categories = categories
        for s in series_list:
            chart_data.add_series(s.name, s.values)

    chart_frame = slide.shapes.add_chart(
        chart_type_enum, Inches(left), Inches(top),
        Inches(width), Inches(height), chart_data,
    )

    if title:
        chart_frame.chart.has_title = True
        chart_frame.chart.chart_title.text_frame.text = title


def _is_title_layout(slide) -> bool:
    layout_name = slide.slide_layout.name.lower()
    return "title" in layout_name and "only" not in layout_name


def _apply_theme_to_slide(slide, theme: PptxTheme, is_title_slide: bool) -> None:
    bg_color = theme.title_slide_bg if is_title_slide else theme.content_slide_bg
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = _hex_to_rgb(bg_color)

    for shape in slide.shapes:
        if shape.has_text_frame:
            _apply_theme_to_text_frame(shape, theme, is_title_slide)

        if shape.has_table:
            _apply_theme_to_table(shape.table, theme)

        if not shape.has_text_frame and not shape.has_table:
            try:
                if hasattr(shape, "fill"):
                    shape.fill.solid()
                    shape.fill.fore_color.rgb = _hex_to_rgb(theme.shape_fill)
                if hasattr(shape, "line"):
                    shape.line.color.rgb = _hex_to_rgb(theme.shape_border)
            except Exception:
                pass


def _apply_theme_to_text_frame(shape, theme: PptxTheme, is_title_slide: bool) -> None:
    tf = shape.text_frame
    is_title = _is_title(shape)
    if is_title:
        title_size = Pt(_fitting_title_size(
            shape, theme.title_size_pt if is_title_slide else theme.heading_size_pt,
        ))

    for para in tf.paragraphs:
        for run in para.runs:
            text = run.text
            if not text.strip():
                continue

            is_subtitle_ph = False
            try:
                if hasattr(tf, "_txBody"):
                    parent = tf._txBody.getparent()
                    nvSpPr = parent.find(qn("p:nvSpPr"))
                    if nvSpPr is not None:
                        nvPr = nvSpPr.find(qn("p:nvPr"))
                        if nvPr is not None:
                            ph = nvPr.find(qn("p:ph"))
                            if ph is not None:
                                ph_type_val = ph.get("type", "")
                                is_subtitle_ph = ph_type_val in ("subTitle", "body")
            except Exception:
                pass

            if is_title_slide and is_title:
                run.font.name = theme.title_font
                run.font.size = title_size
                run.font.color.rgb = _hex_to_rgb(theme.title_color)
                run.font.bold = theme.title_bold
            elif is_title:
                run.font.name = theme.heading_font
                run.font.size = title_size
                run.font.color.rgb = _hex_to_rgb(theme.heading_color)
                run.font.bold = theme.heading_bold
            elif is_title_slide and is_subtitle_ph:
                run.font.name = theme.subtitle_font
                run.font.size = Pt(theme.subtitle_size_pt)
                run.font.color.rgb = _hex_to_rgb(theme.subtitle_color)
            elif is_title_slide:
                run.font.name = theme.body_font
                run.font.size = Pt(theme.body_size_pt)
                run.font.color.rgb = _hex_to_rgb(theme.subtitle_color)
            else:
                run.font.name = theme.body_font
                run.font.size = Pt(theme.body_size_pt)
                run.font.color.rgb = _hex_to_rgb(theme.body_color)


def _apply_theme_to_table(table, theme: PptxTheme) -> None:
    for row_idx, row in enumerate(table.rows):
        for cell in row.cells:
            if row_idx == 0:
                _set_cell_fill(cell, theme.table_header_bg)
                for para in cell.text_frame.paragraphs:
                    for run in para.runs:
                        run.font.bold = True
                        run.font.color.rgb = _hex_to_rgb(theme.table_header_color)
            elif theme.table_row_alt_bg and row_idx % 2 == 0:
                _set_cell_fill(cell, theme.table_row_alt_bg)


def _set_cell_fill(cell, hex_color: str) -> None:
    tc = cell._tc
    tcPr = tc.find(qn("a:tcPr"))
    if tcPr is None:
        tcPr = tc.makeelement(qn("a:tcPr"), {})
        tc.insert(0, tcPr)
    solidFill = tcPr.find(qn("a:solidFill"))
    if solidFill is not None:
        tcPr.remove(solidFill)
    solidFill = tcPr.makeelement(qn("a:solidFill"), {})
    srgbClr = solidFill.makeelement(
        qn("a:srgbClr"), {"val": hex_color.lstrip("#")}
    )
    solidFill.append(srgbClr)
    tcPr.insert(0, solidFill)


def _polish_slide(slide, theme: PptxTheme, is_title_slide: bool) -> None:
    """Apply advanced styling effects to a slide based on the theme.

    Called after _apply_theme_to_slide() to add gradients, shadows, line
    spacing, text margins, and rounded corners.
    """
    # Gradient background
    gradient = theme.title_slide_gradient if is_title_slide else theme.content_slide_gradient
    if gradient:
        apply_gradient_background(slide, list(gradient))

    for shape in slide.shapes:
        # Text frame styling
        if shape.has_text_frame:
            tf = shape.text_frame
            set_line_spacing(tf, theme.line_spacing)
            set_text_margin(
                tf,
                left_inches=theme.text_margin_left,
                top_inches=theme.text_margin_top,
                right_inches=theme.text_margin_right,
                bottom_inches=theme.text_margin_bottom,
            )
            for para in tf.paragraphs:
                set_paragraph_spacing(
                    para,
                    before_pt=theme.paragraph_spacing_before_pt,
                    after_pt=theme.paragraph_spacing_after_pt,
                )

        # Shape effects (non-placeholder, non-table shapes)
        if not shape.has_text_frame and not shape.has_table:
            if theme.shape_shadow:
                try:
                    apply_shadow(
                        shape,
                        color=theme.shape_shadow_color,
                        blur_pt=theme.shape_shadow_blur_pt,
                        offset_pt=theme.shape_shadow_offset_pt,
                    )
                except Exception:
                    pass

            if theme.shape_corner_radius_emu:
                try:
                    apply_rounded_corners(shape, theme.shape_corner_radius_emu)
                except Exception:
                    pass

        # Shapes with text (like diagram nodes) get shadows too
        elif shape.has_text_frame and not _is_placeholder_title(shape):
            is_placeholder = False
            try:
                if hasattr(shape, "placeholder_format") and shape.placeholder_format:
                    is_placeholder = True
            except Exception:
                pass

            # A text box has no fill, so its words would get the shadow
            is_text_box = shape.shape_type == MSO_SHAPE_TYPE.TEXT_BOX
            if not is_placeholder and not is_text_box and theme.shape_shadow and hasattr(shape, "fill"):
                try:
                    sp_el = shape._element
                    spPr = sp_el.find(qn("p:spPr"))
                    if spPr is not None and spPr.find(qn("a:prstGeom")) is not None:
                        apply_shadow(
                            shape,
                            color=theme.shape_shadow_color,
                            blur_pt=theme.shape_shadow_blur_pt,
                            offset_pt=theme.shape_shadow_offset_pt,
                        )
                except Exception:
                    pass


def _extract_slide_text(slide) -> str:
    """Extract all visible text from a slide for notes generation."""
    texts = []
    for shape in slide.shapes:
        if shape.has_text_frame:
            text = shape.text_frame.text.strip()
            if text:
                texts.append(text)
    return "\n".join(texts)


def _is_placeholder_title(shape) -> bool:
    """Check if a shape is a title placeholder."""
    try:
        if hasattr(shape, "placeholder_format") and shape.placeholder_format:
            ph_type = shape.placeholder_format.type
            return ph_type in (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE)
    except Exception:
        pass
    return False


def _is_title(shape) -> bool:
    """A title placeholder, or the text box that stands for one on our own slides."""
    return _is_placeholder_title(shape) or shape.name == _TITLE_BOX


# ===========================================================================
# PUBLIC API: Foundational tools (already intent-level)
# ===========================================================================

def create_presentation(inp: CreatePresentationInput) -> str:
    fname = sanitize_filename(inp.filename)
    path = workdir_path(fname)

    if inp.dimensions == SlideDimensions.STANDARD:
        prs = _new_presentation(10, 7.5)
    elif inp.dimensions == SlideDimensions.CUSTOM:
        if not inp.width_inches or not inp.height_inches:
            raise ValueError("width_inches and height_inches required for custom dimensions")
        prs = _new_presentation(inp.width_inches, inp.height_inches)
    else:
        prs = _new_presentation(13.333, 7.5)

    if inp.author:
        prs.core_properties.author = inp.author
    if inp.subject:
        prs.core_properties.subject = inp.subject
    if inp.title:
        prs.core_properties.title = inp.title

    for i, slide_def in enumerate(inp.slides):
        _add_slide_from_def(prs, slide_def, subtitle=inp.subtitle if i == 0 else None)

    prs.save(path)

    slide_count = len(prs.slides)
    parts = [f"Presentation '{fname}' created"]
    if inp.title:
        parts.append(f"title='{inp.title}'")
    dim = f"{_emu_to_inches(prs.slide_width)}x{_emu_to_inches(prs.slide_height)}in"
    parts.append(f"dimensions={dim}")
    parts.append(f"{slide_count} slide(s)")

    return ". ".join(parts) + "."


def inspect_presentation(inp: InspectPresentationInput) -> str:
    fname = sanitize_filename(inp.filename)
    path = workdir_path(fname)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Presentation '{fname}' not found in workdir")

    file_size = os.path.getsize(path)
    check_package(path)
    prs = Presentation(path)

    props = prs.core_properties
    slides_info: list[SlideInfo] = []
    all_tables: list[TableInfoReport] = []
    all_charts: list[ChartInfoReport] = []
    all_images: list[ImageInfoReport] = []

    for slide_idx, slide in enumerate(prs.slides):
        placeholders_info: list[PlaceholderInfo] = []
        shapes_info: list[ShapeInfo] = []

        for ph in slide.placeholders:
            text = ph.text if ph.has_text_frame else ""
            ph_type = "unknown"
            try:
                ph_type = str(ph.placeholder_format.type).split(".")[-1]
            except Exception:
                pass
            placeholders_info.append(PlaceholderInfo(
                index=ph.placeholder_format.idx,
                name=ph.name,
                placeholder_type=ph_type,
                text_preview=text[:120],
                width_inches=_emu_to_inches(ph.width),
                height_inches=_emu_to_inches(ph.height),
            ))

        for shape_idx, shape in enumerate(slide.shapes):
            has_text = shape.has_text_frame
            text_preview = ""
            if has_text:
                text_preview = shape.text_frame.text[:120]

            shape_type_name = "unknown"
            try:
                shape_type_name = str(shape.shape_type).split(".")[-1]
            except Exception:
                pass

            shapes_info.append(ShapeInfo(
                index=shape_idx,
                name=shape.name,
                shape_type=shape_type_name,
                left_inches=_emu_to_inches(shape.left),
                top_inches=_emu_to_inches(shape.top),
                width_inches=_emu_to_inches(shape.width),
                height_inches=_emu_to_inches(shape.height),
                has_text=has_text,
                text_preview=text_preview,
            ))

            if shape.has_table:
                table = shape.table
                headers = [
                    table.cell(0, c).text for c in range(len(table.columns))
                ] if len(table.rows) > 0 else []
                all_tables.append(TableInfoReport(
                    slide_index=slide_idx,
                    rows=len(table.rows),
                    columns=len(table.columns),
                    headers=headers,
                ))

            if shape.has_chart:
                chart = shape.chart
                chart_type_name = "unknown"
                try:
                    chart_type_name = str(chart.chart_type).split(".")[-1]
                except Exception:
                    pass
                all_charts.append(ChartInfoReport(
                    slide_index=slide_idx,
                    chart_type=chart_type_name,
                    has_title=chart.has_title,
                    title=chart.chart_title.text_frame.text if chart.has_title else None,
                ))

        for rel in slide.part.rels.values():
            if "image" in rel.reltype:
                all_images.append(ImageInfoReport(
                    slide_index=slide_idx,
                    name=os.path.basename(rel.target_ref),
                    content_type=(
                        rel.target_part.content_type
                        if hasattr(rel, "target_part") and hasattr(rel.target_part, "content_type")
                        else "unknown"
                    ),
                ))

        has_notes = False
        notes_preview = ""
        try:
            if slide.has_notes_slide:
                notes_text = slide.notes_slide.notes_text_frame.text
                if notes_text.strip():
                    has_notes = True
                    notes_preview = notes_text[:120]
        except Exception:
            pass

        layout_name = slide.slide_layout.name if slide.slide_layout else "Unknown"
        slides_info.append(SlideInfo(
            index=slide_idx,
            layout_name=layout_name,
            shapes_count=len(slide.shapes),
            has_notes=has_notes,
            notes_preview=notes_preview,
            placeholders=placeholders_info,
            shapes=shapes_info,
        ))

    report = InspectionReport(
        filename=fname,
        file_size_bytes=file_size,
        author=props.author,
        subject=props.subject,
        title=props.title,
        slide_count=len(prs.slides),
        slide_width_inches=_emu_to_inches(prs.slide_width) or 0.0,
        slide_height_inches=_emu_to_inches(prs.slide_height) or 0.0,
        slides=slides_info,
        tables=all_tables,
        charts=all_charts,
        images=all_images,
    )
    return report.model_dump_json(indent=2)


# ===========================================================================
# PUBLIC API: Category 1 - Narrative & Structure
# ===========================================================================

def create_deck_from_outline(inp: CreateDeckFromOutlineInput) -> str:
    """Create a full presentation from a high-level outline."""
    fname = sanitize_filename(inp.filename)
    path = workdir_path(fname)
    theme = get_theme(inp.theme_name)

    prs = _new_presentation(13.333, 7.5)

    if inp.author:
        prs.core_properties.author = inp.author
    if inp.subject:
        prs.core_properties.subject = inp.subject

    for i, outline_slide in enumerate(inp.outline):
        layout_enum = _VISUAL_TYPE_LAYOUT_MAP.get(
            outline_slide.visual_type, SlideLayout.TITLE_CONTENT
        )
        layout_idx = _LAYOUT_INDEX_MAP.get(layout_enum, 1)
        if layout_idx >= len(prs.slide_layouts):
            layout_idx = min(layout_idx, len(prs.slide_layouts) - 1)

        layout = prs.slide_layouts[layout_idx]
        slide = prs.slides.add_slide(layout)

        if outline_slide.title:
            for ph in slide.placeholders:
                if ph.placeholder_format.type in (
                    PP_PLACEHOLDER.TITLE,
                    PP_PLACEHOLDER.CENTER_TITLE,
                ):
                    ph.text = outline_slide.title
                    break

        if outline_slide.bullets:
            cleaned = [strip_bullet_prefix(b) for b in outline_slide.bullets]
            # Two columns have two of these, and share the bullets
            bodies = [
                ph for ph in slide.placeholders
                if ph.placeholder_format.type in (
                    PP_PLACEHOLDER.BODY,
                    PP_PLACEHOLDER.OBJECT,
                    PP_PLACEHOLDER.SUBTITLE,
                )
            ]
            for column, ph in enumerate(bodies):
                per_column = math.ceil(len(cleaned) / len(bodies))
                tf = ph.text_frame
                for bi, bullet in enumerate(cleaned[column * per_column:(column + 1) * per_column]):
                    segments = parse_markdown_runs(bullet)
                    if bi == 0:
                        p = tf.paragraphs[0]
                    else:
                        p = tf.add_paragraph()
                    apply_parsed_runs(p, segments)

        if outline_slide.speaker_notes:
            notes_slide = slide.notes_slide
            notes_slide.notes_text_frame.text = outline_slide.speaker_notes

    # Apply theme and polish
    for i, slide in enumerate(prs.slides):
        is_title_slide = i == 0 and _is_title_layout(slide)
        _apply_theme_to_slide(slide, theme, is_title_slide)
        _polish_slide(slide, theme, is_title_slide)

    prs.save(path)
    return (
        f"Created deck '{fname}' from outline: {len(inp.outline)} slides, "
        f"theme='{theme.name}'."
    )


def add_executive_summary_slide(inp: AddExecutiveSummarySlideInput) -> str:
    """Add a professional executive summary slide with key takeaway box."""
    fname = sanitize_filename(inp.filename)
    prs, path = _load_presentation(fname)

    slide_w = _emu_to_inches(prs.slide_width) or 13.333
    slide_h = _emu_to_inches(prs.slide_height) or 7.5

    layout_idx = _LAYOUT_INDEX_MAP[SlideLayout.BLANK]
    if layout_idx >= len(prs.slide_layouts):
        layout_idx = len(prs.slide_layouts) - 1
    layout = prs.slide_layouts[layout_idx]
    slide = prs.slides.add_slide(layout)

    # Title
    _add_text_box_to_slide(
        slide, inp.title,
        left=0.5, top=0.3,
        width=slide_w - 1.0, height=0.8,
        font_size=28, bold=True,
        alignment=PP_ALIGN.CENTER,
        name=_TITLE_BOX,
    )

    # Summary body text
    body_top = 1.3
    body_height = 2.2 if inp.key_takeaways else 5.5
    _add_text_box_to_slide(
        slide, inp.summary_text,
        left=0.7, top=body_top,
        width=slide_w - 1.4, height=body_height,
        font_size=16,
        alignment=PP_ALIGN.LEFT,
    )

    # Key takeaways box at the bottom
    if inp.key_takeaways:
        box_top = body_top + body_height + 0.3
        box_height = slide_h - box_top - 0.4
        box_left = 0.7
        box_width = slide_w - 1.4

        bg_shape = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE,
            Inches(box_left), Inches(box_top),
            Inches(box_width), Inches(box_height),
        )
        bg_shape.fill.solid()
        bg_shape.fill.fore_color.rgb = RGBColor(0xE8, 0xF0, 0xFE)
        bg_shape.line.fill.background()

        takeaway_text = "KEY TAKEAWAYS\n" + "\n".join(
            f"• {strip_bullet_prefix(t)}" for t in inp.key_takeaways
        )
        _add_text_box_to_slide(
            slide, takeaway_text,
            left=box_left + 0.2, top=box_top + 0.15,
            width=box_width - 0.4, height=box_height - 0.3,
            font_size=14, bold=None,
            alignment=PP_ALIGN.LEFT,
        )

    # Polish the new slide
    try:
        theme = get_theme(inp.theme_name)
        _polish_slide(slide, theme, False)
    except ValueError:
        pass

    # Handle insert_at positioning
    if inp.insert_at is not None:
        total = len(prs.slides)
        from_idx = total - 1
        to_idx = min(inp.insert_at, total - 1)
        if from_idx != to_idx:
            sldIdLst = prs.slides._sldIdLst
            sld_ids = list(sldIdLst)
            elem = sld_ids[from_idx]
            sldIdLst.remove(elem)
            sld_ids = list(sldIdLst)
            if to_idx >= len(sld_ids):
                sldIdLst.append(elem)
            else:
                sldIdLst.insert(to_idx, elem)

    prs.save(path)
    position = f" at position {inp.insert_at}" if inp.insert_at is not None else ""
    return (
        f"Added executive summary slide{position} to '{fname}' "
        f"with {len(inp.key_takeaways)} key takeaway(s)."
    )


def apply_corporate_scaffolding(inp: ApplyCorporateScaffoldingInput) -> str:
    """Add title slide, TOC slide, and closing slide to a presentation."""
    fname = sanitize_filename(inp.filename)
    prs, path = _load_presentation(fname)
    theme = get_theme(inp.theme_name)

    slide_w = _emu_to_inches(prs.slide_width) or 13.333

    # Collect existing slide titles for TOC
    existing_titles = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame and _is_title(shape):
                title_text = shape.text_frame.text.strip()
                if title_text:
                    existing_titles.append(title_text)
                break

    # 1. Title slide (prepend)
    title_layout_idx = _LAYOUT_INDEX_MAP[SlideLayout.TITLE]
    if title_layout_idx >= len(prs.slide_layouts):
        title_layout_idx = 0
    title_layout = prs.slide_layouts[title_layout_idx]
    title_slide = prs.slides.add_slide(title_layout)

    for ph in title_slide.placeholders:
        if ph.placeholder_format.type in (
            PP_PLACEHOLDER.TITLE,
            PP_PLACEHOLDER.CENTER_TITLE,
        ):
            ph.text = inp.presentation_title
            break

    subtitle_text = inp.subtitle or ""
    if inp.author_name and not subtitle_text:
        subtitle_text = inp.author_name
    if subtitle_text:
        for ph in title_slide.placeholders:
            if ph.placeholder_format.type in (
                PP_PLACEHOLDER.SUBTITLE,
                PP_PLACEHOLDER.BODY,
            ):
                ph.text = subtitle_text
                break

    # 2. TOC slide
    toc_layout_idx = _LAYOUT_INDEX_MAP[SlideLayout.BLANK]
    if toc_layout_idx >= len(prs.slide_layouts):
        toc_layout_idx = len(prs.slide_layouts) - 1
    toc_layout = prs.slide_layouts[toc_layout_idx]
    toc_slide = prs.slides.add_slide(toc_layout)

    _add_text_box_to_slide(
        toc_slide, "Table of Contents",
        left=0.5, top=0.3,
        width=slide_w - 1.0, height=0.8,
        font_size=28, bold=True,
        alignment=PP_ALIGN.CENTER,
        name=_TITLE_BOX,
    )

    if existing_titles:
        toc_body = "\n".join(f"{i+1}. {t}" for i, t in enumerate(existing_titles))
    else:
        toc_body = "(No content slides yet)"
    _add_text_box_to_slide(
        toc_slide, toc_body,
        left=0.7, top=1.4,
        width=slide_w - 1.4, height=5.5,
        font_size=18,
        alignment=PP_ALIGN.LEFT,
    )

    # 3. Closing "Thank You" slide
    closing_layout_idx = _LAYOUT_INDEX_MAP[SlideLayout.BLANK]
    if closing_layout_idx >= len(prs.slide_layouts):
        closing_layout_idx = len(prs.slide_layouts) - 1
    closing_layout = prs.slide_layouts[closing_layout_idx]
    closing_slide = prs.slides.add_slide(closing_layout)

    _add_text_box_to_slide(
        closing_slide, "Thank You",
        left=0.5, top=2.0,
        width=slide_w - 1.0, height=1.2,
        font_size=40, bold=True,
        alignment=PP_ALIGN.CENTER,
        name=_TITLE_BOX,
    )

    contact_parts = []
    if inp.author_name:
        contact_parts.append(inp.author_name)
    if inp.contact_info:
        contact_parts.append(inp.contact_info)
    if contact_parts:
        _add_text_box_to_slide(
            closing_slide, "\n".join(contact_parts),
            left=2.0, top=3.8,
            width=slide_w - 4.0, height=1.5,
            font_size=18,
            alignment=PP_ALIGN.CENTER,
        )

    # Move title slide to position 0, TOC to position 1
    total = len(prs.slides)
    sldIdLst = prs.slides._sldIdLst

    # Title was appended at total-3, TOC at total-2, closing at total-1
    # Move title to 0
    sld_ids = list(sldIdLst)
    title_elem = sld_ids[total - 3]
    sldIdLst.remove(title_elem)
    sldIdLst.insert(0, title_elem)

    # Move TOC to 1 (currently at total-2, but title moved so it's at total-2)
    sld_ids = list(sldIdLst)
    toc_elem = sld_ids[total - 2]
    sldIdLst.remove(toc_elem)
    sldIdLst.insert(1, toc_elem)

    # Apply theme and polish
    for i, slide in enumerate(prs.slides):
        is_title = i == 0
        _apply_theme_to_slide(slide, theme, is_title)
        _polish_slide(slide, theme, is_title)

    prs.save(path)
    return (
        f"Applied corporate scaffolding to '{fname}': "
        f"title slide, TOC ({len(existing_titles)} entries), and closing slide added. "
        f"Theme='{theme.name}'."
    )


# ===========================================================================
# PUBLIC API: Category 2 - Intelligent Visualization
# ===========================================================================

def generate_process_diagram(inp: GenerateProcessDiagramInput) -> str:
    """Create a linear process diagram with automatic layout."""
    fname = sanitize_filename(inp.filename)
    prs, path = _load_presentation(fname)
    slide = _get_slide(prs, inp.slide_index)

    slide_w = _emu_to_inches(prs.slide_width) or 13.333
    slide_h = _emu_to_inches(prs.slide_height) or 7.5

    title_shape = next((s for s in slide.shapes if _is_title(s)), None)
    slide_title = title_shape.text_frame.text.strip() if title_shape is not None else ""
    if title_shape is not None and not slide_title and inp.title:
        title_shape.text_frame.text = slide_title = inp.title
        _shrink_plain_title(title_shape)
    diagram_title = inp.title if inp.title != slide_title else None
    margin_top = 2.3 if slide_title and diagram_title else 1.8 if slide_title or diagram_title else 1.0

    n_steps = len(inp.steps)
    shape_type = _PROCESS_STYLE_SHAPE_MAP.get(inp.style, ShapeType.CHEVRON)

    if inp.direction == ProcessDirection.HORIZONTAL:
        max_node_w = min(2.5, (slide_w - 1.0) / n_steps - 0.3)
        node_h = 1.4
    else:
        max_node_w = 3.0
        node_h = min(1.4, (slide_h - max(margin_top, 1.8) - 0.2) / n_steps - 0.3)

    layout = compute_process_layout(
        inp.steps,
        direction=inp.direction.value,
        node_width=max_node_w,
        node_height=node_h,
        spacing=0.3,
        margin_top=margin_top,
        slide_width=slide_w,
        slide_height=slide_h,
    )

    colors = get_accent_palette(inp.color_scheme.replace("_primary", "").replace("corporate", "corporate_blue"), n_steps)

    if diagram_title:
        _add_text_box_to_slide(
            slide, diagram_title,
            left=0.5, top=1.55 if slide_title else 0.3,
            width=slide_w - 1.0, height=0.7,
            font_size=22, bold=True,
            alignment=PP_ALIGN.CENTER,
            name=None if slide_title else _TITLE_BOX,
        )

    for step in layout.steps:
        color = colors[step.index % len(colors)]
        _add_shape_to_slide(
            slide, shape_type,
            left=step.x, top=step.y,
            width=step.width, height=step.height,
            fill_color=color,
            text=step.label,
            font_size=11,
            font_color="FFFFFF",
        )

    # Add connecting arrows between steps
    shapes_list = list(slide.shapes)
    start_idx = len(shapes_list) - n_steps
    for i in range(n_steps - 1):
        src_idx = start_idx + i
        dst_idx = start_idx + i + 1
        connector_inp = AddConnectorInput(
            filename=inp.filename,
            slide_index=inp.slide_index,
            from_shape_index=src_idx,
            to_shape_index=dst_idx,
            arrow_head=True,
            line_color=colors[0],
            line_width=2.0,
        )
        _add_connector_to_slide(prs, slide, connector_inp)

    prs.save(path)
    return (
        f"Created {inp.direction.value} process diagram with {n_steps} steps "
        f"(style='{inp.style.value}') on slide {inp.slide_index} of '{fname}'."
    )


def sync_data_to_chart(inp: SyncDataToChartInput) -> str:
    """Insert a chart from structured data with intelligent type selection."""
    fname = sanitize_filename(inp.filename)
    prs, path = _load_presentation(fname)
    slide = _get_slide(prs, inp.slide_index)

    if not inp.data:
        raise ValueError("data must contain at least one row")

    keys = list(inp.data[0].keys())
    if len(keys) < 2:
        raise ValueError("Each data row must have at least a category key and one value key")

    category_key = keys[0]
    value_keys = keys[1:]
    categories = [str(row.get(category_key, "")) for row in inp.data]
    n_categories = len(categories)

    # Intelligent chart type selection
    chart_type = inp.chart_type
    if chart_type is None:
        if len(value_keys) == 1 and n_categories <= 7:
            chart_type = ChartType.PIE
        elif n_categories <= 8:
            chart_type = ChartType.COLUMN
        else:
            chart_type = ChartType.BAR

    # Override bad choices
    if chart_type == ChartType.PIE and (n_categories > 7 or len(value_keys) > 1):
        chart_type = ChartType.COLUMN

    series_list = []
    for vk in value_keys:
        values = []
        for row in inp.data:
            val = row.get(vk, 0)
            try:
                values.append(float(val))
            except (ValueError, TypeError):
                values.append(0.0)
        series_list.append(ChartSeries(name=vk, values=values))

    slide_w = _emu_to_inches(prs.slide_width) or 13.333
    chart_left = 1.0
    chart_top = 1.5
    chart_width = slide_w - 2.0
    chart_height = 5.0

    _add_chart_to_slide(
        slide, chart_type, categories, series_list,
        left=chart_left, top=chart_top,
        width=chart_width, height=chart_height,
        title=inp.title,
    )

    prs.save(path)
    return (
        f"Added {chart_type.value} chart with {len(series_list)} series and "
        f"{n_categories} categories on slide {inp.slide_index} of '{fname}'."
    )


def auto_align_and_distribute_elements(inp: AutoAlignAndDistributeInput) -> str:
    """Auto-align and distribute all shapes on a slide."""
    fname = sanitize_filename(inp.filename)
    prs, path = _load_presentation(fname)
    slide = _get_slide(prs, inp.slide_index)

    slide_w = _emu_to_inches(prs.slide_width) or 13.333
    slide_h = _emu_to_inches(prs.slide_height) or 7.5

    shapes_data = []
    for idx, shape in enumerate(slide.shapes):
        if inp.exclude_title and _is_title(shape):
            continue
        shapes_data.append({
            "index": idx,
            "width": _emu_to_inches(shape.width) or 1.0,
            "height": _emu_to_inches(shape.height) or 1.0,
        })

    if not shapes_data:
        return f"No shapes to align on slide {inp.slide_index} of '{fname}'."

    alignment = compute_grid_alignment(
        shapes_data,
        strategy=inp.strategy.value,
        slide_width=slide_w,
        slide_height=slide_h,
    )

    all_shapes = list(slide.shapes)
    for cell in alignment.cells:
        shape = all_shapes[cell.shape_index]
        shape.left = Inches(cell.x)
        shape.top = Inches(cell.y)

    prs.save(path)
    return (
        f"Aligned {len(alignment.cells)} shapes using '{inp.strategy.value}' strategy "
        f"on slide {inp.slide_index} of '{fname}'."
    )


# ===========================================================================
# PUBLIC API: Category 3 - Professional Polish & Compliance
# ===========================================================================

def rebrand_presentation(inp: RebrandPresentationInput) -> str:
    """Rebrand a presentation with a new theme, logo, and font pairings."""
    fname = sanitize_filename(inp.filename)
    prs, path = _load_presentation(fname)
    theme = get_theme(inp.theme_name)

    # Apply theme and polish to all slides
    for i, slide in enumerate(prs.slides):
        is_title_slide = i == 0 and _is_title_layout(slide)
        _apply_theme_to_slide(slide, theme, is_title_slide)
        _polish_slide(slide, theme, is_title_slide)

    # Add logo to every slide if provided
    if inp.logo_path:
        logo_full_path = sanitize_image_path(inp.logo_path)
        slide_w = _emu_to_inches(prs.slide_width) or 13.333
        slide_h = _emu_to_inches(prs.slide_height) or 7.5

        logo_w = inp.logo_width_inches
        logo_h = logo_w * 0.6  # Approximate aspect ratio

        logo_left, logo_top = compute_logo_position(
            inp.logo_position.value,
            logo_w, logo_h,
            slide_w, slide_h,
        )

        for slide in prs.slides:
            slide.shapes.add_picture(
                logo_full_path,
                Inches(logo_left), Inches(logo_top),
                width=Inches(logo_w),
            )

    prs.save(path)
    logo_msg = f" Logo added at {inp.logo_position.value}." if inp.logo_path else ""
    return (
        f"Rebranded '{fname}' with theme '{theme.name}' "
        f"({len(prs.slides)} slides).{logo_msg}"
    )


def generate_pro_speaker_notes(inp: GenerateProSpeakerNotesInput) -> str:
    """Auto-generate speaker notes from slide content."""
    fname = sanitize_filename(inp.filename)
    prs, path = _load_presentation(fname)

    notes_added = 0
    notes_skipped = 0

    for slide in prs.slides:
        has_existing_notes = False
        try:
            if slide.has_notes_slide:
                existing = slide.notes_slide.notes_text_frame.text.strip()
                if existing:
                    has_existing_notes = True
        except Exception:
            pass

        if has_existing_notes and not inp.overwrite_existing:
            notes_skipped += 1
            continue

        slide_text = _extract_slide_text(slide)
        if not slide_text.strip():
            continue

        notes_content = _format_speaker_notes(slide_text, inp.style)
        if notes_content:
            notes_slide = slide.notes_slide
            notes_slide.notes_text_frame.text = notes_content
            notes_added += 1

    prs.save(path)
    return (
        f"Generated speaker notes for {notes_added} slide(s) in '{fname}' "
        f"(style='{inp.style.value}', skipped={notes_skipped})."
    )


def _format_speaker_notes(slide_text: str, style: SpeakerNotesStyle) -> str:
    """Format extracted slide text into speaker notes."""
    lines = [l.strip() for l in slide_text.split("\n") if l.strip()]
    if not lines:
        return ""

    if style == SpeakerNotesStyle.TALK_TRACK:
        header = "[TALK TRACK]"
        bullets = [f"- Discuss: {line}" for line in lines[:6]]
        return f"{header}\n" + "\n".join(bullets)

    elif style == SpeakerNotesStyle.KEY_POINTS:
        header = "[KEY POINTS]"
        bullets = [f"• {line}" for line in lines[:6]]
        return f"{header}\n" + "\n".join(bullets)

    else:  # TIMING_CUES
        header = "[TIMING: ~2 min]"
        bullets = [f"- Cover: {line}" for line in lines[:4]]
        bullets.append("- [TRANSITION to next slide]")
        return f"{header}\n" + "\n".join(bullets)


def validate_presentation_integrity(inp: ValidatePresentationIntegrityInput) -> str:
    """Scan a presentation for common professional errors."""
    fname = sanitize_filename(inp.filename)
    prs, path = _load_presentation(fname)

    issues: list[ValidationIssue] = []
    slide_w_emu = prs.slide_width
    slide_h_emu = prs.slide_height

    for slide_idx, slide in enumerate(prs.slides):
        shapes = list(slide.shapes)

        # Check for overlapping shapes
        for i in range(len(shapes)):
            for j in range(i + 1, len(shapes)):
                if _shapes_overlap(shapes[i], shapes[j]):
                    issues.append(ValidationIssue(
                        slide_index=slide_idx,
                        severity=ValidationSeverity.WARNING,
                        category="overlap",
                        message=(
                            f"Shapes '{shapes[i].name}' and '{shapes[j].name}' "
                            f"overlap on slide {slide_idx}"
                        ),
                    ))

        # Check for shapes outside slide bounds
        for shape in shapes:
            if shape.left is not None and shape.top is not None:
                if (shape.left + shape.width > slide_w_emu + Inches(0.1) or
                        shape.top + shape.height > slide_h_emu + Inches(0.1)):
                    issues.append(ValidationIssue(
                        slide_index=slide_idx,
                        severity=ValidationSeverity.ERROR,
                        category="out_of_bounds",
                        message=f"Shape '{shape.name}' extends beyond slide bounds",
                    ))

        # Check for text that leaves the right of the slide empty
        right_edges = [s.left + s.width for s in shapes if s.left is not None and s.width is not None]
        if right_edges and max(right_edges) < 0.75 * slide_w_emu:
            issues.append(ValidationIssue(
                slide_index=slide_idx,
                severity=ValidationSeverity.WARNING,
                category="unused_width",
                message=f"Nothing on slide {slide_idx} reaches its right quarter",
            ))

        # Check for lines of text drawn over each other
        for shape in shapes:
            if shape.has_text_frame and any(
                isinstance(p.line_spacing, Length) and r.font.size and r.font.size > p.line_spacing
                for p in shape.text_frame.paragraphs for r in p.runs
            ):
                issues.append(ValidationIssue(
                    slide_index=slide_idx,
                    severity=ValidationSeverity.WARNING,
                    category="line_overlap",
                    message=f"Line spacing of '{shape.name}' is smaller than its text",
                ))

        # Check for empty text placeholders
        for shape in shapes:
            if shape.has_text_frame:
                text = shape.text_frame.text.strip()
                if not text and _is_placeholder_title(shape):
                    issues.append(ValidationIssue(
                        slide_index=slide_idx,
                        severity=ValidationSeverity.WARNING,
                        category="empty_placeholder",
                        message=f"Title placeholder is empty on slide {slide_idx}",
                    ))

        # Check for inconsistent font sizes
        font_sizes = set()
        for shape in shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    for run in para.runs:
                        if run.font.size:
                            font_sizes.add(run.font.size)
        if len(font_sizes) > 5:
            issues.append(ValidationIssue(
                slide_index=slide_idx,
                severity=ValidationSeverity.INFO,
                category="font_inconsistency",
                message=(
                    f"Slide {slide_idx} uses {len(font_sizes)} different font sizes "
                    f"(may look inconsistent)"
                ),
            ))

        # Check for missing speaker notes
        has_notes = False
        try:
            if slide.has_notes_slide:
                if slide.notes_slide.notes_text_frame.text.strip():
                    has_notes = True
        except Exception:
            pass
        if not has_notes:
            issues.append(ValidationIssue(
                slide_index=slide_idx,
                severity=ValidationSeverity.INFO,
                category="missing_notes",
                message=f"Slide {slide_idx} has no speaker notes",
            ))

    has_errors = any(i.severity == ValidationSeverity.ERROR for i in issues)
    n_warnings = sum(1 for i in issues if i.severity == ValidationSeverity.WARNING)
    n_info = sum(1 for i in issues if i.severity == ValidationSeverity.INFO)

    if has_errors:
        summary = f"FAILED: {len(issues)} issue(s) found including errors"
    elif n_warnings:
        summary = f"PASSED with {n_warnings} warning(s) and {n_info} info item(s)"
    else:
        summary = f"PASSED: {n_info} informational item(s) only"

    report = IntegrityReport(
        filename=fname,
        slide_count=len(prs.slides),
        issues=issues,
        passed=not has_errors,
        summary=summary,
    )
    return report.model_dump_json(indent=2)


def _shapes_overlap(shape_a, shape_b) -> bool:
    """Check if two shapes have overlapping bounding boxes."""
    try:
        a_left = shape_a.left
        a_top = shape_a.top
        a_right = a_left + shape_a.width
        a_bottom = a_top + shape_a.height

        b_left = shape_b.left
        b_top = shape_b.top
        b_right = b_left + shape_b.width
        b_bottom = b_top + shape_b.height

        if a_left is None or b_left is None:
            return False

        return not (a_right <= b_left or b_right <= a_left or
                    a_bottom <= b_top or b_bottom <= a_top)
    except (TypeError, AttributeError):
        return False
