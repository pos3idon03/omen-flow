"""Native charts of Word as XML, with their numbers in a workbook inside, so that a person can edit them."""

from __future__ import annotations

import io
from xml.sax.saxutils import escape

import openpyxl

from word_mcp.designer import figures, fitting
from word_mcp.designer.theme import WHITE, Theme

KINDS = ("column", "bar", "stacked", "line", "pie")
SIZE = 10  # points, of the words
_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
_NAMES = {"lt1": "bg1", "dk1": "tx1", "dk2": "tx2", "lt2": "bg2"}


def colors(t: Theme) -> list[str]:
    return [t.main, t.soft, t.accent, t.mute, t.night, t.dark]


def workbook(labels: list[str], series: list[tuple[str, list[float]]]) -> bytes:
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Data"
    for column, words in enumerate(["", *(name for name, _ in series)], 1):
        sheet.cell(1, column, words).data_type = "s"  # a text that begins with = is no formula
    for row, label in enumerate(labels, 2):
        sheet.cell(row, 1, label).data_type = "s"
        for column, (_, values) in enumerate(series, 2):
            sheet.cell(row, column, values[row - 2])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def told(title: str, labels: list[str], series: list[tuple[str, list[float]]], language: str, unit: str) -> str:
    """The chart in words, for who cannot see it."""
    places = figures.decimals([v for _, values in series for v in values], unit)
    return f"{title}. " + "; ".join(
        f"{name}: " + ", ".join(f"{label} {figures.written(v, language, unit, places)}" for label, v in zip(labels, values))
        for name, values in series)


def labels_fit(labels: list[str], width: float, font: str) -> bool:
    """Whether the labels below columns stand in at most three lines, without a broken word. ``width`` in points."""
    slot = (width * 0.92 / len(labels) - 4) / 72
    return all(fitting.lines(label, SIZE, slot, font) <= 3 for label in labels)


def _values_fit(kind: str, series: list, width: float, height: float, shown: list[str], font: str) -> bool:
    """Whether each number can stand at its bar or point. The axis shows the numbers when not."""
    count, every = len(series[0][1]), len(series)
    if kind == "line":
        return every == 1 and max(fitting.width(one, SIZE, font, True) for one in shown) * 72 < width * 0.92 / count
    if kind == "stacked":
        values = [v for _, amounts in series for v in amounts]
        share = min(values) / max(sum(amounts[i] for _, amounts in series) for i in range(count))
        return share * (height - 50) > SIZE * 1.2 and _wide(shown, font) < width * 0.92 / count / 1.5
    slot = (height * 0.85 if kind == "bar" else width * 0.92) / count / (every + 0.6)
    return (SIZE * 1.2 if kind == "bar" else _wide(shown, font)) < slot * (1.15 if every == 1 else 1)


def _wide(shown: list[str], font: str) -> float:
    return max(fitting.width(one, SIZE, font, True) for one in shown) * 72


def _number_room(kind: str, values: list[float], shown: list[str], font: str) -> tuple[float, float]:
    """What the numbers take beyond the longest negative and the longest positive bar, in points."""
    def need(some: list[str]) -> float:
        return (_wide(some, font) + 8 if kind == "bar" else SIZE * 1.25 + 6) if some else 0
    return need([one for one, v in zip(shown, values) if v < 0]), need([one for one, v in zip(shown, values) if v >= 0])


def chart_xml(kind: str, labels: list[str], series: list[tuple[str, list[float]]], t: Theme, language: str, unit: str,
              width: float, height: float, book: str, highlight: str | None = None) -> str:
    """``width`` and ``height`` in points. ``highlight`` is the one label that stands out."""
    names = {color: _NAMES.get(slot, slot) for slot, color in reversed(t.slots().items())}
    values = [v for _, amounts in series for v in amounts]
    form = escape(figures.office_format(values, language, unit), {'"': "&quot;"})
    shown = [figures.written(v, language, unit, figures.decimals(values, unit)) for v in values]

    def paint(color: str) -> str:
        return f'<a:solidFill>{f"<a:schemeClr val={chr(34)}{names[color]}{chr(34)}/>" if color in names else f"<a:srgbClr val={chr(34)}{color}{chr(34)}/>"}</a:solidFill>'

    def words(size: float, color: str, bold: bool = False, wrap: str = "") -> str:
        return (f'<c:txPr><a:bodyPr rot="0"{wrap}/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="{size * 100:.0f}" b="{int(bold)}">{paint(color)}'
                f'<a:latin typeface="{t.font}"/></a:defRPr></a:pPr><a:endParaRPr lang="{language}"/></a:p></c:txPr>')

    def points(entries: list, number: bool) -> str:
        inner = "".join(f'<c:pt idx="{i}"><c:v>{escape(str(entry))}</c:v></c:pt>' for i, entry in enumerate(entries))
        form_code = "<c:formatCode>General</c:formatCode>" if number else ""
        return f'{form_code}<c:ptCount val="{len(entries)}"/>{inner}'

    ink, quiet = t.readable(t.text, WHITE), t.readable(t.mute, WHITE)
    look, last = colors(t), len(labels) + 1
    if len(series) == 2 and kind in ("column", "bar"):  # the second is the newer one, or what is compared with the first
        look[:2] = look[1::-1]
    below, above = _number_room(kind, values, shown, t.font)
    if kind == "bar":  # how long the longest bar may be, with its number
        length = width - min(max(fitting.width(label, SIZE, t.font) for label in labels) * 72, width * 0.45) - 8
    else:
        length = height - (70 if len(series) > 1 else 50)  # without the labels and the legend
    direct = (kind != "pie" and _values_fit(kind, series, width, height, shown, t.font)
              and (kind == "stacked" or below + above <= length * 0.7))
    parts = []
    for k, (name, amounts) in enumerate(series):
        column, color = "BCDEFG"[k], look[k]
        if kind == "line":
            line = f'<c:spPr><a:ln w="31750" cap="rnd">{paint(color)}<a:round/></a:ln></c:spPr>'
            line += f'<c:marker><c:symbol val="circle"/><c:size val="7"/><c:spPr>{paint(color)}<a:ln>{paint(color)}</a:ln></c:spPr></c:marker>'
        elif kind == "pie":
            line = f'<c:spPr><a:ln w="19050">{paint(WHITE)}</a:ln></c:spPr>'
        else:
            base = t.soft if highlight else color
            line = f'<c:spPr>{paint(base)}</c:spPr><c:invertIfNegative val="0"/>'
        own = {i: look[i] for i in range(len(labels))} if kind == "pie" else {labels.index(highlight): t.main} if highlight else {}
        if kind != "line":
            line += "".join(
                f'<c:dPt><c:idx val="{i}"/>{"" if kind == "pie" else "<c:invertIfNegative val=%s0%s/>" % (chr(34), chr(34))}<c:bubble3D val="0"/>'
                f"<c:spPr>{paint(c)}{f'<a:ln w={chr(34)}19050{chr(34)}>{paint(WHITE)}</a:ln>' if kind == 'pie' else ''}</c:spPr></c:dPt>"
                for i, c in own.items())
        if direct:
            place = {"line": "t", "stacked": "ctr"}.get(kind, "outEnd")
            on = t.readable(ink, color) if kind == "stacked" else ink
            line += (f'<c:dLbls><c:numFmt formatCode="{form}" sourceLinked="0"/><c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr>'
                     f'{words(SIZE, on, True, ' wrap="none"')}<c:dLblPos val="{place}"/><c:showLegendKey val="0"/><c:showVal val="1"/><c:showCatName val="0"/>'
                     '<c:showSerName val="0"/><c:showPercent val="0"/><c:showBubbleSize val="0"/></c:dLbls>')
        parts.append(
            f'<c:ser><c:idx val="{k}"/><c:order val="{k}"/><c:tx><c:strRef><c:f>Data!${column}$1</c:f><c:strCache>{points([name], False)}'
            f'</c:strCache></c:strRef></c:tx>{line}<c:cat><c:strRef><c:f>Data!$A$2:$A${last}</c:f><c:strCache>{points(labels, False)}'
            f'</c:strCache></c:strRef></c:cat><c:val><c:numRef><c:f>Data!${column}$2:${column}${last}</c:f><c:numCache>'
            f'{points(amounts, True)}</c:numCache></c:numRef></c:val>{"<c:smooth val=%s0%s/>" % (chr(34), chr(34)) if kind == "line" else ""}</c:ser>')
    axes = '<c:axId val="111"/><c:axId val="222"/>'
    if kind == "pie":
        plot = ('<c:layout><c:manualLayout><c:layoutTarget val="inner"/><c:xMode val="edge"/><c:yMode val="edge"/><c:x val="0.02"/>'
                '<c:y val="0.02"/><c:w val="0.96"/><c:h val="0.96"/></c:manualLayout></c:layout>'
                f'<c:pieChart><c:varyColors val="1"/>{"".join(parts)}<c:firstSliceAng val="0"/></c:pieChart>')
    else:
        if kind == "line":
            plot = f'<c:lineChart><c:grouping val="standard"/><c:varyColors val="0"/>{"".join(parts)}<c:marker val="1"/>{axes}</c:lineChart>'
        else:
            plot = (f'<c:barChart><c:barDir val="{"bar" if kind == "bar" else "col"}"/><c:grouping val="{"stacked" if kind == "stacked" else "clustered"}"/>'
                    f'<c:varyColors val="0"/>{"".join(parts)}<c:gapWidth val="{60 if len(series) > 1 else 70}"/>'
                    f'<c:overlap val="{100 if kind == "stacked" else 0}"/>{axes}</c:barChart>')
        plot = f"<c:layout/>{plot}{_axes(kind, values, (below, above, length), form, direct, paint, words, ink, quiet, t.soft)}"
    legend = f'<c:legend><c:legendPos val="t"/><c:overlay val="0"/>{words(SIZE, ink)}</c:legend>' if len(series) > 1 else ""
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><c:chartSpace xmlns:c="{_C}" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><c:date1904 val="0"/>'
            f'<c:roundedCorners val="0"/><c:chart><c:autoTitleDeleted val="1"/><c:plotArea>{plot}<c:spPr><a:noFill/></c:spPr></c:plotArea>'
            f'{legend}<c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/></c:chart><c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr>'
            f'<c:externalData r:id="{book}"><c:autoUpdate val="0"/></c:externalData></c:chartSpace>')


def _axes(kind, values, room, form, direct, paint, words, ink, quiet, soft) -> str:
    """The axis of the labels, and that of the numbers, which is hidden when the numbers stand at the bars."""
    low, high = min(values), max(values)
    limits = ""
    if direct:
        # A flat line shows its way, and never more than 60% is cut off.
        base = max(0, min(low * 0.6, 2 * low - high)) if kind == "line" and low > 0 else min(0, low)
        top = max(0, high)
        if kind != "stacked" and top > base:  # the numbers stay in the chart, and clear of the labels
            below, above, length = room
            point = (top - base) / (length - below - above)
            limits = f'<c:max val="{top + above * point:g}"/><c:min val="{base - below * point:g}"/>'
    elif low >= 0:
        limits = '<c:min val="0"/>'
    lying = kind == "bar"
    grid = "" if direct else f'<c:majorGridlines><c:spPr><a:ln w="6350">{paint(soft)}</a:ln></c:spPr></c:majorGridlines>'
    return (
        f'<c:catAx><c:axId val="111"/><c:scaling><c:orientation val="{"maxMin" if lying else "minMax"}"/></c:scaling><c:delete val="0"/>'
        f'<c:axPos val="{"l" if lying else "b"}"/><c:numFmt formatCode="General" sourceLinked="0"/><c:majorTickMark val="none"/>'
        f'<c:minorTickMark val="none"/><c:tickLblPos val="low"/><c:spPr><a:ln w="9525">{paint(quiet)}</a:ln></c:spPr>{words(SIZE, ink)}'
        '<c:crossAx val="222"/><c:crosses val="autoZero"/><c:auto val="1"/><c:lblAlgn val="ctr"/><c:lblOffset val="100"/>'
        f'<c:noMultiLvlLbl val="0"/></c:catAx><c:valAx><c:axId val="222"/><c:scaling><c:orientation val="minMax"/>{limits}</c:scaling>'
        f'<c:delete val="{int(direct)}"/><c:axPos val="{"b" if lying else "l"}"/>{grid}<c:numFmt formatCode="{form}" sourceLinked="0"/>'
        '<c:majorTickMark val="none"/><c:minorTickMark val="none"/><c:tickLblPos val="nextTo"/>'
        f'<c:spPr><a:ln><a:noFill/></a:ln></c:spPr>{words(SIZE - 1, quiet)}<c:crossAx val="111"/>'
        f'<c:crosses val="{"max" if lying else "autoZero"}"/></c:valAx>')
