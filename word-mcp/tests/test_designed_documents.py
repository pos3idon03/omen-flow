"""Documents from a plan: they are drawn well for any topic, or the model hears all that is wrong.

Run from word-mcp/:
    pip install pytest . && python -m pytest tests
"""

import asyncio
import io
import json
import os
import re
import sys
import threading
import time
import zipfile
from pathlib import Path

import openpyxl
import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import qn
from docx.shared import Mm
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from word_mcp import document_manager, schemas, utils  # noqa: E402
from word_mcp.designer import document, fields, fitting, pictures  # noqa: E402
from word_mcp.designer.flow import Flow  # noqa: E402
from word_mcp.designer.illustrations import ILLUSTRATIONS  # noqa: E402
from word_mcp.designer.parts import FIRST, PARTS  # noqa: E402
from word_mcp.designer.plan import check_plan, describe  # noqa: E402
from word_mcp.designer.theme import MOODS, PALETTES  # noqa: E402

FILE = "document.docx"
WORDS = {
    "el": "Οι τιμές των διαμερισμάτων ανέβηκαν και φέτος στην Αθήνα, ενώ η άνοδος στη Θεσσαλονίκη έγινε πιο ήπια. ",
    "en": "The waiting time of our customers went down this year, while the number of tickets went up again. ",
}
BLOCK = {"type": "title_block"}
CHART = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"


@pytest.fixture(autouse=True)
def workdir(tmp_path, monkeypatch):
    monkeypatch.setattr(utils, "WORKDIR", str(tmp_path))
    Image.new("RGB", (800, 400), "navy").save(tmp_path / "photo.png")
    return tmp_path


def sample(kind, language, most=True, name=""):
    """A value for a field, as long as the model is told that it may be."""
    if isinstance(kind, fields.Fields):
        return {key: sample(inner, language, most, key) for key, inner in kind.fields.items()
                if not isinstance(inner, fields.LabelOf) and (most or not inner.optional)}
    if isinstance(kind, fields.Items):
        count = min(kind.highest, 40) if most else kind.lowest
        return [sample(kind.of, language, most, f"{name}{i}") for i in range(count)]
    if isinstance(kind, fields.Number):
        return min(kind.highest, 42.5)
    if isinstance(kind, fields.Choice):
        return kind.options[0]
    if isinstance(kind, fields.Flag):
        return True
    if name == "image_path":
        return "photo.png"
    if name == "number":
        return "+888.888.888%"[: kind.limit]
    if name == "unit":
        return "%"
    if name.startswith("labels"):
        return f"{WORDS[language][:9].strip()} {name[6:]}"
    return (WORDS[language] * 20)[: kind.limit if most else 12].strip()


def part(name, language="en", most=True, **rest):
    made = {"type": name, **sample(PARTS[name].fields, language, most)}
    if name == "heading":
        made["level"] = 1
    if name == "two_columns":
        made["sides"] = [{"text": "Words", **side} for side in made["sides"]]
    if name == "table":
        made["rows"] = [row[: len(made["columns"])] for row in made["rows"]]
    return {**made, **rest}


def others():
    """All parts that may stand after the first."""
    return [*(part(name) for name in PARTS if name not in FIRST), part("heading")]


def plan(name, language="en", most=True):
    """The shortest document that may hold this part."""
    heads = [part("heading", language, most)] * 2 if name == "contents" else []
    return [*([] if name in FIRST else [BLOCK]), part(name, language, most), *heads]


def design(*parts, language="en", theme=None, filename=FILE, title="A title", page_size="A4"):
    return document.design_document(filename, title, language, list(parts), theme, page_size)


def made(*parts, **rest):
    said = design(*parts, **rest)
    assert "is ready" in said, said
    return opened()


def opened():
    return Document(utils.workdir_path(FILE))


def problems(*parts, **rest):
    said = design(*parts, **rest)
    assert not Path(utils.workdir_path(FILE)).exists(), said
    return said


def words(element):
    return "".join(one.text or "" for one in element.iter(qn("w:t"))).replace("\u00a0", " ")


def body(doc):
    return doc.element.body


def styles(doc):
    return [one.get(qn("w:val")) for one in body(doc).iter(qn("w:pStyle"))]


def charts(doc):
    return [parse_xml(rel.target_part.blob) for rel in doc.part.rels.values() if rel.reltype.endswith("/chart")]


# -- parts ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("mood", MOODS)
@pytest.mark.parametrize("most", [True, False])
@pytest.mark.parametrize("language", ["el", "en"])
@pytest.mark.parametrize("name", PARTS)
def test_each_part_holds_texts_as_long_as_the_model_is_told(name, language, most, mood):
    asked = plan(name, language, most)
    doc = made(*asked, language=language, theme={"mood": mood, "contact": "Name · 210 000 0000"})
    told = words(body(doc)) + words(doc.sections[0].first_page_header._element)

    def texts(value, key=""):
        if isinstance(value, dict):
            return [one for k, inner in value.items() for one in texts(inner, k)]
        if isinstance(value, list):
            return [one for inner in value for one in texts(inner, key)]
        return [value] if isinstance(value, str) and key not in ("type", "illustration", "image_path", "alt", "chart", "unit") else []
    if name != "chart":  # its words lie in the chart
        for text in texts(asked):
            assert text.strip() in told, text
    width = doc.sections[0].page_width - doc.sections[0].left_margin - doc.sections[0].right_margin
    for table in body(doc).iter(qn("w:tbl")):
        assert sum(int(one.get(qn("w:w"))) for one in table.iter(qn("w:gridCol"))) * 635 <= width + 2000


def test_all_parts_together_open_again_after_a_save():
    doc = made(part("cover"), *others())
    again = io.BytesIO()
    doc.save(again)
    assert len(Document(again).tables) == len(doc.tables) > 4


@pytest.mark.parametrize("name", ILLUSTRATIONS)
def test_each_illustration_is_drawn_in_the_colours_of_the_theme(name):
    for opening in ("cover", "title_block"):
        doc = made({"type": opening, "illustration": name}, theme={"main": "0043FF", "dark": "000E35"})
        blob = next(rel.target_part.blob for rel in doc.part.rels.values() if rel.reltype.endswith("/image"))
        colors = {color for _, color in Image.open(io.BytesIO(blob)).getcolors(1_000_000)}
        assert {(0, 14, 53), (0, 67, 255)} <= colors


def test_a_cover_fills_the_first_page_and_the_text_begins_on_the_next():
    doc = made({"type": "cover", "subtitle": "Why"}, {"type": "paragraph", "text": "First words"})
    first = next(p for p in doc.paragraphs if p.text == "First words")
    assert first.paragraph_format.page_break_before and "cNvPr" in doc.element.xml
    assert doc.sections[0].different_first_page_header_footer and not words(doc.sections[0].first_page_footer._element)
    figures = made({"type": "cover"}, part("figures"))  # a table cannot begin a page by itself
    assert figures.element.xpath("//w:tbl/preceding-sibling::w:p[1]/w:pPr/w:pageBreakBefore")


def test_a_letter_names_its_sender_on_top_and_has_no_number_on_a_single_page():
    doc = made(part("letter_head", most=False, sender=["Example Ltd", "1 Sample Street"]), {"type": "paragraph", "text": "Dear reader,"},
               {"type": "signatures", "people": [{"name": "Alex Sample", "role": "Manager"}]})
    section = doc.sections[0]
    assert "Example Ltd" in words(section.first_page_header._element) and not words(section.first_page_footer._element)
    assert [p.text for p in doc.paragraphs if p.text][-2:] == ["Alex Sample", "Manager"]


def test_details_stand_two_by_two_when_they_are_short():
    rows = [{"label": f"Label {i}", "value": "short"} for i in range(5)]
    assert len(made(BLOCK, {"type": "details", "rows": rows}).tables[1].rows) == 3
    rows[0]["value"] = "long " * 20
    assert len(made(BLOCK, {"type": "details", "rows": rows}).tables[1].rows) == 5


def test_two_boxes_do_not_grow_together():
    doc = made(BLOCK, *[{"type": "callout", "title": "T", "text": "x"}] * 2, {"type": "statement", "text": "y"})
    assert styles(doc)[-7:] == ["CalloutTitle", "Callout", "Gap", "CalloutTitle", "Callout", "Gap", "Statement"]


def test_lists_are_real_and_each_numbered_one_begins_at_one():
    doc = made(BLOCK, *[{"type": "list", "numbered": True, "items": ["a", "b"]}] * 2, {"type": "list", "items": ["a", "b"]})
    numbers = [p._p.pPr.numPr.numId.val for p in doc.paragraphs if p.style.name == "List Number"]
    assert numbers[0] == numbers[1] != numbers[2] == numbers[3]
    starts = doc.part.numbering_part.element.xpath(f'//w:num[@w:numId="{numbers[2]}"]//w:startOverride/@w:val')
    assert starts == ["1"] and styles(doc).count("ListBullet") == 2


# -- what Word needs --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("language, spoken, told", [("el", "el-GR", "Σελίδα 2 από 1"), ("en", "en-GB", "Page 2 of 1"), ("ja", "ja-JP", "2 / 1")])
def test_the_document_speaks_its_language(language, spoken, told):
    doc = made(BLOCK, language=language, theme={"contact": "Name"})
    assert doc.styles.element.xpath("//w:docDefaults//w:lang/@w:val") == [spoken]
    footer = doc.sections[0].footer._element
    assert words(footer) == "Name" + told and "PAGE" in footer.xml and "NUMPAGES" in footer.xml
    assert words(doc.sections[0].header._element) == "A title"


def test_the_page_is_a4_or_letter():
    sizes = [made(BLOCK, page_size=size).sections[0].page_width for size in ("A4", "Letter")]
    assert sizes[0] == pytest.approx(Mm(210), rel=0.001) and sizes[1] == pytest.approx(Mm(215.9), rel=0.001)
    assert '"page_size" must be one of' in design(BLOCK, page_size="A3")


def test_headings_are_real_and_stay_with_the_text_below():
    doc = made(BLOCK, {"type": "heading", "text": "One"}, {"type": "heading", "text": "Two", "level": 2})
    heads = [p for p in doc.paragraphs if p.style.name.startswith("Heading")]
    assert [p.style.name for p in heads] == ["Heading 1", "Heading 2"]
    assert all(p.style.paragraph_format.keep_with_next for p in heads)


def test_rows_stay_whole_and_the_head_of_a_table_is_repeated():
    doc = made(BLOCK, part("table"))
    rows = doc.tables[1]._tbl.tr_lst
    assert all(row.find(f"{qn('w:trPr')}/{qn('w:cantSplit')}") is not None for row in rows)
    assert [row.find(f"{qn('w:trPr')}/{qn('w:tblHeader')}") is not None for row in rows[:2]] == [True, False]


def test_no_empty_paragraph_is_used_as_space():
    """Word itself needs one between two tables and after the last one: it is one point high."""
    doc = made({"type": "cover"}, *others(), {"type": "paragraph", "text": "End"})
    empty = [p for p in doc.paragraphs if not p.text.strip() and not p._p.findall(f".//{qn('w:drawing')}")]
    assert {p.style.name for p in empty} <= {"Gap"}


def test_every_picture_has_a_text_or_is_marked_as_decoration():
    doc = made({"type": "cover"}, part("image"), part("chart"), part("two_columns"))
    for shape in body(doc).iter(qn("wp:docPr")):
        assert shape.get("descr") or "decorative" in shape[0][0][0].tag
    assert "42.5%" in charts_alt(doc)


def charts_alt(doc):
    return next(one.get("descr") for one in body(doc).iter(qn("wp:docPr")) if one.getparent().findall(f".//{CHART}chart"))


# -- contents ---------------------------------------------------------------------------------------------------------


def long_plan(count=12):
    chapter = [{"type": "paragraph", "text": WORDS["en"] * 8}] * 5
    return [{"type": "cover"}, {"type": "contents", "title": "Contents"}, *[
        one for i in range(count) for one in ({"type": "heading", "text": f"Chapter {i}"}, *chapter[: 2 + i % 4])]]


def contents(doc):
    lines = [[one.text for one in link.iter(qn("w:t"))] for link in body(doc).iter(qn("w:hyperlink"))]
    return {line[0]: int(line[-1]) for line in lines}


def test_the_contents_are_a_field_that_is_already_filled():
    doc = made(*long_plan())
    told = contents(doc)
    assert list(told) == [f"Chapter {i}" for i in range(12)]
    assert list(told.values()) == [2, 3, 3, 4, 5, 6, 6, 7, 8, 9, 9, 10]  # read from the PDF that LibreOffice makes
    assert "TOC \\o" in doc.element.xml and "updateFields" not in doc.settings.element.xml  # no question when it opens
    marks = {one.get(qn("w:name")) for one in body(doc).iter(qn("w:bookmarkStart"))}
    assert {link.get(qn("w:anchor")) for link in body(doc).iter(qn("w:hyperlink"))} <= marks


def test_a_chapter_near_the_foot_of_a_page_begins_a_new_one():
    for strict, pages in ((True, 2), (False, 1)):
        flow = Flow(700, strict)
        flow.add([570])
        flow.add([24], 28, 9, keep=True, first="chapter", head=1, low=0.2)
        flow.add([40])
        assert flow.pages[1] == pages and flow.breaks == ["chapter"] * strict


def test_no_break_is_set_where_a_chapter_moves_by_itself():
    """A line more or less before it would leave a page with that line alone."""
    flow = Flow(700, True)
    flow.add([690])
    flow.add([24], 28, 9, keep=True, first="chapter", head=1, low=0.2)
    flow.add([40])
    assert flow.pages[1] == 2 and flow.breaks == []


def test_a_long_paragraph_flows_over_the_page_and_a_row_does_not():
    flow = Flow(100, False)
    flow.add([60])
    flow.add([20, 10, 10, 20])
    assert (flow.page, flow.y) == (2, 20)
    flow.add([90])
    assert (flow.page, flow.y) == (3, 90)


# -- charts -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["bar", "column", "line", "pie", "stacked"])
def test_charts_are_native_and_hold_the_values(kind):
    doc = made(BLOCK, {"type": "chart", "title": "T", "chart": kind, "unit": "%", "labels": ["=A", "B & <C>", "D"],
                       "series": [{"name": "S", "values": [1.5, 2, 3.25]}]}, language="el")
    [chart] = charts(doc)
    values = [one.text for one in chart.iter(f"{CHART}v")]
    assert values == ["S", "=A", "B & <C>", "D", "1.5", "2", "3.25"]
    if kind != "pie":
        assert '[$-408]#,##0.00"%"' in [one.get("formatCode") for one in chart.iter(f"{CHART}numFmt")]
    part_of = next(rel.target_part for rel in doc.part.rels.values() if rel.reltype.endswith("/chart"))
    book = next(iter(part_of.rels.values())).target_part.blob
    sheet = openpyxl.load_workbook(io.BytesIO(book)).active
    assert sheet["A2"].value == "=A" and sheet["A2"].data_type == "s" and sheet["B4"].value == 3.25
    assert "=A 1,50%" in charts_alt(doc)
    if kind == "pie":
        assert "3,25%" in words(body(doc))


def chart_of(kind, values, language="en"):
    return charts(made(BLOCK, {"type": "chart", "chart": kind, "unit": "€", "labels": ["North", "Northern Italy"],
                               "series": [{"name": "S", "values": values}]}, language=language))[0]


@pytest.mark.parametrize("kind", ["bar", "column", "line", "stacked"])
def test_a_number_at_a_bar_never_breaks_over_two_lines(kind):
    labels = list(chart_of(kind, [1234567, 982873]).iter(f"{CHART}dLbls"))
    assert labels and all(one.find(f"{CHART}txPr/{qn('a:bodyPr')}").get("wrap") == "none" for one in labels)


@pytest.mark.parametrize("language, number", [("en", "−€1,234,567.89"), ("el", "−1.234.567,89 €")])
@pytest.mark.parametrize("values", [[1234567.89, 5], [-1234567.89, -5], [-1234567.89, 1234567.89]])
@pytest.mark.parametrize("kind", ["bar", "column"])
def test_the_number_of_the_longest_bar_has_room(kind, values, language, number):
    chart = chart_of(kind, values, language)
    low, high = (float(next(chart.iter(f"{CHART}{end}")).get("val")) for end in ("min", "max"))
    extent = next(one for one in body(opened()).iter(qn("wp:extent")) if one.getparent().findall(f".//{CHART}chart"))
    if kind == "bar":
        bars = int(extent.get("cx")) / 914400 - fitting.width("Northern Italy", 10, "Arial")
        need = fitting.width(number, 10, "Arial", True)
    else:
        bars, need = int(extent.get("cy")) / 914400 - 0.3, 10 / 72
    if max(values) > 0:
        assert need < bars * (high - max(values)) / (high - low) < bars / 2
    if min(values) < 0:
        assert need < bars * (min(values) - low) / (high - low) < bars / 2


def test_labels_that_do_not_fit_are_a_problem():
    chart = {"type": "chart", "chart": "column", "labels": ["Electroencephalography"] * 12, "series": [{"name": "S", "values": [1] * 12}]}
    assert 'Use "chart": "bar"' in problems(BLOCK, chart)
    made(BLOCK, {**chart, "chart": "bar"})


def test_numbers_follow_the_language():
    table = {"type": "table", "columns": ["a", "b"], "rows": [["x", 1234.5], ["y", -2]]}
    assert "1.234,5" in words(body(made(BLOCK, table, language="el")))
    assert "1,234.5" in words(body(made(BLOCK, table))) and "−2.0" in words(body(opened()))


def test_a_column_of_numbers_stands_to_the_right():
    doc = made(BLOCK, {"type": "table", "columns": ["", "Sum", "Text"], "rows": [["x", "4,5 €", "word"], ["y", "", "word"]], "total": True})
    aligned = [[one.get(qn("w:val")) for one in cell._tc.iter(qn("w:jc"))] for cell in doc.tables[1].rows[1].cells]
    assert aligned == [[], ["right"], []]


# -- themes -----------------------------------------------------------------------------------------------------------

THEMES = {
    "light": {"main": "FFD500", "dark": "FFF3B0", "accent": "FFE97F", "text": "777777", "panel": "FFFFFF"},
    "dark": {"main": "000000", "dark": "000000", "accent": "111111", "text": "000000", "panel": "000000"},
    "middle": {"main": "808080", "dark": "7F7F7F", "accent": "777777", "text": "888888", "panel": "808080"},
    "loud": {"main": "#ff0000", "dark": "00FF00", "accent": "0000FF", "text": "FF00FF", "panel": "00FFFF"},
}


def light(color):
    parts = [int(color[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    parts = [p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
    return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2] + 0.05


@pytest.mark.parametrize("mood", MOODS)
@pytest.mark.parametrize("theme", [*THEMES, *PALETTES])
def test_words_can_be_read_in_every_theme(theme, mood):
    look = {"name": theme} if theme in PALETTES else THEMES[theme]
    doc = made(part("title_block"), *others(),
               {"type": "table", "columns": ["a", "b"], "rows": [["x", "y"]] * 2, "total": True, "highlight": "b"},
               theme={**look, "mood": mood, "contact": "Name", "logo_text": "Logo"})
    looks = {one.get(qn("w:styleId")): one for one in doc.styles.element.findall(qn("w:style"))}

    def value(element, path, attribute):
        found = element.find("/".join(qn(f"w:{step}") for step in path.split("/")))
        return None if found is None else found.get(qn(f"w:{attribute}"))

    def of_style(name, path, attribute):
        while name:
            if found := value(looks[name], path, attribute):
                return found
            name = value(looks[name], "basedOn", "val")
        return None
    for root in (body(doc), doc.sections[0].first_page_header._element, doc.sections[0].header._element):
        for run in root.iter(qn("w:r")):
            if not words(run).strip():
                continue
            paragraph = next(run.iterancestors(qn("w:p")))
            cell = next(run.iterancestors(qn("w:tc")), None)
            style = value(paragraph, "pPr/pStyle", "val")
            ground = of_style(style, "pPr/shd", "fill") or cell is not None and value(cell, "tcPr/shd", "fill") or "FFFFFF"
            color = value(run, "rPr/color", "val") or of_style(style, "rPr/color", "val")
            size = int(value(run, "rPr/sz", "val") or of_style(style, "rPr/sz", "val")) / 2
            dark, pale = sorted((light(color), light(ground)))
            if "■" not in words(run):
                assert pale / dark >= (3 if size >= 14 else 4.5), (theme, style, words(run)[:30], color, ground)


def test_the_theme_lies_in_the_file():
    doc = made(BLOCK, theme={"main": "0043FF", "font": "Calibri", "mood": "formal"})
    blob = next(rel.target_part.blob for rel in doc.part.rels.values() if rel.reltype.endswith("/theme"))
    assert b'<a:accent1><a:srgbClr val="0043FF"/>' in blob and re.search(rb'minorFont>\s*<a:latin typeface="Calibri"', blob)
    made(BLOCK, theme={"mood": "formal"})
    blob = next(rel.target_part.blob for rel in opened().part.rels.values() if rel.reltype.endswith("/theme"))
    assert re.search(rb'majorFont>\s*<a:latin typeface="Times New Roman"', blob)


# -- pictures ---------------------------------------------------------------------------------------------------------


def image(name="photo.png", **rest):
    return {"type": "image", "image_path": name, "alt": "A photo", **rest}


def extent(doc):
    found = next(body(doc).iter(qn("wp:extent")))
    return int(found.get("cx")), int(found.get("cy"))


def test_a_picture_keeps_its_form_and_has_alt_text(workdir):
    Image.new("RGB", (300, 3000)).save(workdir / "tall.png")
    for name, form in (("photo.png", 2), ("tall.png", 0.1)):
        doc = made({"type": "letter_head", "recipient": ["A"], "date": "B"}, image(name))
        wide, high = extent(doc)
        assert wide / high == pytest.approx(form, rel=0.01) and high <= Mm(121)
    assert next(body(doc).iter(qn("wp:docPr"))).get("descr") == "A photo"


def test_a_photo_that_lies_on_its_side_is_turned(workdir):
    photo, exif = Image.new("RGB", (400, 200)), Image.Exif()
    exif[0x0112] = 6
    photo.save(workdir / "phone.jpg", exif=exif)
    wide, high = extent(made({"type": "letter_head", "recipient": ["A"], "date": "B"}, image("phone.jpg")))
    assert high == pytest.approx(2 * wide, rel=0.01)


def test_wrong_pictures_are_problems(workdir, monkeypatch):
    (workdir / "text.png").write_text("no picture")
    Image.new("RGB", (30, 30)).save(workdir / "gif.png", format="GIF")
    Image.new("1", (9000, 9000)).save(workdir / "bomb.png")
    said = problems({"type": "cover", "image_path": "none.png"}, *(image(name) for name in ("text.png", "gif.png", "bomb.png", "../../etc/passwd")),
                    {"type": "image", "image_path": "photo.png"}, {"type": "two_columns", "sides": [{"image_path": "x.png", "alt": "x"}, {"title": "y"}]},
                    theme={"image_path": "logo.png"})
    for number, told in enumerate(("there is no picture", "not a PNG or JPEG", "not a PNG or JPEG", "pixels", "there is no picture",
                                   '"alt" is missing', '"sides 2" needs a text'), 1):
        assert any(line.startswith(f"Part {number} ") and told in line for line in said.splitlines()), said
    assert 'Document: there is no picture "logo.png"' in said and said.count("logo.png") == 1
    monkeypatch.setattr(pictures, "MAX_BYTES", 10)
    assert "larger than" in problems(BLOCK, image())


def test_a_logo_stands_on_every_kind_of_first_page():
    for opening in FIRST:
        doc = made(part(opening, most=False), theme={"image_path": "photo.png"})
        place = body(doc) if opening == "cover" else doc.sections[0].first_page_header._element
        assert "Logo" in [one.get("descr") for one in place.iter(qn("wp:docPr"))]


# -- problems ---------------------------------------------------------------------------------------------------------


def test_all_problems_come_at_once():
    said = problems(
        {"type": "pyramid"}, {"type": "quote"}, {"type": "steps", "steps": [{"title": "a", "text": "b"}]}, {**part("callout"), "color": "red"},
        {**part("table"), "highlight": "no such"}, {"type": "statement", "text": "word " * 200}, "no part",
        {"type": "table", "columns": ["a", "b"], "rows": [["x"] * 3]}, {"type": "cover"}, {"type": "heading", "text": "x", "level": 3},
        {"type": "contents", "title": "C"}, {"type": "contents", "title": "C"},
        {"type": "chart", "chart": "pie", "labels": ["a", "b"], "series": [{"name": "s", "values": [1, -2, 3]}]},
        theme={"main": "blue"}, language="", title="")
    for told in ('Document: "title" is missing.', 'Document: "language"', 'Document: "theme main"',
                 'Part 1 (pyramid): the "type" must be one of: cover', "Part 1 (pyramid): the first part must be one of",
                 'Part 2 (quote): "text" is missing.', 'Part 3 (steps): "steps" needs 2 to 4 entries, not 1.',
                 'Part 4 (callout): "color" is not a known field', 'Part 5 (table): "highlight" must be one of',
                 'Part 6 (statement): "text" is too long', "Part 7", 'Part 8 (table): "rows 1" needs 2 cells',
                 "Part 9 (cover): cover can only be the first part", "Part 10 (heading): a heading of level 3 needs one of level 2",
                 "Part 11 (contents): contents needs at least 2 headings", "Part 12 (contents): contents can only be used once",
                 'Part 13 (chart): "series 1 values" needs one value for each label', "cannot show negative values"):
        assert told in said, said
    assert "Traceback" not in said


@pytest.mark.parametrize("bad", [None, 7, "x", [], {}, [None], [[1]], {"a": 1}, float("nan"), True, "W" * 90])
def test_nonsense_never_breaks_the_tool(bad):
    for name, one in PARTS.items():
        for key in one.fields.fields:
            assert isinstance(design(*([] if name in FIRST else [BLOCK]), {**part(name, most=False), key: bad}), str)
    assert isinstance(document.design_document(FILE, bad, bad, bad, bad, bad), str)
    made(BLOCK, part("steps"))
    assert isinstance(document.revise_document(FILE, bad), str)
    assert isinstance(document.revise_document(FILE, [bad, {"action": bad}, {"action": "set", "theme": bad, "page_size": bad}]), str)


def test_texts_are_only_data():
    """No field, no link and no XML comes from the words of a plan."""
    nasty = '</w:t><w:hyperlink r:id="x"/> { INCLUDETEXT "c:\\x" } \x00\x0b\ud800 & **bold** "q"'
    doc = made({"type": "title_block", "label": nasty[:50]}, {"type": "paragraph", "text": nasty}, {"type": "heading", "text": nasty},
               {"type": "chart", "title": nasty, "chart": "column", "labels": ["<a>", "&"], "series": [{"name": '"', "values": [1, 2]}]},
               {"type": "table", "title": nasty, "columns": ["<", ">"], "rows": [[nasty, nasty]]}, image(alt=nasty), title=nasty,
               theme={"contact": nasty[:50]})
    assert '</w:t><w:hyperlink r:id="x"/> { INCLUDETEXT "c:\\x" }  & bold "q"' in [p.text for p in doc.paragraphs]
    assert not list(doc.element.iter(qn("w:hyperlink"))) and not list(doc.element.iter(qn("w:instrText")))
    codes = [one.text.strip() for one in doc.sections[0].footer._element.iter(qn("w:instrText"))]
    assert codes == ["PAGE", "NUMPAGES"]


def test_the_size_of_a_document_has_limits():
    assert "1 to 150" in problems(*[BLOCK] * 151)
    assert "1 to 200" in problems(BLOCK, {"type": "table", "columns": ["a", "b"], "rows": [["x", "y"]] * 201})
    row = ["word " * 60] * 7
    huge = {"type": "table", "columns": list("abcdefg"), "rows": [row] * 200}
    assert "too long" in problems(BLOCK, huge)


def test_a_wrong_file_name_is_a_sentence():
    assert "must end with .docx" in design(BLOCK, filename="document.pptx")


# -- the stored plan --------------------------------------------------------------------------------------------------


def said_in_order():
    return "".join(p.text for p in opened().paragraphs if len(p.text) == 1)


def text(words):
    return {"type": "paragraph", "text": words}


def revise(*changes):
    return document.revise_document(FILE, list(changes))


@pytest.mark.parametrize("changes, after", [
    ([{"action": "replace", "number": 3, "part": text("X")}], "AXCD"),
    ([{"action": "insert", "after": 1, "part": text("X")}, {"action": "insert", "after": 5, "part": text("Y")}], "XABCDY"),
    ([{"action": "delete", "number": 2}, {"action": "delete", "number": 4}], "BD"),
    ([{"action": "move", "number": 5, "to": 3}], "ADBC"), ([{"action": "move", "number": 2, "to": 4}], "BCAD"),
    ([{"action": "delete", "number": 2}, {"action": "insert", "after": 3, "part": text("X")},
      {"action": "replace", "number": 5, "part": text("Y")}], "BXCY"),
])
def test_changes_count_the_parts_as_they_were(changes, after):
    made(BLOCK, *map(text, "ABCD"))
    assert "is ready" in revise(*changes)
    assert said_in_order() == after


@pytest.mark.parametrize("first, second", [
    (one, two) for one in ("replace", "delete", "move") for two in ("replace", "delete", "move") if {one, two} != {"replace", "move"}])
def test_changes_that_would_lose_each_other_are_refused(first, second):
    made(BLOCK, *map(text, "ABCD"))
    asked = {"replace": {"part": text("X")}, "delete": {}, "move": {"to": 5}}
    said = revise(*({"action": one, "number": 3, **asked[one]} for one in (first, second)))
    assert "Change 2: part 3 is already changed by an earlier change" in said and said_in_order() == "ABCD"


@pytest.mark.parametrize("turned", [1, -1])
def test_a_part_can_be_replaced_and_moved_in_one_call(turned):
    made(BLOCK, *map(text, "ABCD"))
    changes = [{"action": "replace", "number": 3, "part": text("X")}, {"action": "move", "number": 3, "to": 5}]
    assert "is ready" in revise(*changes[::turned])
    assert said_in_order() == "ACDX"


def test_the_theme_the_title_and_the_page_change():
    made(BLOCK, theme={"main": "0043FF", "contact": "Name"})
    revise({"action": "set", "title": "New", "page_size": "Letter", "theme": {"accent": "#ff1200", "contact": None}})
    plan = json.loads(document.read_document_plan(FILE))
    assert plan["title"] == "New" and plan["theme"] == {"main": "0043FF", "accent": "FF1200"} and plan["page_size"] == "Letter"
    assert plan["parts"] == {"1": BLOCK}


def test_wrong_changes_leave_the_file_as_it_is():
    made(BLOCK, text("A"))
    before = Path(utils.workdir_path(FILE)).read_bytes()
    said = revise({"action": "delete", "number": 3}, {"action": "paint"}, {"action": "replace", "number": 1})
    assert "there is no part 3" in said and 'Change 2: the "action"' in said and 'Change 3: "part" is missing' in said
    assert "already changed" in revise({"action": "delete", "number": 1}, {"action": "delete", "number": 1})
    assert "first part must be" in revise({"action": "delete", "number": 1})
    assert "1 to 150" in revise({"action": "delete", "number": 1}, {"action": "delete", "number": 2})
    assert Path(utils.workdir_path(FILE)).read_bytes() == before


def test_problems_say_which_numbers_they_use():
    made(BLOCK, *map(text, "AB"))
    before = revise({"action": "delete", "number": 9})
    assert before.startswith("Nothing was changed. Parts are numbered as they were before this call.\n")
    after = revise({"action": "delete", "number": 2}, {"action": "replace", "number": 3, "part": {"type": "quote"}})
    assert after.startswith("Nothing was changed. Parts are numbered as they would be after the changes.\nPart 2 (quote)")


def test_the_plan_survives_a_save_by_another_program():
    made({"type": "cover"}, *others(), theme={"image_path": "photo.png"})
    opened().save(utils.workdir_path(FILE))
    assert "is ready" in revise({"action": "delete", "number": 4})


def _words(doc):
    next(p for p in doc.paragraphs if p.text == "A").runs[0].text = "Mine"


def _bold(doc):
    next(p for p in doc.paragraphs if p.text == "A").runs[0].bold = True


def _cell(doc):
    doc.tables[1].rows[1].cells[0].paragraphs[0].add_run("Mine")


def _more(doc):
    doc.add_paragraph("Mine")


def _header(doc):
    doc.sections[0].header.paragraphs[0].add_run("Mine")


@pytest.mark.parametrize("by_hand, place", [(_words, "part 2"), (_bold, "part 2"), (_cell, "part 3"), (_more, "the number of paragraphs"),
                                            (_header, "the page")])
def test_changes_by_hand_are_not_lost(by_hand, place):
    made(BLOCK, text("A"), {"type": "table", "columns": ["a", "b"], "rows": [["x", "y"]]}, text("B"))
    doc = opened()
    by_hand(doc)
    doc.save(utils.workdir_path(FILE))
    before = Path(utils.workdir_path(FILE)).read_bytes()
    assert f"Somebody changed {place}" in revise({"action": "delete", "number": 4})
    assert "by hand" in document.read_document_plan(FILE)
    said = design(BLOCK)
    assert f"changed {place}" in said and "another filename" in said
    assert Path(utils.workdir_path(FILE)).read_bytes() == before


def test_what_word_writes_itself_is_no_change_by_hand():
    doc = made(*long_plan(3))
    for shown in body(doc).findall(f".//{qn('w:hyperlink')}//{qn('w:t')}"):
        shown.text = "9"
    runs = next(p for p in doc.paragraphs if p.style.name == "Normal").runs
    half = len(runs[0].text) // 2
    runs[0]._r.addnext(Document().add_paragraph().add_run(runs[0].text[half:])._r)  # Word cuts runs
    runs[0].text = runs[0].text[:half]
    doc.save(utils.workdir_path(FILE))
    assert "is ready" in revise({"action": "set", "title": "New"})


@pytest.mark.parametrize("kind", ["sent", "older tool", "broken", "link"])
def test_a_new_document_does_not_replace_a_file_of_somebody_else(workdir, kind):
    if kind == "sent":
        Document().save(workdir / FILE)
    elif kind == "older tool":
        older_document(FILE)
    elif kind == "broken":
        (workdir / FILE).write_text("x")
    else:
        (workdir / FILE).symlink_to(workdir / "elsewhere.docx")
    before = (workdir / FILE).read_bytes() if kind != "link" else b""
    said = design(BLOCK)
    assert said.startswith("The document was not made.") and f'already a "{FILE}"' in said and "another filename" in said
    assert (workdir / FILE).is_symlink() if kind == "link" else (workdir / FILE).read_bytes() == before


def older_document(name):
    document_manager.create_document(schemas.CreateDocumentInput(
        filename=name, sections=[schemas.SectionDefinition(heading="One", content="First words")]))


def test_a_new_document_takes_the_place_of_one_that_nobody_changed():
    made(BLOCK, text("A"))
    made(BLOCK, text("B"))
    assert said_in_order() == "B"
    older_document(FILE)  # the older tool still writes over any file
    assert said_in_order() == ""


def test_links_are_not_followed(workdir):
    made(BLOCK)
    (workdir / "link.docx").symlink_to(workdir / FILE)
    (workdir / "link.png").symlink_to(workdir / "photo.png")
    assert "There is no file" in document.read_document_plan("link.docx")
    assert "there is no picture" in design(BLOCK, image("link.png"), filename="other.docx")


def packed(path, parts):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as package:
        for name, blob in parts:
            package.writestr(name, blob)


@pytest.mark.parametrize("parts", [[("word/document.xml", bytes(utils.MAX_GROWTH + 10 ** 6))], [(f"{i}.xml", b"") for i in range(utils.MAX_ENTRIES + 1)]])
def test_a_file_that_is_too_large_when_unpacked_is_not_opened(workdir, parts, monkeypatch):
    packed(workdir / FILE, parts)
    monkeypatch.setattr(document, "Document", None)
    assert "is too large when it is unpacked" in document.read_document_plan(FILE)
    for older in (document_manager._load_document, document_manager._inspect_document):
        with pytest.raises(ValueError, match="too large when it is unpacked"):
            older(FILE)


def test_a_file_with_many_photos_may_be_opened(workdir):
    photo = os.urandom(5 * 10 ** 6)
    packed(workdir / FILE, [("word/document.xml", bytes(10 ** 7)), *((f"word/media/{i}.jpg", photo) for i in range(40))])
    utils.check_package(str(workdir / FILE))


def test_files_without_a_plan(workdir):
    Document().save(workdir / FILE)
    (workdir / "broken.docx").write_text("x")
    assert "holds no plan" in revise({"action": "delete", "number": 1}) and "other tools" in document.read_document_plan(FILE)
    assert "cannot be opened" in document.read_document_plan("broken.docx")
    assert "There is no file" in document.read_document_plan("none.docx")


def test_pictures_of_a_plan_come_from_its_own_file(workdir):
    """Whoever sends a document cannot name a file of somebody else in its plan."""
    made(BLOCK, text("A"), image())
    Image.new("RGB", (800, 400), "red").save(workdir / "secret.png")
    doc = opened()
    held = next(rel.target_part for rel in doc.part.rels.values() if rel.reltype.endswith("/customXml") and b"photo.png" in rel.target_part.blob)
    held._blob = held.blob.replace(b"photo.png", b"secret.png").replace(b'"secret.png": "', b'"secret.png": "0')
    doc.save(workdir / FILE)
    assert "no longer in the file" in revise({"action": "delete", "number": 2})


def test_a_picture_is_kept_when_its_file_is_gone(workdir):
    made({"type": "cover", "image_path": "photo.png"}, text("A"), image(), theme={"image_path": "photo.png"})
    (workdir / "photo.png").unlink()
    again = image("r0_photo.png", title="New words")  # the name as another conversation says it
    assert "is ready" in revise({"action": "delete", "number": 2}, {"action": "replace", "number": 3, "part": again})
    assert "is ready" in revise({"action": "insert", "after": 1, "part": text("B")})


# -- what the model and the backend see ---------------------------------------------------------------------------------


def names(kind):
    if isinstance(kind, fields.Fields):
        for key, inner in kind.fields.items():
            yield key
            yield from names(inner)
    elif isinstance(kind, fields.Items):
        yield from names(kind.of)


def test_no_field_is_called_data():
    """The backend gives names of files to a conversation, and does not look inside a field of that name."""
    found = {name for one in PARTS.values() for name in names(one.fields)}
    assert "image_path" in found and "data" not in found


def test_the_description_names_every_field_and_stays_short():
    told = describe()
    for one in PARTS.values():
        assert all(name in told for name in names(one.fields))
    assert all(f"- {name}:" in told for name in PARTS)
    assert all(f"{name} = " in told for name in (*PALETTES, *MOODS, *ILLUSTRATIONS))
    assert len(told) < 2000 * 4


def test_the_tools_are_offered_and_answer():
    from word_mcp.server import mcp

    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}
    assert {"design_document", "revise_document", "read_document_plan", "create_document"} <= set(tools)
    assert set(tools["revise_document"].inputSchema["properties"]) == {"filename", "changes"}
    asyncio.run(mcp.call_tool("design_document", {"filename": FILE, "title": "T", "language": "en", "parts": [BLOCK]}))
    assert opened().tables


def test_the_older_tools_still_make_a_document_and_work_on_a_designed_one():
    document_manager.create_document(schemas.CreateDocumentInput(
        filename="old.docx", sections=[schemas.SectionDefinition(heading="One", content="First words")]))
    assert "First words" in [p.text for p in Document(utils.workdir_path("old.docx")).paragraphs]
    made(BLOCK, {"type": "heading", "text": "One"}, text("A"))
    document_manager.add_sections(schemas.AddSectionsInput(
        filename=FILE, sections=[schemas.SectionDefinition(heading="Two", content="More")], position="end"))
    assert "More" in [p.text for p in opened().paragraphs]
    assert "by hand" in revise({"action": "delete", "number": 2})


def test_the_description_does_not_send_the_model_to_the_user_first():
    assert "Ask the user first" not in describe() and "at most one question" in describe()


def test_the_illustration_for_building_works_is_not_the_factory():
    lines = {name: line for name, (_, line) in ILLUSTRATIONS.items()}
    assert "renovation" in lines["city"] and "offices" in lines["city"] and "factories" in lines["industry"]


def test_only_four_files_are_worked_on_at_once(monkeypatch):
    from word_mcp import server

    lock, now, most = threading.Lock(), 0, 0

    def work(*_):
        nonlocal now, most
        with lock:
            now += 1
            most = max(most, now)
        time.sleep(0.05)
        with lock:
            now -= 1
        return ""

    for name in ("design_document", "revise_document", "read_document_plan"):
        monkeypatch.setattr(document, name, work)

    async def many():
        await asyncio.gather(*(call for _ in range(4) for call in (
            server.design_document(FILE, "T", "en", []), server.revise_document(FILE, []), server.read_document_plan(FILE))))

    asyncio.run(many())
    assert most == 4


# -- narrow places ------------------------------------------------------------------------------------------------------


def broken_words(doc):
    """The words in the cells of all tables that are wider than their place, so that Word has to split them."""
    found, looks = [], document_styles(doc)
    for cell in body(doc).iter(qn("w:tc")):
        margins = cell.find(qn("w:tcPr")).find(qn("w:tcMar"))
        room = (int(cell.find(qn("w:tcPr")).find(qn("w:tcW")).get(qn("w:w"))) - sum(
            int(margins.find(qn(f"w:{side}")).get(qn("w:w"))) for side in ("left", "right"))) / 20
        for paragraph in cell.iter(qn("w:p")):
            size, bold = looks[paragraph.find(qn("w:pPr")).find(qn("w:pStyle")).get(qn("w:val"))]
            own = next(paragraph.iter(qn("w:sz")), None)
            size = int(own.get(qn("w:val"))) / 2 if own is not None else size
            for word in re.split(r"[ \n]", "".join(one.text or "" for one in paragraph.iter(qn("w:t")))):  # no break at a fixed space
                if fitting.width(word, size, "Arial", bold or next(paragraph.iter(qn("w:b")), None) is not None) * 72 > room:
                    found.append(word)
    return found


def document_styles(doc):
    return {style.style_id: (style.font.size.pt if style.font.size else 10.5, bool(style.font.bold)) for style in doc.styles if style.type == 1}


LONG_WORDS = {"el": ("Εγκαταστάσεις", "Ηλεκτροεγκαταστάσεις", "Επαναδιαπραγμάτευση"),
              "de": ("Genehmigungen", "Elektroinstallationen", "Grundstücksverkehrsgenehmigung")}


@pytest.mark.parametrize("mood", MOODS)
@pytest.mark.parametrize("count", [2, 3, 4])
@pytest.mark.parametrize("at", range(3))
@pytest.mark.parametrize("language", LONG_WORDS)
def test_no_word_is_split_in_a_box(language, at, count, mood):
    word = LONG_WORDS[language][at]
    steps = {"type": "steps", "steps": [{"title": f"2 {word}", "text": f"Das sind {word.lower()}."} for _ in range(count)]}
    cards = {"type": "figures", "figures": [{"number": "38.500 €", "label": word, "text": f"4 {word.lower()}"} for _ in range(count)]}
    columns = min(count + 2, 5)
    table = {"type": "table", "columns": [word] * columns, "rows": [["1"] * columns] * 70 + [[word] * columns]}
    doc = made({"type": "title_block", "subtitle": word}, steps, cards, *([table] if at == 0 else []), language=language, title=f"{word} {word}", theme={"mood": mood})
    assert not broken_words(doc)
    assert words(body(doc)).count(word) >= 2 * count + 2


def test_boxes_stay_side_by_side_while_their_words_fit():
    def rows(title, count):
        return len(made(BLOCK, {"type": "steps", "steps": [{"title": title, "text": "Some words."} for _ in range(count)]}).tables[1].rows)
    assert rows("Short title", 4) == rows("Εγκαταστάσεις", 4) == 1
    assert rows("Grundstücksverkehrsgenehmigung", 4) == 2 and rows("Grundstücksverkehrsgenehmigungen", 3) == 3


def test_a_word_that_fits_nowhere_is_still_written():
    doc = made(BLOCK, {"type": "steps", "steps": [{"title": "W" * 40, "text": "x" * 160}] * 4})
    assert words(body(doc)).count("W" * 40) == 4


@pytest.mark.parametrize("own, given, shown", [(None, "city", "city"), ("network", "city", "network"), (None, "no such thing", None), (None, 5, None),
                                               (None, None, None)])
def test_an_illustration_in_the_theme_goes_to_the_opening(own, given, shown):
    theme = {"mood": "light", "illustration": given}
    for opening in ("cover", "title_block"):
        first = {"type": opening, **({"illustration": own} if own else {})}
        made(first, {"type": "paragraph", "text": "Words."}, theme=theme)
        plan = check_plan({"title": "T", "language": "en", "theme": theme, "parts": [first]})[0]
        assert plan["parts"][0].get("illustration") == shown and plan["theme"] == {"mood": "light"}
    made({"type": "letter_head", "recipient": ["Someone"], "date": "Today"}, {"type": "paragraph", "text": "Words."}, theme=theme)


def test_an_offer_shows_cents_everywhere_or_nowhere():
    table = {"type": "table", "columns": ["Item", "Hours", "Cost (€)"], "rows": [["A", 2.5, 2700], ["VAT", "", 1250.4]]}
    chart = {"type": "chart", "title": "Cost", "chart": "pie", "unit": "€", "labels": ["A", "B"], "series": [{"name": "Cost", "values": [2700, 12.5]}]}
    facts = {"type": "details", "rows": [{"label": "Cost (€)", "value": 12.5}, {"label": "Hours", "value": 2.5}]}
    said = words(body(made(BLOCK, table, chart, facts)))
    assert all(one in said for one in ("2,700.00", "1,250.40", "€2,700.00", "€12.50", "2.5")) and "12.5\n" not in said


def test_a_new_illustration_in_the_theme_changes_the_opening():
    words_after = {"type": "paragraph", "text": "Words."}
    made({"type": "title_block", "illustration": "city"}, words_after)

    def change(name):
        said = document.revise_document(FILE, [{"action": "set", "theme": {"illustration": name}}])
        return said, json.loads(document.read_document_plan(FILE).split("\n")[0])["parts"]["1"].get("illustration")
    assert change("network")[1] == "network" and change(None)[1] is None
    assert '"illustration" must be one of' in change("no such")[0]
    made({"type": "letter_head", "recipient": ["Someone"], "date": "Today"}, words_after, filename="letter.docx")
    assert '"illustration" is not a known field' in document.revise_document("letter.docx", [{"action": "set", "theme": {"illustration": "city"}}])
