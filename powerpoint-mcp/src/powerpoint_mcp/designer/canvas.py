"""Draws on one slide, in inches: text that fits, boxes, pictures, tables and native charts."""

from __future__ import annotations

import hashlib
import io
import re
from collections.abc import Callable
from contextlib import contextmanager

from pptx.chart.data import CategoryChartData
from pptx.chart.xlsx import CategoryWorkbookWriter
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION, XL_TICK_LABEL_POSITION, XL_TICK_MARK
from pptx.enum.dml import MSO_LINE, MSO_THEME_COLOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from pptx.util import Inches, Pt, lazyproperty
from xlsxwriter import Workbook

from powerpoint_mcp.designer import figures, fitting
from powerpoint_mcp.designer.pictures import PictureError, Source, check
from powerpoint_mcp.designer.theme import WHITE, Theme, is_dark

WIDTH, HEIGHT = 13.333, 7.5
LEFT, ROOM = 0.75, 11.83  # the margin, and the width between the margins

SLOTS = {
    "lt1": MSO_THEME_COLOR.BACKGROUND_1, "dk1": MSO_THEME_COLOR.TEXT_1, "dk2": MSO_THEME_COLOR.TEXT_2,
    "lt2": MSO_THEME_COLOR.BACKGROUND_2, **{f"accent{i}": MSO_THEME_COLOR[f"ACCENT_{i}"] for i in range(1, 7)},
}
SHAPES = {
    "rect": MSO_SHAPE.RECTANGLE, "round": MSO_SHAPE.ROUNDED_RECTANGLE, "circle": MSO_SHAPE.OVAL,
    "arch": MSO_SHAPE.ROUND_2_SAME_RECTANGLE, "leaf": MSO_SHAPE.ROUND_2_DIAG_RECTANGLE,
    "arrow": MSO_SHAPE.PENTAGON, "chevron": MSO_SHAPE.CHEVRON, "wedge": MSO_SHAPE.RIGHT_TRIANGLE,
    "cross": MSO_SHAPE.CROSS, "heart": MSO_SHAPE.HEART, "ring": MSO_SHAPE.DONUT,
    "dome": MSO_SHAPE.RECTANGLE, "quarter": MSO_SHAPE.RECTANGLE,  # these two get an outline of our own
}
_OUTLINES = {  # an upper half and an upper left quarter of an ellipse, which PowerPoint has no shape for
    "dome": ('w="2" h="1"', 10800000, 10800000, ""),
    "quarter": ('w="1" h="1"', 10800000, 5400000, '<a:lnTo><a:pt x="1" y="1"/></a:lnTo>'),
}
_ALIGN = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}
_ANCHOR = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE, "bottom": MSO_ANCHOR.BOTTOM}
_CHARTS = {
    "bar": XL_CHART_TYPE.BAR_CLUSTERED, "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
    "stacked": XL_CHART_TYPE.COLUMN_STACKED, "line": XL_CHART_TYPE.LINE_MARKERS, "pie": XL_CHART_TYPE.PIE,
}
CHART_KINDS = tuple(_CHARTS)
_NO_TABLE_STYLE = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"
_CELL, _SMALLEST_TABLE = 0.14, 11  # the margin in a cell of a table, and the least size of its words
_BULLET = 0.25  # how far the words of a bullet stand in


class _PlainWorkbook(CategoryWorkbookWriter):
    """Names that begin with "=" or "http" stay texts, and become no formulas or links."""

    @contextmanager
    def _open_worksheet(self, xlsx_file):
        with Workbook(xlsx_file, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}) as book:
            yield book, book.add_worksheet()


class _ChartData(CategoryChartData):
    @lazyproperty
    def _workbook_writer(self):
        return _PlainWorkbook(self)


class Canvas:
    def __init__(self, slide, theme: Theme, language: str, pictures: Source, report: Callable[[str], None]):
        self.slide = slide
        self.theme = theme
        self.language = language
        self.report = report
        self.used: dict[str, str] = {}  # the pictures of this slide: name and hash of what lies in the file
        self._pictures = pictures
        self._slots: dict[str, MSO_THEME_COLOR] = {}
        for slot, color in theme.slots().items():
            self._slots.setdefault(color, SLOTS[slot])

    # -- colours ------------------------------------------------------------------------------------------------

    def _paint(self, target, color: str) -> None:
        if color in self._slots:
            target.theme_color = self._slots[color]
        else:
            target.rgb = RGBColor.from_string(color)

    def _fill(self, fill, color: str) -> None:
        fill.solid()
        self._paint(fill.fore_color, color)

    # -- text ---------------------------------------------------------------------------------------------------

    def size_for(self, texts: list[str | None], w: float, h: float, largest: int, smallest: int,
                 bold: bool = False) -> int:
        """One size at which all these texts fit their boxes, so that what stands side by side looks alike."""
        sizes = [fitting.best_size(t.split("\n"), w, h, largest, smallest, self.theme.font, bold) for t in texts if t]
        return min((s or smallest for s in sizes), default=largest)

    def size_of_list(self, items: list[str], w: float, h: float, largest: int, smallest: int, gap: float) -> int:
        """The same for the items of one list, which share a box."""
        return fitting.best_size(items, w - _BULLET, h, largest, smallest, self.theme.font, gap=gap) or smallest

    def text(self, value: str | None, x: float, y: float, w: float, h: float, size: int, *, least: int | None = None,
             bold: bool = False, color: str | None = None, on: str = WHITE, align: str = "left", valign: str = "top",
             name: str = "text", gap: float = 0, title: bool = False, upright: bool = False) -> None:
        """``title`` takes the font of the titles. ``upright`` turns the text, which then reads from the bottom up."""
        if value:
            value = re.sub(r"^-(?=[\d.,$€£])", "−", value)  # a real minus, as wide as the plus
            frame = self._text_box(x, y, w, h, name)
            if upright:
                frame._txBody.bodyPr.set("vert", "vert270")
                w, h = h, w
            self._write(frame, value.split("\n"), w, h, size, least or min(size, 14), name, bold=bold, color=color,
                        on=on, align=align, valign=valign, gap=gap, title=title)

    def height(self, texts: list[str | None], w: float, most: float, size: int, bold: bool = False) -> float:
        """The height of the tallest of these texts, at most ``most``: only a text that is too long is a problem then."""
        return max((min(most, fitting.height(t.split("\n"), size, w, self.theme.font, bold) + 0.05) for t in texts if t), default=0)

    def bullets(self, items: list[str], x: float, y: float, w: float, h: float, size: int, *, least: int,
                on: str = WHITE, name: str = "items", gap: float = 0) -> None:
        self._write(self._text_box(x, y, w, h, name), items, w, h, size, least, name, on=on, gap=gap, indent=_BULLET)

    def _text_box(self, x, y, w, h, name):
        box = self.slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        box.name = f"Text: {name}"
        return box.text_frame

    def title(self, value: str, largest: int, least: int, on: str = WHITE, low: bool = False) -> None:
        """Goes into the real title of the layout, which has the place."""
        shape = self.slide.shapes.title
        size = self._write(
            shape.text_frame, value.split("\n"), shape.width / Inches(1), shape.height / Inches(1), largest + 4 * bool(self.theme.title_font),
            least, "title", bold=self.theme.heavy, color=self.theme.ink(on), on=on, title=True, valign="bottom" if low else "top")
        self.title_height = fitting.height(
            value.split("\n"), size, shape.width / Inches(1), self.theme.title_font or self.theme.font, self.theme.heavy)

    def move_title(self, down: float) -> None:
        shape = self.slide.shapes.title
        shape.left, shape.top, shape.width, shape.height = shape.left, shape.top + Inches(down), shape.width, shape.height

    def quote_mark(self, x: float, y: float, size: float, on: str) -> None:
        """Two drops that open a quote in any language."""
        with self.group("Quote mark"):
            for i in (0, 1):
                self.box(x + i * size * 1.12, y, size, size * 1.2, self.theme.accent if self.theme.accent != on else WHITE, "quarter")

    def behind_title(self) -> None:
        """What is drawn so far goes under the title."""
        title = self.slide.shapes.title._element
        title.getparent().append(title)

    def source(self, value: str | None, w: float = 11, on: str = WHITE) -> None:
        self.text(value, LEFT, 6.8, w, 0.45, 12, least=10, on=on, name="source", valign="middle",
                  color=self.theme.faint(on))

    def _write(self, frame, paragraphs: list[str], w: float, h: float, size: int, least: int, name: str, *,
               bold=False, color=None, on=WHITE, align="left", valign="top", gap=0.0, indent=0.0, title=False) -> int:
        font = title and self.theme.title_font or self.theme.font
        fit = fitting.best_size(paragraphs, w - indent, h, size, least, font, bold, gap)
        if fit is None:
            whole = "\n".join(paragraphs)
            room = fitting.longest(whole, w - indent, h, least, font, bold, gap)
            self.report(f'"{name}" is too long ({len(whole)} characters). Use at most {room}.' if room > 2 else
                        f'there is no room for "{name}". Use fewer rows or blocks, or shorter texts.')
            fit = least
        paragraphs = [fitting.joined(words, fit, w - indent, font, bold) for words in paragraphs]
        frame.word_wrap, frame.auto_size = True, MSO_AUTO_SIZE.NONE
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        if len(paragraphs) == 1 and not indent:
            spare = Inches(w - fitting.balanced(paragraphs[0], fit, w, font, bold))
            if align != "right":
                frame.margin_right = spare // (2 if align == "center" else 1)
            if align != "left":
                frame.margin_left = spare // (2 if align == "center" else 1)
        frame.vertical_anchor = _ANCHOR[valign]
        for number, words in enumerate(paragraphs):
            paragraph = frame.paragraphs[0] if number == 0 else frame.add_paragraph()
            paragraph.alignment = _ALIGN[align]
            if gap and number:
                paragraph.space_before = Pt(round(gap * fit, 1))
            if indent:
                properties = paragraph._p.get_or_add_pPr()
                properties.set("marL", str(Inches(indent)))
                properties.set("indent", str(-Inches(indent)))
                properties.append(parse_xml(f'<a:buFont {nsdecls("a")} typeface="Arial"/>'))
                properties.append(parse_xml(f'<a:buChar {nsdecls("a")} char="•"/>'))
            self._run(paragraph, words, fit, bold, color, on)
            if title and self.theme.title_font:
                paragraph.runs[0].font.name = "+mj-lt"  # the font of the titles in the theme
        return fit

    def _run(self, paragraph, words: str, size: int, bold: bool, color: str | None, on: str) -> None:
        run = paragraph.add_run()
        run.text = words
        run.font.size, run.font.bold = Pt(size), bold
        run._r.get_or_add_rPr().set("lang", self.language)
        self._paint(run.font.color, self.theme.readable(color or self.theme.body(on), on, large=size >= 18 or bold and size >= 14))

    # -- boxes --------------------------------------------------------------------------------------------------

    def box(self, x: float, y: float, w: float, h: float, color: str, shape: str = "rect", *,
            radius: float | None = None, frame: str | None = None, dash: bool = True, flip: str = "", turn: float = 0) -> None:
        """``radius`` is that of the mood when it is left out. ``flip`` is "h", "v" or both, ``turn`` in degrees."""
        radius = self.theme.radius if radius is None else radius
        if shape == "round" and not radius:
            shape = "rect"
        drawn = self.slide.shapes.add_shape(SHAPES[shape], Inches(x), Inches(y), Inches(w), Inches(h))
        drawn._element.remove(drawn._element.find(qn("p:style")))  # no line and no shadow of the theme
        self._fill(drawn.fill, color)
        if shape in ("round", "arch", "leaf"):
            drawn.adjustments[0] = min(0.5, radius / min(w, h))
        if shape in ("arrow", "chevron"):
            drawn.adjustments[0] = min(0.5, 0.3 / h)
        if shape in _OUTLINES:
            self._outline(drawn, *_OUTLINES[shape])
        for way in flip:
            drawn._element.spPr.find(qn("a:xfrm")).set(f"flip{way.upper()}", "1")
        drawn.rotation = turn
        if frame:
            self._paint(drawn.line.color, frame)
            drawn.line.width, drawn.line.dash_style = Pt(1), MSO_LINE.DASH if dash else MSO_LINE.SOLID

    @staticmethod
    def _outline(drawn, size: str, start: int, swing: int, rest: str) -> None:
        old = drawn._element.spPr.find(qn("a:prstGeom"))
        old.addprevious(parse_xml(
            f'<a:custGeom {nsdecls("a")}><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/>'
            f'<a:pathLst><a:path {size}><a:moveTo><a:pt x="0" y="1"/></a:moveTo><a:arcTo wR="1" hR="1" stAng="{start}" '
            f'swAng="{swing}"/>{rest}<a:close/></a:path></a:pathLst></a:custGeom>'))
        old.getparent().remove(old)

    def block(self, x: float, y: float, w: float, h: float, on: str, shape: str = "round") -> None:
        """One of some blocks side by side. A white one gets a fine frame."""
        self.box(x, y, w, h, on, shape, frame=self.theme.soft if on == WHITE else None, dash=False)

    def panel(self, x: float, y: float, w: float, h: float, on: str) -> None:
        """The ground of a block. A white one is only a fine line above it."""
        if on == WHITE:
            self.box(x, y, w, 0.02, self.theme.dark)
        else:
            self.box(x, y, w, h, on, "round")

    @contextmanager
    def group(self, name: str):
        """What is drawn inside becomes one object, which a person moves as a whole and a screen reader skips."""
        shapes = self.slide.shapes
        before = len(shapes)
        yield
        if drawn := list(shapes)[before:]:
            group = shapes.add_group_shape(drawn)
            group.name = name
            group._element.nvGrpSpPr.cNvPr.append(parse_xml(
                f'<a:extLst {nsdecls("a")}><a:ext uri="{{C183D7F6-B498-43B3-948B-1728B52AA6E4}}">'
                '<adec:decorative xmlns:adec="http://schemas.microsoft.com/office/drawing/2017/decorative" val="1"/>'
                "</a:ext></a:extLst>"))

    # -- pictures -----------------------------------------------------------------------------------------------

    def picture(self, name: str, alt: str, x: float, y: float, w: float, h: float, whole: bool = False,
                shape: str | None = None, middle: bool = False) -> None:
        """Fills the box and cuts off what stands out. ``whole`` shows all of it, as a logo needs, at the left or in
        the ``middle``. ``shape`` cuts it out, for a portrait."""
        try:
            found = check(self._pictures(name), name)
        except PictureError as exc:
            return self.report(str(exc))
        self.used[name] = hashlib.sha1(found.blob).hexdigest()
        wide, place = found.width / found.height, w / h
        if whole:
            fit_w, fit_h = (w, w / wide) if wide > place else (h * wide, h)
            x, y, w, h = x + (w - fit_w) / 2 * middle, y + (h - fit_h) / 2, fit_w, fit_h
        drawn = self.slide.shapes.add_picture(io.BytesIO(found.blob), Inches(x), Inches(y), Inches(w), Inches(h))
        if shape:
            drawn.auto_shape_type = SHAPES[shape]
            if shape == "round":
                drawn._element.spPr.find(qn("a:prstGeom")).find(qn("a:avLst")).append(parse_xml(
                    f'<a:gd {nsdecls("a")} name="adj" fmla="val {int(self.theme.radius / min(w, h) * 100000)}"/>'))
        if not whole and wide > place:
            drawn.crop_left = drawn.crop_right = (1 - place / wide) / 2
        elif not whole:
            drawn.crop_top = drawn.crop_bottom = (1 - wide / place) / 2
        drawn._element.nvPicPr.cNvPr.set("descr", alt)

    # -- tables -------------------------------------------------------------------------------------------------

    def _table_fit(self, columns: list[str], rows: list[list[str]], w: float) -> tuple[list[float], Callable[[int], list[float]]]:
        """The widths of the columns, and the heights of the rows at a size."""
        cells, font = [columns, *rows], self.theme.font
        need = [max(fitting.width(row[i], 14, font, True) for row in cells) + 3 * _CELL for i in range(len(columns))]
        need = [min(max(n, w * 0.09), w * 0.45) for n in need]
        widths = [n * w / sum(need) for n in need]

        def heights(size: int) -> list[float]:
            return [max(fitting.height(cell.split("\n"), size, widths[i] - 2 * _CELL, font, not r or not i)
                        for i, cell in enumerate(row)) + 0.8 * size / 72 for r, row in enumerate(cells)]

        return widths, heights

    def least_table(self, columns: list[str], rows: list[list[str]], w: float) -> float:
        """The least height in which ``table`` can draw it."""
        return sum(self._table_fit(columns, rows, w)[1](_SMALLEST_TABLE))

    def table(self, columns: list[str], rows: list[list[str]], right: list[bool], x: float, y: float, w: float,
              h: float, on: str, name: str) -> None:
        cells, pad = [columns, *rows], _CELL
        widths, heights = self._table_fit(columns, rows, w)
        size = next((s for s in range(16, _SMALLEST_TABLE - 1, -1) if sum(heights(s)) <= h), None)
        if size is None:
            size = _SMALLEST_TABLE
            self.report(f'"{name}" is a table too large for its place. Use fewer rows, columns or words, '
                        "or give it a row of its own.")
        tall = heights(size)
        spare = min(max(0, h - sum(tall)) / len(tall), 0.42)
        drawn = self.slide.shapes.add_table(
            len(cells), len(columns), Inches(x), Inches(y), Inches(w), Inches(min(h, sum(tall) + spare * len(tall))))
        drawn.name = "Table"
        drawn._element.nvGraphicFramePr.cNvPr.set("descr", ", ".join(columns))
        properties = drawn.table._tbl.tblPr
        properties.set("bandRow", "0")
        properties.find(qn("a:tableStyleId")).text = _NO_TABLE_STYLE
        for i, column in enumerate(widths):
            drawn.table.columns[i].width = Inches(column)
        for r, row in enumerate(cells):
            drawn.table.rows[r].height = Inches(tall[r] + spare)
            for i, words in enumerate(row):
                self._cell(drawn.table.cell(r, i), words, size, pad, right[i], on, header=not r, bold=not r or not i)

    def _cell(self, cell, words, size, pad, right, on, header, bold) -> None:
        cell.margin_left = cell.margin_right = Inches(pad)
        cell.margin_top = cell.margin_bottom = Inches(0.02)
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        ground = self.theme.main if header else on
        for number, line in enumerate(words.split("\n")):
            paragraph = cell.text_frame.paragraphs[0] if number == 0 else cell.text_frame.add_paragraph()
            paragraph.alignment = PP_ALIGN.RIGHT if right else PP_ALIGN.LEFT
            self._run(paragraph, line, size, bold, WHITE if header else None, ground)
        if header:
            self._fill(cell.fill, ground)
        else:
            cell._tc.get_or_add_tcPr().insert(0, parse_xml(
                f'<a:lnB {nsdecls("a")} w="9525"><a:solidFill><a:schemeClr val="accent3"/></a:solidFill></a:lnB>'))

    # -- charts -------------------------------------------------------------------------------------------------

    def chart(self, kind: str, labels: list[str], series: list[tuple[str, list[float]]], x: float, y: float, w: float,
              h: float, *, alt: str, unit: str = "", colors: list[str] | None = None, points: list[str] | None = None,
              largest: int = 22, label_size: int = 15, legend: bool = True, on: str = WHITE, label_room: float = 0,
              name: str = "labels") -> None:
        """A chart of PowerPoint with its numbers inside. ``points`` colours each bar of the only series.

        ``label_room`` is the width of the labels beside lying bars, whose plot then takes the whole height.
        """
        theme = self.theme
        values = [v for _, amounts in series for v in amounts]
        form = figures.office_format(values, self.language, unit)
        content = _ChartData(number_format=form)
        content.categories = labels
        for title, amounts in series:
            content.add_series(title, amounts)
        frame = self.slide.shapes.add_chart(_CHARTS[kind], Inches(x), Inches(y), Inches(w), Inches(h), content)
        frame.name = "Chart"
        frame._element.nvGraphicFramePr.cNvPr.set("descr", self._told(alt, labels, series, unit))
        chart, plot = frame.chart, frame.chart.plots[0]
        chart.has_title = False
        chart.font.name, chart.font.size = theme.font, Pt(13)
        self._paint(chart.font.color, theme.readable(theme.text, on))
        colors = colors or self.series_colors(on)
        chart.has_legend = legend and kind != "pie" and len(series) > 1
        if chart.has_legend:
            chart.legend.include_in_layout = False
            chart.legend.position = XL_LEGEND_POSITION.BOTTOM

        if kind == "pie":
            for i in range(len(labels)):
                point = plot.series[0].points[i].format
                self._fill(point.fill, colors[i])
                self._paint(point.line.color, on)
            return self._place_plot(chart, 0.02, 0.02, 0.96, 0.96)

        label_size = self._label_size(kind, labels, w, h, label_size, label_room, name)
        self._category_axis(chart.category_axis, label_size, on)
        if min(values) < 0:
            chart.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW
        elif kind != "line":
            chart.value_axis.minimum_scale = 0
        for line, color in zip(plot.series, colors):
            if kind == "line":
                line.smooth = False
                line.format.line.width, line.marker.size = Pt(3), 8
                self._paint(line.format.line.color, color)
                self._paint(line.marker.format.line.color, color)
                self._fill(line.marker.format.fill, color)
            else:
                line.invert_if_negative = False
                self._fill(line.format.fill, color)
        for i, color in enumerate(points or ()):
            self._fill(plot.series[0].points[i].format.fill, color)

        if kind == "bar":  # how long the longest bar may be, with its number
            names = label_room + 0.1 * w if label_room else min(
                max(fitting.width(label, label_size, theme.font) for label in labels), w * 0.45) + 0.1
            length = w - names
        else:
            length = h - (0.75 if len(series) > 1 else 0.35)  # without the labels and the legend
        size = self._value_size(kind, values, series, w, h, largest, unit, length)
        chart.value_axis.has_major_gridlines = size is None
        if size is None:
            self._value_axis(chart.value_axis, form, on)
        else:
            chart.value_axis.visible = False
            low, high = min(values), max(values)
            # A flat line shows its way, and never more than 60% is cut off.
            base = max(0, min(low * 0.6, 2 * low - high)) if kind == "line" and low > 0 else min(0, low)
            top = max(0, high)
            if kind != "stacked" and top > base:  # the numbers stay in the chart, and clear of the labels
                below, above = self._number_room(kind, values, size, unit)
                inch = (top - base) / (length - below - above)
                chart.value_axis.minimum_scale, chart.value_axis.maximum_scale = base - below * inch, top + above * inch
            if kind == "stacked":
                for line, color in zip(plot.series, colors):
                    self._values(line, form, size, color, XL_LABEL_POSITION.CENTER)
            else:
                self._values(plot, form, size, on,
                             XL_LABEL_POSITION.ABOVE if kind == "line" else XL_LABEL_POSITION.OUTSIDE_END)
        if kind != "line":
            plot.gap_width, plot.overlap = 45, 100 if kind == "stacked" else 0
        if kind == "bar":
            chart.category_axis.reverse_order = True  # the first one on top
            chart.value_axis._element.find(qn("c:crosses")).set("val", "max")  # and the axis of the numbers still below
            if label_room:
                self._place_plot(chart, label_room / w, 0, 0.9 - label_room / w, 1)

    def series_colors(self, on: str) -> list[str]:
        t, dark = self.theme, is_dark(on)
        return [t.pale if dark else t.main, t.soft, t.accent, t.mute, t.night, t.main if dark else t.dark]

    def _category_axis(self, axis, size: int, on: str) -> None:
        axis.tick_labels.font.size = Pt(size)
        axis._element.find(qn("c:txPr")).find(qn("a:bodyPr")).set("rot", "0")  # never tilted
        axis.has_major_gridlines = False
        axis.major_tick_mark = XL_TICK_MARK.NONE
        self._paint(axis.format.line.color, self.theme.soft if is_dark(on) else self.theme.mute)

    def _value_axis(self, axis, form: str, on: str) -> None:
        self._paint(axis.major_gridlines.format.line.color, self.theme.mute if is_dark(on) else self.theme.soft)
        axis.major_gridlines.format.line.width = Pt(0.5)
        axis.format.line.fill.background()
        axis.major_tick_mark = XL_TICK_MARK.NONE
        axis.tick_labels.font.size = Pt(12)
        axis.tick_labels.number_format, axis.tick_labels.number_format_is_linked = form, False

    def _values(self, target, form: str, size: int, on: str, position) -> None:
        if hasattr(target, "has_data_labels"):  # a plot needs them turned on, a series has them
            target.has_data_labels = True
        labels = target.data_labels
        labels.show_value = True
        labels.number_format, labels.number_format_is_linked = form, False
        labels.position = position
        labels.font.size, labels.font.bold = Pt(size), True
        labels._element.find(qn("c:txPr")).find(qn("a:bodyPr")).set("wrap", "none")  # else broken at a fifth of the chart
        self._paint(labels.font.color, self.theme.readable(self.theme.text, on, large=size >= 14))

    def _told(self, alt: str, labels, series, unit: str) -> str:
        """The chart in words, for who cannot see it."""
        places = figures.decimals([v for _, amounts in series for v in amounts], unit)
        return f"{alt}. " + "; ".join(f"{title}: " + ", ".join(
            f"{label} {figures.written(v, self.language, unit, places)}" for label, v in zip(labels, amounts))
            for title, amounts in series)

    def _label_size(self, kind, labels, w, h, largest, label_room, name) -> int:
        if kind == "bar":
            slot, tall = (label_room or w * 0.3) - 0.1, h * 0.9 / len(labels)
        else:
            slot, tall = w * 0.92 / len(labels) - 0.05, 0.62
        sizes = [fitting.best_size([label], slot, tall, largest, 10, self.theme.font) for label in labels]
        if None in sizes:
            room = min(fitting.longest(label, slot, tall, 10, self.theme.font)
                       for label, size in zip(labels, sizes) if size is None)
            self.report(f'"{name}": a label is too long. Use at most {room} characters for each, or fewer labels.')
        return min(s or 10 for s in sizes)

    def _number_room(self, kind, values, size, unit) -> tuple[float, float]:
        """What the numbers take beyond the longest negative and the longest positive bar."""
        places = figures.decimals(values, unit)

        def need(some: list[float]) -> float:
            if kind != "bar":
                return size * 1.25 / 72 + 0.08 if some else 0
            return max((fitting.width(figures.written(v, self.language, unit, places), size, self.theme.font, True) + 0.12
                        for v in some), default=0)
        return need([v for v in values if v < 0]), need([v for v in values if v >= 0])

    def _value_size(self, kind, values, series, w, h, largest, unit, length) -> int | None:
        """The size of the numbers at the bars. None when there is no room: the axis shows them then."""
        count, places = len(series[0][1]), figures.decimals(values, unit)
        if kind == "line" and len(series) > 1:
            return None
        tall = length
        if kind == "stacked":
            tall *= min(values) / max(sum(amounts[i] for _, amounts in series) for i in range(count))
        if kind != "bar" and tall < (0.2 if kind == "stacked" else 0.8):
            return None
        widest = max((figures.written(v, self.language, unit, places) for v in values), key=len)
        slot = (h * 0.85 if kind == "bar" else w * 0.92) / count / ((len(series) if kind in ("bar", "column") else 1) + 0.45)
        for size in range(largest if kind == "column" else min(largest, 15), 10, -1):
            need = size * 1.25 / 72 if kind == "bar" else fitting.width(widest, size, self.theme.font, True)
            enough = kind == "stacked" or sum(self._number_room(kind, values, size, unit)) <= length * 0.7
            if enough and need <= slot * (1.1 if len(series) == 1 else 0.95):
                return size
        return None

    @staticmethod
    def _place_plot(chart, x: float, y: float, w: float, h: float) -> None:
        """Where the bars or the pie stand, as shares of the chart."""
        area = chart._chartSpace.find(qn("c:chart")).find(qn("c:plotArea"))
        for old in area.findall(qn("c:layout")):
            area.remove(old)
        area.insert(0, parse_xml(
            f'<c:layout {nsdecls("c")}><c:manualLayout><c:layoutTarget val="inner"/><c:xMode val="edge"/>'
            f'<c:yMode val="edge"/><c:x val="{x:.4f}"/><c:y val="{y:.4f}"/><c:w val="{w:.4f}"/><c:h val="{h:.4f}"/>'
            "</c:manualLayout></c:layout>"))
