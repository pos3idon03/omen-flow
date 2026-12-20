"""Decks from a plan: they are drawn well for any topic, or the model hears all that is wrong.

Run from powerpoint-mcp/:
    pip install pytest . && python -m pytest tests
"""

import asyncio
import html
import io
import json
import os
import random
import re
import sys
import threading
import time
import zipfile
from pathlib import Path

import pytest
from PIL import Image
from pptx import Presentation
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.util import Inches

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from powerpoint_mcp import presentation_manager, schemas, utils  # noqa: E402
from powerpoint_mcp.designer import deck, fields, fitting, pictures  # noqa: E402
from powerpoint_mcp.designer.elements import ELEMENTS  # noqa: E402
from powerpoint_mcp.designer.grid import BLOCKS, Cell  # noqa: E402
from powerpoint_mcp.designer.illustrations import ILLUSTRATIONS  # noqa: E402
from powerpoint_mcp.designer.plan import check_plan, describe  # noqa: E402
from powerpoint_mcp.designer.theme import MOODS, PALETTES, Theme  # noqa: E402

DECK = "deck.pptx"
WORDS = {
    "el": "Οι τιμές των διαμερισμάτων ανέβηκαν και φέτος στην Αθήνα, ενώ η άνοδος στη Θεσσαλονίκη έγινε πιο ήπια. ",
    "en": "The waiting time of our customers went down this year, while the number of tickets went up again. ",
}
BASE = {"notes": "Say this."}
COVERS = ("split", "panorama", "plain", "photo")


@pytest.fixture(autouse=True)
def workdir(tmp_path, monkeypatch):
    monkeypatch.setattr(utils, "WORKDIR", str(tmp_path))
    Image.new("RGB", (800, 400), "navy").save(tmp_path / "photo.png")
    return tmp_path


def sample(kind, language, most=True, name=""):
    """A value for a field, as long as the model is told that it may be."""
    if isinstance(kind, fields.Fields):
        return {key: sample(inner, language, most, key) for key, inner in kind.fields.items()
                if key != "display" and not isinstance(inner, fields.LabelOf)}
    if isinstance(kind, fields.Items):
        count = kind.highest if most else kind.lowest
        return [sample(kind.of, language, most, f"{name}{i}") for i in range(count)]
    if isinstance(kind, fields.Number):
        return min(kind.highest, 42.5)
    if isinstance(kind, fields.Choice):
        return kind.options[-1]
    if isinstance(kind, fields.Flag):
        return True
    if name == "unit":
        return "%"
    if name == "image_path":
        return "photo.png"
    if name == "number":
        return "+88.888.888%"[: kind.limit]
    if name.startswith("labels"):  # twelve labels at an axis must be short
        return WORDS[language][:7].strip()
    return (WORDS[language] * 4)[: min(kind.limit, 18) - 3 if isinstance(kind, Cell) else kind.limit or 100].strip()


def slide(name, language="en", most=True):
    if name == "grid":
        return grid(sample_block("text", language))
    made = {"type": name, **sample(ELEMENTS[name].fields, language, most)}
    if name == "cover":
        del made["image_path"]
    if name in ("outlook", "comparison"):
        for row in made["rows"]:
            row["values"] = row["values"][: len(made["columns"])]
    return made


def cover(style, language="en", **rest):
    chosen = {"image_path": "photo.png"} if style == "photo" else {"style": style}
    return {**{key: value for key, value in slide("cover", language).items() if key != "style"}, **chosen, **rest}


def sample_block(kind, language="en"):
    made = {"kind": kind, **sample(BLOCKS[kind].fields, language)}
    if kind == "chart":
        made["chart"] = "column"
    return made


def grid(*blocks):
    return {"type": "grid", "title": "Blocks", **BASE, "rows": [list(blocks)]}


def design(*slides, language="en", theme=None, filename=DECK):
    return deck.design_presentation(filename, "A title", language, list(slides), theme)


def made(*slides, **rest):
    said = design(*slides, **rest)
    assert "is ready" in said, said
    return opened()


def opened():
    return Presentation(utils.workdir_path(DECK))


def problems(*slides, **rest):
    said = design(*slides, **rest)
    assert not Path(utils.workdir_path(DECK)).exists(), said
    return said


def texts(drawn):
    """The boxes with words, and those of charts and tables: name, left, top, right, bottom."""
    for shape in drawn.shapes:
        if shape.has_chart or shape.has_table or shape.has_text_frame and shape.text_frame.text.strip():
            yield shape.name, shape.left, shape.top, shape.left + shape.width, shape.top + shape.height


def assert_tidy(prs):
    slack = Inches(0.01)
    for number, drawn in enumerate(prs.slides, 1):
        for shape in drawn.shapes:
            assert shape.left >= -slack and shape.top >= -slack, (number, shape.name)
            assert shape.left + shape.width <= prs.slide_width + slack, (number, shape.name)
            assert shape.top + shape.height <= prs.slide_height + slack, (number, shape.name)
        boxes = list(texts(drawn))
        for i, (one, left, top, right, bottom) in enumerate(boxes):
            for other, left2, top2, right2, bottom2 in boxes[i + 1:]:
                apart = left >= right2 - slack or left2 >= right - slack or top >= bottom2 - slack or top2 >= bottom - slack
                assert apart, (number, one, other)


# -- elements -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("most", [True, False])
@pytest.mark.parametrize("language", ["el", "en"])
@pytest.mark.parametrize("name", ELEMENTS)
@pytest.mark.parametrize("mood", MOODS)
def test_each_element_holds_texts_as_long_as_the_model_is_told(name, language, most, mood):
    assert_tidy(made(slide(name, language, most), language=language, theme={"contact": "Name · 210 000 0000", "mood": mood}))


@pytest.mark.parametrize("mood", MOODS)
@pytest.mark.parametrize("language", ["el", "en"])
@pytest.mark.parametrize("style", COVERS)
def test_each_cover_holds_long_texts_and_a_logo(style, language, mood):
    for theme in ({"image_path": "photo.png"}, {"logo_text": "Logo"}):
        assert_tidy(made(cover(style, language), language=language, theme={"contact": "Name · 210 000 0000", "mood": mood, **theme}))


def test_short_texts_and_few_words_are_tidy_too():
    """Every optional field left out, and one word where the sentences stood."""
    def short(value):
        if isinstance(value, dict):
            return {key: short(inner) for key, inner in value.items() if key not in ("by", "period", "result", "x_axis", "y_axis")}
        if isinstance(value, list):
            return [short(inner) for inner in value]
        return "Word" if isinstance(value, str) and " " in value else value
    for mood in MOODS:
        assert_tidy(made(*(short(slide(name, most=False)) for name in ELEMENTS), theme={"mood": mood}))


@pytest.mark.parametrize("language", ["el", "en"])
@pytest.mark.parametrize("kind", BLOCKS)
def test_each_block_holds_texts_as_long_as_the_model_is_told(kind, language):
    for mood in MOODS:
        assert_tidy(made(grid(sample_block(kind, language)), language=language, theme={"mood": mood}))


def test_six_blocks_share_a_slide():
    number = {"kind": "number", "number": "4.6", "label": "rating"}
    chart = {"kind": "chart", "chart": "line", "labels": ["a", "b"], "series": [{"name": "s", "values": [1, 2]}]}
    drawn = made({**grid(), "rows": [[number] * 3, [{**chart, "width": 2}, {"kind": "text", "text": "Why"}, number]]})
    assert_tidy(drawn)
    assert sum(shape.has_chart for shape in drawn.slides[0].shapes) == 1


def test_a_slide_has_a_real_title_notes_and_its_number():
    prs = made(slide("cover"), slide("steps"))
    assert [s.shapes.title.text_frame.text.replace("\u00a0", " ") for s in prs.slides] == [slide("cover")["title"], slide("steps")["title"]]
    assert prs.slides[1].notes_slide.notes_text_frame.text == slide("steps")["notes"]
    assert 'type="slidenum"' in prs.slides[1]._element.xml


def test_an_illustration_is_one_object():
    wide = [{**slide(name), "illustration": drawing} for drawing in ILLUSTRATIONS for name in ("closing", "big_number", "section")]
    covers = [cover(style, illustration=drawing) for drawing in ILLUSTRATIONS for style in ("split", "panorama")]
    for mood in MOODS:
        prs = made(*wide, *covers, theme={"mood": mood})
        assert_tidy(prs)
        for drawn in prs.slides:
            assert [s.name for s in drawn.shapes].count("Illustration") == 1
            assert len(drawn.shapes) < 9


def test_a_change_that_repeats_the_number_is_not_shown():
    side = {"label": "New", "number": "4,9%", "change": 4.9, "text": "Why"}
    two = {"type": "two_sides", "title": "T", **BASE, "unit": "%", "sides": [side, {**side, "change": -1.2}]}
    words = [s.text_frame.text for s in made(two, language="el").slides[0].shapes if s.has_text_frame]
    assert "−1,2%" in words and "+4,9%" not in words


def test_the_largest_change_is_marked():
    rows = [{"label": "A", "before": 6.6, "after": 4.6}, {"label": "B", "before": 10.3, "after": 4.1}]
    prs = made({"type": "before_after", "title": "T", **BASE, "unit": "%", "before_label": "x", "after_label": "y",
                "change_label": "z", "rows": rows})
    shapes = list(prs.slides[0].shapes)
    ground = {s.text_frame.text: shapes[i - 1] for i, s in enumerate(shapes) if s.has_text_frame}
    assert ground["−6.2"].fill.fore_color.theme_color != ground["−2.0"].fill.fore_color.theme_color


# -- text that fits -------------------------------------------------------------------------------------------------


def test_a_long_text_gives_a_problem_and_its_limit_really_fits():
    long = WORDS["el"] * 12
    said = problems({**slide("big_number", "el"), "text": long}, language="el")
    found = re.fullmatch(r'Slide 1 \(big_number\): "text" is too long \((\d+) characters\)\. Use at most (\d+)\.',
                         said.splitlines()[-1])
    assert int(found[1]) == len(long.strip())
    limit = int(found[2])
    assert limit > 170
    made({**slide("big_number", "el"), "text": long[:limit]}, language="el")


def test_one_very_long_word_is_a_problem():
    assert '"steps 2 title" is too long' in problems(
        {**slide("steps"), "steps": [{"title": t, "text": "x"} for t in ("a", "W" * 60, "c")]})


def test_a_title_never_ends_with_one_short_word_alone():
    title = "Support answers in minutes, not days"
    shape = made(cover("split", title=title)).slides[0].shapes.title
    assert shape.text_frame.text == "Support answers in minutes, not\u00a0days"
    assert deck.read_presentation_plan(DECK).count(title) == 1
    for text in ("Approve the pilot for January", "What customers tell us today", "Three plans fit three sizes of team"):
        room = fitting.balanced(text, 32, 4, "Arial", True)
        assert fitting.lines(text, 32, room, "Arial", True) == fitting.lines(text, 32, 4, "Arial", True) and room <= 4


# -- charts ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["bar", "column", "line", "pie", "stacked"])
def test_charts_are_native_and_hold_the_values(kind):
    block = {"kind": "chart", "chart": kind, "unit": "%", "labels": ["A", "B", "C"],
             "series": [{"name": "S", "values": [1.5, 2, 3.25]}]}
    frame = next(s for s in made(grid(block), language="el").slides[0].shapes if s.has_chart)
    plot = frame.chart.plots[0]
    assert list(plot.categories) == ["A", "B", "C"] and list(plot.series[0].values) == [1.5, 2, 3.25]
    assert frame.chart.part.chart_workbook.xlsx_part.blob[:2] == b"PK"
    assert '[$-408]#,##0.00"%"' in frame.chart._chartSpace.xpath("string(//c:numCache/c:formatCode)")
    assert "A 1,50%" in frame._element.nvGraphicFramePr.cNvPr.get("descr")


def test_names_in_a_chart_are_no_formulas_in_its_workbook():
    labels = ["=1+2", "+1", "-1", "@SUM(1)", "{=1+2}", "http://example.com"]
    series = [{"name": '=HYPERLINK("http://example.com")', "values": [1, 2, 3, 4, 5, 6]}]
    frame = next(s for s in made(grid({"kind": "chart", "chart": "bar", "labels": labels, "series": series})).slides[0].shapes if s.has_chart)
    with zipfile.ZipFile(io.BytesIO(frame.chart.part.chart_workbook.xlsx_part.blob)) as book:
        sheet, words = book.read("xl/worksheets/sheet1.xml").decode(), book.read("xl/sharedStrings.xml").decode()
    assert "<f" not in sheet and "hyperlink" not in sheet.lower()
    assert [html.unescape(word) for word in re.findall(r"<t[^>]*>([^<]*)</t>", words)] == [*labels, series[0]["name"]]


def pie(values, **rest):
    return {"kind": "chart", "chart": "pie", "unit": "%", "labels": [f"Part {i}" for i in range(len(values))],
            "series": [{"name": "S", "values": values}], **rest}


def test_the_names_and_numbers_of_a_pie_stand_beside_it():
    drawn = made(grid(pie([90, 4, 3, 1, 1, 1]), {"kind": "text", "text": "x"}))
    assert_tidy(drawn)
    shapes = list(drawn.slides[0].shapes)
    chart, first = next(s for s in shapes if s.has_chart), next(s for s in shapes if s.has_text_frame and s.text_frame.text == "Part 0")
    assert 0 < first.left - chart.left - chart.width < Inches(1)
    assert "90%" in [s.text_frame.text for s in shapes if s.has_text_frame]


def test_a_chart_without_room_is_a_problem():
    number = {"kind": "number", "number": "4", "label": "x"}
    rows = [[number], [pie([1, 2]), number], [number, number]]
    assert '"rows 2" has no room beside the others' in problems({**grid(), "rows": rows})
    narrow = {**grid(), "rows": [[{**number, "width": 3}, {**pie([1, 2]), "width": 1}, {**number, "width": 3}]]}
    assert '"rows 1 2" is too small for a chart' in problems(narrow)


def bullets(count, words):
    return {"kind": "bullets", "items": [(WORDS["en"] * 3)[:words].strip()] * count}


def table(rows):
    return {"kind": "table", "columns": ["Place", "Price"], "rows": [[f"Place {i}", i] for i in range(rows)]}


def corrected(asked, said):
    """The grid after somebody did what each line of the refusal says, and the slides for the rows without room."""
    rows = [[dict(one) for one in row] for row in asked["rows"]]
    alone = [int(row) - 1 for row in re.findall(r'"rows (\d)" has no room beside the others', said)]
    for row, place, key, most in re.findall(r'"rows (\d) (\d) (items|text)" is too long \(\d+ characters\)\. Use at most (\d+)', said):
        one = rows[int(row) - 1][int(place) - 1]
        one[key] = [item[:int(most)] for item in one[key]] if key == "items" else one[key][:int(most)]
    kept = [row for at, row in enumerate(rows) if at not in alone]
    return [{**asked, "rows": kept}, *({**asked, "rows": [rows[at]]} for at in alone)]


TEXT = {"kind": "text", "text": WORDS["en"] * 3}
CROWDED = {
    "texts above a table": [[bullets(6, 95), TEXT], [table(5)]],
    "three rows with a long table": [[bullets(3, 90), bullets(3, 90)], [TEXT], [table(8)]],
    "a number, texts and a chart": [[{"kind": "number", "number": "4", "label": "x"}, TEXT], [bullets(4, 120)], [{**pie([1, 2]), "title": "P"}]],
    "texts alone": [[bullets(4, 160)], [TEXT, TEXT], [{**TEXT, "title": "More"}]],
    "two long texts": [[{**TEXT, "text": WORDS["en"] * 25}] * 2],
}


@pytest.mark.parametrize("rows", CROWDED.values(), ids=CROWDED)
def test_a_crowded_grid_is_corrected_in_one_round(rows):
    """Each limit counts together with the others, so none becomes smaller in the next round."""
    asked = {**grid(), "rows": rows}
    said = problems(asked)
    assert "Use at most" in said or "of its own" in said
    made(*corrected(asked, said))


def test_a_table_gets_its_place_when_the_texts_can_be_smaller():
    words = {"kind": "text", "text": (WORDS["en"] * 4)[:240]}
    assert_tidy(made({**grid(), "rows": [[words, words], [table(6)]]}))


def test_a_row_without_room_says_so_once():
    said = problems({**grid(), "rows": CROWDED["three rows with a long table"]})
    assert 'Slide 1 (grid): "rows 3" has no room beside the others. Put it on a slide of its own.' in said
    assert "too large for its place" not in said and "there is no room" not in said


def test_a_table_that_only_fits_alone_is_told_so():
    words = {"kind": "table", "columns": ["Place", "What we saw"], "rows": [[f"Place {i}", WORDS["en"][:38]] for i in range(8)]}
    asked = {**grid(), "rows": [[words, TEXT, {**words, "width": 1}]]}
    said = problems(asked)
    assert '"rows 1 1" is a table too large for its place. Put it on a slide of its own.' in said and "for a slide" not in said
    made({**grid(), "rows": [[words]]})
    long = {**words, "rows": [["Place", "x" * 8 + " word" * 80]] * 8}
    assert '"rows 1 1" is a table too large for a slide. Use fewer rows, columns or words.' in design({**grid(), "rows": [[long]]}, filename="b.pptx")


def test_random_grids_need_one_correction_for_their_size():
    chance, done = random.Random(7), 0
    words = lambda low, high: (WORDS["en"] * 5)[:chance.randint(low, high)].strip()  # noqa: E731
    kinds = [
        lambda: {"kind": "text", "text": words(100, 480)},
        lambda: {"kind": "bullets", "items": [words(30, 130) for _ in range(chance.randint(2, 6))]},
        lambda: {"kind": "quote", "text": words(20, 150)}, lambda: table(chance.randint(1, 6)), lambda: pie([1, 2]),
        lambda: {"kind": "number", "number": "48%", "label": words(5, 50)},
    ]
    for at in range(100):
        rows = [[chance.choices(kinds, [5, 5, 1, 1, 1, 1])[0]() for _ in range(2)] for _ in range(2)]
        said = design({**grid(), "rows": rows}, filename="a.pptx")
        if "is ready" in said or "of its own" in said or "for a slide" in said:
            continue
        done += 1
        assert "is ready" in design(*corrected({**grid(), "rows": rows}, said), filename="a.pptx"), (at, said)
    assert done > 15


def test_a_problem_of_another_kind_is_told_with_those_of_the_size():
    said = problems({**grid(), "rows": [*CROWDED["texts above a table"], [image("none.png")]]})
    assert "Use at most" in said and "there is no picture" in said


def test_negative_values_are_not_cut_off():
    bars = [{"label": "A", "value": -3}, {"label": "B", "value": 5}]
    frame = next(s for s in made({**slide("columns"), "bars": bars}).slides[0].shapes if s.has_chart)
    assert frame.chart.value_axis.minimum_scale < -3


def chart_of(asked, **rest):
    return next(s for s in made(asked, **rest).slides[0].shapes if s.has_chart)


MILLIONS = {"unit": "€", "labels": ["North", "Northern Italy"], "series": [{"name": "S", "values": [1234567, 82873]}]}


@pytest.mark.parametrize("kind", ["bar", "column", "line", "stacked"])
def test_a_number_at_a_bar_never_breaks_over_two_lines(kind):
    labels = list(chart_of(grid({"kind": "chart", "chart": kind, **MILLIONS})).chart._chartSpace.iter(qn("c:dLbls")))
    assert labels and all(one.find(f"{qn('c:txPr')}/{qn('a:bodyPr')}").get("wrap") == "none" for one in labels)


@pytest.mark.parametrize("language, number", [("en", "€1,234,567"), ("el", "1.234.567 €")])
@pytest.mark.parametrize("cards", [1, 2, 3])
def test_the_number_of_the_longest_bar_stays_in_its_card(cards, language, number):
    frame = chart_of(grid(*[{"kind": "chart", "chart": "bar", **MILLIONS}] * cards), language=language)
    size = frame.chart.plots[0].data_labels.font.size.pt
    bars = frame.width / Inches(1) - fitting.width("Northern Italy", frame.chart.category_axis.tick_labels.font.size.pt, "Arial")
    beside = bars * (1 - 1234567 / frame.chart.value_axis.maximum_scale)
    assert fitting.width(number, size, "Arial", True) < beside < bars * 0.7


@pytest.mark.parametrize("kind", ["bar", "column"])
def test_the_number_of_a_negative_bar_does_not_cover_the_labels(kind):
    block = {"kind": "chart", "chart": kind, **MILLIONS, "series": [{"name": "S", "values": [-1234567, 900000]}]}
    frame = chart_of(grid(block, {"kind": "text", "text": "x"}))
    axis, size = frame.chart.value_axis, frame.chart.plots[0].data_labels.font.size.pt
    room = (-1234567 - axis.minimum_scale) / (axis.maximum_scale - axis.minimum_scale)
    if kind == "bar":
        assert room * frame.width / Inches(1) > fitting.width("−€1,234,567", size, "Arial", True)
    else:
        assert room * frame.height / Inches(1) > size / 72


def test_numbers_follow_the_language():
    tier = {"value": 800000, "text": "x"}
    two = {"type": "towers", "title": "T", **BASE, "unit": "€", "tiers": [tier, {"value": 250000.5, "text": "y"}]}

    def shown(language):
        return [s.text_frame.text.replace(" ", " ") for s in made(two, language=language).slides[0].shapes if s.has_text_frame]
    assert "800.000,00 €" in shown("el")
    assert "€800,000.00" in shown("en")


# -- themes ---------------------------------------------------------------------------------------------------------

THEMES = {
    "neutral": {}, "light": {"main": "FFD500", "dark": "FFF3B0", "accent": "FFE97F", "text": "777777", "panel": "FFFFFF"},
    "dark": {"main": "000000", "dark": "000000", "accent": "111111", "text": "000000", "panel": "000000"},
    "middle": {"main": "808080", "dark": "7F7F7F", "accent": "777777", "text": "888888", "panel": "808080"},
    "loud": {"main": "#ff0000", "dark": "00FF00", "accent": "0000FF", "text": "FF00FF", "panel": "00FFFF"},
}


def light(color):
    parts = [int(color[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    parts = [p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
    return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2] + 0.05


def color_of(fill, colors):
    found = next(iter(fill))
    name = {"bg1": "lt1", "bg2": "lt2", "tx1": "dk1", "tx2": "dk2"}.get(found.get("val"), found.get("val"))
    return colors.get(name, name)


@pytest.mark.parametrize("mood", MOODS)
@pytest.mark.parametrize("theme", [*THEMES, *PALETTES])
def test_words_can_be_read_in_every_theme(theme, mood):
    words = ({"kind": "text", "text": "Words"}, {"kind": "number", "number": "4", "label": "Words"},
             {"kind": "quote", "text": "Words", "by": "Name"})
    emphasis = [{**block, "title": "Title", "emphasis": yes} for block in words for yes in (True, False)]
    look = {"name": theme} if theme in PALETTES else THEMES[theme]
    prs = made(*map(slide, ELEMENTS), *map(cover, COVERS), {**grid(), "rows": [emphasis[:3], emphasis[3:]]},
               grid(sample_block("table")), grid(pie([3, 2])), theme={**look, "mood": mood, "contact": "Name", "logo_text": "Logo"})
    part = next(r.target_part for r in prs.slide_master.part.rels.values() if r.reltype.endswith("/theme"))
    scheme = parse_xml(part.blob).find(f".//{qn('a:clrScheme')}")
    colors = {slot.tag.split("}")[1]: slot[0].get("val") for slot in scheme}
    for drawn in prs.slides:
        grounds = [(0, 0, prs.slide_width, prs.slide_height,
                    color_of(drawn.slide_layout._element.find(f".//{qn('p:bgPr')}/{qn('a:solidFill')}"), colors))]
        for shape in drawn.shapes:
            place = (shape.left, shape.top, shape.left + shape.width, shape.top + shape.height)
            words = [(run, None) for run in shape._element.iter(qn("a:r"))] if not shape.has_table else [
                (run, cell.find(f"{qn('a:tcPr')}/{qn('a:solidFill')}"))
                for cell in shape._element.iter(qn("a:tc")) for run in cell.iter(qn("a:r"))]
            for run, own in words:
                x, y = (place[0] + place[2]) / 2, (place[1] + place[3]) / 2
                on = color_of(own, colors) if own is not None else [g[4] for g in grounds if g[0] <= x <= g[2] and g[1] <= y <= g[3]][-1]
                look = run.find(qn("a:rPr"))
                big = int(look.get("sz")) >= (1400 if look.get("b") == "1" else 1800)
                dark, pale = sorted((light(color_of(look.find(qn("a:solidFill")), colors)), light(on)))
                assert pale / dark >= (3 if big else 4.5), (theme, shape.name, run.findtext(qn("a:t")))
            fill = shape._element.find(f"{qn('p:spPr')}/{qn('a:solidFill')}")
            if fill is not None:
                grounds.append((*place, color_of(fill, colors)))


@pytest.mark.parametrize("name", PALETTES)
def test_a_named_theme_keeps_its_own_colours_for_words(name):
    """No fallback of the contrast check is needed for the main pairs, so the theme looks as it was chosen."""
    theme = Theme.of({"name": name})
    pairs = [("FFFFFF", theme.main), ("FFFFFF", theme.accent), ("FFFFFF", theme.dark), (theme.main, theme.pale),
             (theme.main, theme.panel), (theme.mute, "FFFFFF"), (theme.soft, theme.dark), (theme.on_dark, theme.main)]
    for one, two in pairs:
        pale, dark = sorted((light(one), light(two)), reverse=True)
        assert pale / dark >= 4.5, (name, one, two)


def test_a_mood_changes_the_grounds_and_the_font_of_the_titles():
    def look(mood, **theme):
        prs = made(slide("big_number"), theme={"mood": mood, **theme})
        ground = prs.slides[0].slide_layout._element.find(f".//{qn('p:bgPr')}/{qn('a:solidFill')}")[0].get("val")
        part = next(r.target_part for r in prs.slide_master.part.rels.values() if r.reltype.endswith("/theme"))
        return ground, parse_xml(part.blob).find(f".//{qn('a:majorFont')}/{qn('a:latin')}").get("typeface")
    assert [look(mood) for mood in MOODS] == [("tx2", "Arial"), ("accent4", "Arial"), ("bg1", "Times New Roman")]
    assert look("formal", font="Calibri")[1] == "Calibri"


def test_own_colours_change_a_named_theme():
    assert Theme.of({"name": "forest", "main": "112233"}).main == "112233"
    assert Theme.of({"name": "forest", "main": "112233"}).dark == PALETTES["forest"][1]["dark"]


def test_the_theme_lies_in_the_file():
    prs = made(slide("steps"), theme={"main": "0043FF", "font": "Calibri"})
    part = next(r.target_part for r in prs.slide_master.part.rels.values() if r.reltype.endswith("/theme"))
    assert b"0043FF" in part.blob and b'<a:latin typeface="Calibri"' in part.blob


# -- pictures -------------------------------------------------------------------------------------------------------


def image(name="photo.png", **rest):
    return {"kind": "image", "image_path": name, "alt": "A photo", **rest}


def test_a_picture_fills_its_box_without_distortion_and_has_alt_text():
    drawn = next(s for s in made(grid(image(), {"kind": "text", "text": "x"})).slides[0].shapes if hasattr(s, "image"))
    shown = 800 * (1 - drawn.crop_left - drawn.crop_right) / (400 * (1 - drawn.crop_top - drawn.crop_bottom))
    assert shown == pytest.approx(drawn.width / drawn.height, rel=0.01)
    assert drawn._element.nvPicPr.cNvPr.get("descr") == "A photo"


def test_a_whole_picture_is_not_cut():
    sides = {"type": "image_text", "title": "T", **BASE, "image_path": "photo.png", "alt": "A plan", "text": "x"}
    for asked in (grid(image(whole=True)), {**sides, "whole": True}):
        for mood in MOODS:
            drawn = next(s for s in made(asked, theme={"mood": mood}).slides[0].shapes if hasattr(s, "image"))
            assert drawn.width / drawn.height == pytest.approx(2, rel=0.01) and not drawn.crop_left and not drawn.crop_top


def test_the_words_on_a_photo_stand_on_a_panel():
    shapes = list(made(slide("image_full")).slides[0].shapes)
    order = [("picture" if hasattr(s, "image") else "words" if s.has_text_frame and s.text_frame.text else "panel") for s in shapes]
    assert order == ["picture", "panel", "words", "words"]


def test_a_person_without_a_photo_gets_initials():
    people = [{"name": "Maria Example", "role": "Lead"}, {"name": "Νίκος", "role": "Lead", "image_path": "photo.png"}]
    shapes = list(made({"type": "team", "title": "T", **BASE, "people": people}).slides[0].shapes)
    assert "ME" in [s.text_frame.text for s in shapes if s.has_text_frame] and sum(hasattr(s, "image") for s in shapes) == 1


def test_a_photo_that_lies_on_its_side_is_turned(workdir):
    photo, exif = Image.new("RGB", (400, 200)), Image.Exif()
    exif[0x0112] = 6
    photo.save(workdir / "phone.jpg", exif=exif)
    drawn = next(s for s in made(grid(image("phone.jpg"))).slides[0].shapes if hasattr(s, "image"))
    assert drawn.image.size == (200, 400)


def test_wrong_pictures_are_problems(workdir, monkeypatch):
    (workdir / "text.png").write_text("no picture")
    Image.new("RGB", (30, 30)).save(workdir / "moving.gif")
    (workdir / "moving.gif").rename(workdir / "gif.png")
    Image.new("1", (9000, 9000)).save(workdir / "bomb.png")
    said = problems(*(grid(image(name)) for name in ("text.png", "gif.png", "bomb.png", "none.png", "../../etc/passwd")),
                    grid({"kind": "image", "image_path": "photo.png"}))
    for number, part in enumerate(("not a PNG or JPEG", "not a PNG or JPEG", "pixels", "there is no picture", "there is no picture",
                                   '"rows 1 1 alt" is missing'), 1):
        assert any(line.startswith(f"Slide {number} ") and part in line for line in said.splitlines()), said
    monkeypatch.setattr(pictures, "MAX_BYTES", 10)
    assert "larger than" in problems(grid(image()))


def test_a_logo_is_shown_whole():
    drawn = next(s for s in made(slide("cover"), theme={"image_path": "photo.png"}).slides[0].shapes if hasattr(s, "image"))
    assert drawn.width / drawn.height == pytest.approx(2, rel=0.01) and not drawn.crop_left


# -- problems -------------------------------------------------------------------------------------------------------


def test_all_problems_come_at_once():
    said = problems(
        {"type": "pyramid", "title": "T"}, {"type": "closing", "title": "T", "text": "x"},
        {**slide("steps"), "steps": [{"title": "a", "text": "b"}]}, {**slide("cover"), "color": "red"},
        {**slide("columns"), "highlight": "no such"}, {**slide("big_number"), "text": "word " * 200}, "no slide",
        {**slide("outlook"), "columns": ["a", "b"]}, theme={"main": "blue"}, language="")
    for part in ('Deck: "language"', 'Deck: "theme main"', "Slide 1 (pyramid): the \"type\" must be one of: cover",
                 'Slide 2 (closing): "notes" is missing.', 'Slide 3 (steps): "steps" needs 3 to 4 entries, not 1.',
                 'Slide 4 (cover): "color" is not a known field', 'Slide 5 (columns): "highlight" must be one of',
                 'Slide 6 (big_number): "text" is too long', "Slide 7", 'Slide 8 (outlook): "rows 1 values" needs one value'):
        assert part in said, said
    assert "Traceback" not in said


@pytest.mark.parametrize("bad", [None, 7, "x", [], {}, [None], [[1]], {"a": 1}, float("nan"), True])
def test_nonsense_never_breaks_the_tool(bad):
    for name, element in ELEMENTS.items():
        for key in element.fields.fields:
            assert isinstance(design({**slide(name), key: bad}), str)
    for kind, block in BLOCKS.items():
        for key in block.fields.fields:
            assert isinstance(design(grid({**sample_block(kind), key: bad})), str)
    assert isinstance(deck.design_presentation(DECK, bad, bad, bad, bad), str)
    made(slide("steps"))
    assert isinstance(deck.revise_presentation(DECK, bad), str)
    assert isinstance(deck.revise_presentation(DECK, [bad, {"action": bad}, {"action": "set", "theme": bad}]), str)


def versus(**rest):
    return {"type": "comparison", "title": "T", **BASE, "columns": ["Plan A", "Plan B"],
            "rows": [{"label": "Price", "values": [10, 20]}, {"label": "Support", "values": ["mail", True]}], **rest}


def test_a_highlight_that_names_no_column_marks_none():
    def looks(asked):
        return [shape._element.xml for shape in made(asked).slides[0].shapes]
    assert looks(versus(highlight="Price")) == looks(versus()) != looks(versus(highlight="Plan B"))
    made(versus(highlight="Price"))
    assert "highlight" not in json.loads(deck.read_presentation_plan(DECK))["slides"]["1"]


def test_a_row_of_a_comparison_may_have_a_unit():
    rows = [{"label": "Price", "unit": "€", "values": [10, 20]}, {"label": "Support", "unit": "h", "values": [24, "none"]}]
    words = [s.text_frame.text.replace("\u00a0", " ") for s in made(versus(rows=rows)).slides[0].shapes if s.has_text_frame]
    assert "€10" in words and "24 h" in words and "none" in words
    assert 'not "12"' in design(versus(rows=[{"label": "Price", "unit": "€", "values": ["12", 14]}, rows[1]]))


def test_at_most_forty_slides_and_no_control_characters():
    assert "1 to 40" in problems(*[slide("steps")] * 41)
    assert made({**slide("steps"), "title": "Good\x00\x0b\ud800 one"}).slides[0].shapes.title.text_frame.text == "Good one"


def test_a_wrong_file_name_is_a_sentence():
    assert "must end with .pptx" in design(slide("steps"), filename="deck.docx")


# -- the stored plan ------------------------------------------------------------------------------------------------


def titled(title):
    return {**slide("steps"), "title": title}


def titles():
    return "".join(s.shapes.title.text_frame.text for s in opened().slides)


def revise(*changes):
    return deck.revise_presentation(DECK, list(changes))


@pytest.mark.parametrize("changes, after", [
    ([{"action": "replace", "number": 2, "slide": titled("X")}], "AXCD"),
    ([{"action": "insert", "after": 0, "slide": titled("X")}, {"action": "insert", "after": 4, "slide": titled("Y")}], "XABCDY"),
    ([{"action": "delete", "number": 1}, {"action": "delete", "number": 3}], "BD"),
    ([{"action": "move", "number": 4, "to": 2}], "ADBC"), ([{"action": "move", "number": 1, "to": 3}], "BCAD"),
    ([{"action": "delete", "number": 1}, {"action": "insert", "after": 2, "slide": titled("X")},
      {"action": "replace", "number": 4, "slide": titled("Y")}], "BXCY"),
])
def test_changes_count_the_slides_as_they_were(changes, after):
    made(*map(titled, "ABCD"))
    assert "is ready" in revise(*changes)
    assert titles() == after


@pytest.mark.parametrize("first, second", [
    (one, two) for one in ("replace", "delete", "move") for two in ("replace", "delete", "move") if {one, two} != {"replace", "move"}])
def test_changes_that_would_lose_each_other_are_refused(first, second):
    made(*map(titled, "ABCD"))
    asked = {"replace": {"slide": titled("X")}, "delete": {}, "move": {"to": 4}}
    said = revise(*({"action": one, "number": 2, **asked[one]} for one in (first, second)))
    assert "Change 2: slide 2 is already changed by an earlier change" in said and titles() == "ABCD"


@pytest.mark.parametrize("turned", [1, -1])
def test_a_slide_can_be_replaced_and_moved_in_one_call(turned):
    made(*map(titled, "ABCD"))
    changes = [{"action": "replace", "number": 2, "slide": titled("X")}, {"action": "move", "number": 2, "to": 4}]
    assert "is ready" in revise(*changes[::turned])
    assert titles() == "ACDX"


def test_the_theme_and_the_title_change():
    made(slide("cover"), theme={"main": "0043FF", "contact": "Name"})
    revise({"action": "set", "title": "New", "theme": {"accent": "#ff1200", "contact": None}})
    plan = json.loads(deck.read_presentation_plan(DECK))
    assert plan["title"] == "New" and plan["theme"] == {"main": "0043FF", "accent": "FF1200"}


def test_the_answer_names_the_titles_that_are_gone():
    made(*map(titled, "ABCD"))
    said = revise({"action": "replace", "number": 2, "slide": titled("X")}, {"action": "delete", "number": 4})
    assert said.startswith(f'"{DECK}" is ready, with 3 slides:\n1. A\n2. X\n3. C\nNo longer in the deck: "B", "D".\n')
    assert "No longer" not in revise({"action": "replace", "number": 1, "slide": titled("A")}, {"action": "move", "number": 1, "to": 2})


def test_wrong_changes_leave_the_file_as_it_is():
    made(titled("A"), titled("B"))
    before = Path(utils.workdir_path(DECK)).read_bytes()
    said = revise({"action": "delete", "number": 3}, {"action": "paint"}, {"action": "replace", "number": 1})
    assert "there is no slide 3" in said and 'Change 2: the "action"' in said and 'Change 3: "slide" is missing' in said
    assert '"notes" is missing' in revise({"action": "replace", "number": 1, "slide": {"type": "closing", "title": "T", "text": "x"}})
    assert "already changed" in revise({"action": "delete", "number": 1}, {"action": "delete", "number": 1})
    assert "1 to 40" in revise({"action": "delete", "number": 1}, {"action": "delete", "number": 2})
    assert Path(utils.workdir_path(DECK)).read_bytes() == before


def test_problems_say_which_numbers_they_use():
    made(*map(titled, "ABC"))
    before = revise({"action": "delete", "number": 9})
    assert before.startswith("Nothing was changed. Slides are numbered as they were before this call.\n")
    after = revise({"action": "delete", "number": 1}, {"action": "replace", "number": 3, "slide": {"type": "steps"}})
    assert after.startswith("Nothing was changed. Slides are numbered as they would be after the changes.\nSlide 2 (steps)")


def test_a_problem_of_a_changed_slide_says_which_change_it_is():
    """The program before this one corrects a change by its number."""
    made(*map(titled, "ABC"))
    said = revise({"action": "insert", "after": 0, "slide": titled("X")}, {"action": "replace", "number": 3, "slide": {"type": "steps"}},
                  {"action": "set", "theme": {"name": "no such"}})
    assert 'Slide 4 (steps), change 2 slide: "title" is missing.' in said and 'Deck: "theme name"' in said


def test_a_slide_without_a_type_says_so_and_a_wrong_one_stands_in_plain_words():
    """The backend reads the number and the type of a slide before its problem."""
    said = problems({"title": "T"}, {"type": "two (c): x\ny-z", "title": "T"}, "no slide")
    assert 'Slide 1 (no type): "type" is missing. It must be one of: cover' in said
    assert 'Slide 2 (two c x y-z): the "type" must be one of: cover' in said and "Slide 3 (no type): " in said


def asked_to_look(**arguments):
    from powerpoint_mcp.server import mcp

    content, _ = asyncio.run(mcp.call_tool("check_presentation", {"filename": DECK, **arguments}))
    return content[0].text


def test_a_look_at_a_plan_says_the_same_and_writes_no_file(workdir):
    before = sorted(workdir.iterdir())
    wrong = {"title": "T", "language": "en", "slides": [{**slide("steps"), "notes": ""}], "theme": {"name": "no such"}}
    said = asked_to_look(**wrong)
    assert sorted(workdir.iterdir()) == before
    assert said == deck.design_presentation(DECK, **wrong) and "notes" in said and "theme name" in said
    assert asked_to_look(**{**wrong, "slides": [slide("steps")], "theme": None}) == "The plan has no problem."
    assert sorted(workdir.iterdir()) == before


def test_a_look_at_changes_says_the_same_and_leaves_the_file():
    made(*map(titled, "AB"))
    before = Path(utils.workdir_path(DECK)).read_bytes()
    wrong = [{"action": "replace", "number": 2, "slide": {"type": "steps"}}]
    assert asked_to_look(changes=wrong) == revise(*wrong)
    assert asked_to_look(changes=[{"action": "delete", "number": 1}]) == "The plan has no problem."
    assert Path(utils.workdir_path(DECK)).read_bytes() == before


def test_a_client_is_not_offered_the_look_and_can_call_it():
    from mcp.shared.memory import create_connected_server_and_client_session

    from powerpoint_mcp.server import mcp

    async def ask():
        async with create_connected_server_and_client_session(mcp._mcp_server) as client:
            listed = [tool.name for tool in (await client.list_tools()).tools]
            return listed, await client.call_tool("check_presentation", {"filename": DECK, "changes": [{}]})

    listed, answer = asyncio.run(ask())
    assert "design_presentation" in listed and "check_presentation" not in listed
    assert not answer.isError and answer.content[0].text.startswith("Nothing was changed.")


def test_the_plan_survives_a_save_by_another_program():
    made(titled("A"), slide("columns"), grid(sample_block("table")))
    opened().save(utils.workdir_path(DECK))
    assert "is ready" in revise({"action": "delete", "number": 2})


def _text(prs):
    prs.slides[0].shapes[2].text_frame.text = "Mine"


def _notes(prs):
    prs.slides[0].notes_slide.notes_text_frame.text = "Mine"


def _moved(prs):
    prs.slides[0].shapes[2].left += Inches(1)


@pytest.mark.parametrize("by_hand", [_text, _notes, _moved])
def test_changes_by_hand_are_not_lost(by_hand):
    made(titled("A"), titled("B"))
    prs = opened()
    by_hand(prs)
    prs.save(utils.workdir_path(DECK))
    before = Path(utils.workdir_path(DECK)).read_bytes()
    assert "Somebody changed slide 1 by hand" in revise({"action": "delete", "number": 2})
    assert "by hand" in deck.read_presentation_plan(DECK)
    assert Path(utils.workdir_path(DECK)).read_bytes() == before


def test_a_new_deck_does_not_replace_work_by_hand():
    made(titled("A"))
    assert "is ready" in design(titled("B"))
    prs = opened()
    _text(prs)
    prs.save(utils.workdir_path(DECK))
    said = design(titled("C"))
    assert "changed slide 1 by hand" in said and "another filename" in said
    assert titles() == "B"


@pytest.mark.parametrize("kind", ["sent", "broken", "link"])
def test_a_new_deck_does_not_replace_a_file_of_somebody_else(workdir, kind):
    if kind == "sent":
        Presentation().save(workdir / DECK)
    elif kind == "broken":
        (workdir / DECK).write_text("x")
    else:
        (workdir / DECK).symlink_to(workdir / "elsewhere.pptx")
    before = (workdir / DECK).read_bytes() if kind != "link" else b""
    said = design(titled("A"))
    assert said.startswith("The deck was not made.") and f'already a "{DECK}"' in said and "another filename" in said
    assert (workdir / DECK).is_symlink() if kind == "link" else (workdir / DECK).read_bytes() == before


def test_links_are_not_followed(workdir):
    made(titled("A"))
    (workdir / "link.pptx").symlink_to(workdir / DECK)
    (workdir / "link.png").symlink_to(workdir / "photo.png")
    assert "There is no file" in deck.read_presentation_plan("link.pptx")
    assert "there is no picture" in design(grid(image("link.png")), filename="other.pptx")


def packed(path, parts):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as package:
        for name, blob in parts:
            package.writestr(name, blob)


@pytest.mark.parametrize("parts", [[("ppt/presentation.xml", bytes(utils.MAX_GROWTH + 10 ** 6))], [(f"{i}.xml", b"") for i in range(utils.MAX_ENTRIES + 1)]])
def test_a_file_that_is_too_large_when_unpacked_is_not_opened(workdir, parts, monkeypatch):
    packed(workdir / DECK, parts)
    monkeypatch.setattr(deck, "Presentation", None)
    assert "is too large when it is unpacked" in deck.read_presentation_plan(DECK)
    with pytest.raises(ValueError, match="too large when it is unpacked"):
        presentation_manager.inspect_presentation(schemas.InspectPresentationInput(filename=DECK))


def test_a_file_with_many_photos_may_be_opened(workdir):
    photo = os.urandom(5 * 10 ** 6)
    packed(workdir / DECK, [("ppt/presentation.xml", bytes(10 ** 7)), *((f"ppt/media/{i}.jpg", photo) for i in range(40))])
    utils.check_package(str(workdir / DECK))


def test_files_without_a_plan(workdir):
    Presentation().save(workdir / DECK)
    (workdir / "broken.pptx").write_text("x")
    assert "holds no plan" in revise({"action": "delete", "number": 1}) and "other tools" in deck.read_presentation_plan(DECK)
    assert "cannot be opened" in deck.read_presentation_plan("broken.pptx")
    assert "There is no file" in deck.read_presentation_plan("none.pptx")


def test_pictures_of_a_plan_come_from_its_own_file(workdir):
    """Whoever sends a deck cannot name a file of somebody else in its plan."""
    made(titled("A"), grid(image()))
    Image.new("RGB", (800, 400), "red").save(workdir / "secret.png")
    prs = opened()
    part = next(r.target_part for r in prs.part.rels.values() if r.reltype.endswith("/customXml"))
    part._blob = part.blob.replace(b"photo.png", b"secret.png").replace(b'"secret.png": "', b'"secret.png": "0')
    prs.save(workdir / DECK)
    assert "no longer in the file" in revise({"action": "delete", "number": 1})


def test_a_picture_is_kept_when_its_file_is_gone(workdir):
    made(titled("A"), grid(image("photo.png")), slide("cover"), theme={"image_path": "photo.png"})
    (workdir / "photo.png").unlink()
    again = grid(image("r0_photo.png"), {"kind": "text", "text": "New words"})  # the name as another conversation says it
    assert "is ready" in revise({"action": "delete", "number": 1}, {"action": "replace", "number": 2, "slide": again})
    assert "is ready" in revise({"action": "move", "number": 1, "to": 2})


# -- what the model and the backend see -------------------------------------------------------------------------------


def names(kind):
    if isinstance(kind, fields.Fields):
        for key, inner in kind.fields.items():
            yield key
            yield from names(inner)
    elif isinstance(kind, fields.Items):
        yield from names(kind.of)
    elif isinstance(kind, fields.OneKind):
        for inner in kind.kinds.values():
            yield from names(inner)


def test_no_field_is_called_data():
    """The backend gives names of files to a conversation, and does not look inside a field of that name."""
    found = {name for element in ELEMENTS.values() for name in names(element.fields)}
    assert "image_path" in found and "data" not in found


def test_the_description_does_not_send_the_model_to_the_user_first():
    assert "Ask the user first" not in describe() and "at most one question" in describe()


def test_the_description_names_every_field_and_stays_short():
    told = describe()
    for element in ELEMENTS.values():
        assert all(name in told for name in names(element.fields))
    assert all(f"- {name}:" in told for name in (*ELEMENTS, *BLOCKS))
    assert all(f"{name} = " in told for name in (*PALETTES, *MOODS, *ILLUSTRATIONS))
    assert len(told) < 2500 * 3.4  # tokens have more than that in English


def test_the_tools_are_offered_and_answer():
    from powerpoint_mcp.server import mcp

    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}
    assert {"design_presentation", "revise_presentation", "read_presentation_plan", "create_presentation"} <= set(tools)
    assert set(tools["revise_presentation"].inputSchema["properties"]) == {"filename", "changes"}
    asyncio.run(mcp.call_tool("design_presentation", {
        "filename": DECK, "title": "T", "language": "en", "slides": [slide("steps")]}))
    assert len(opened().slides) == 1


def test_only_four_files_are_worked_on_at_once(monkeypatch):
    from powerpoint_mcp import server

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

    for name in ("design_presentation", "revise_presentation", "read_presentation_plan"):
        monkeypatch.setattr(deck, name, work)

    async def many():
        await asyncio.gather(*(call for _ in range(4) for call in (
            server.design_presentation(DECK, "T", "en", []), server.revise_presentation(DECK, []), server.read_presentation_plan(DECK))))

    asyncio.run(many())
    assert most == 4


def test_looks_leave_places_for_the_files(monkeypatch):
    from powerpoint_mcp import server

    looks, may_end = [], threading.Event()

    def look(*_):
        looks.append(1)
        may_end.wait(5)
        return ""

    monkeypatch.setattr(deck, "check_presentation", look)
    monkeypatch.setattr(deck, "design_presentation", lambda *_: "made")

    async def many():
        waiting = [asyncio.create_task(server.check_presentation(DECK)) for _ in range(6)]
        await asyncio.sleep(0.1)
        try:
            async with asyncio.timeout(2):
                assert await server.design_presentation(DECK, "T", "en", []) == "made"
            assert len(looks) == 1
        finally:
            may_end.set()
            await asyncio.gather(*waiting)

    asyncio.run(many())


def test_a_deck_opens_again_after_a_save():
    prs = made(*map(slide, ELEMENTS))
    again = io.BytesIO()
    prs.save(again)
    assert len(Presentation(again).slides) == len(ELEMENTS)


@pytest.mark.parametrize("own, given, shown", [(None, "city", "city"), ("network", "city", "network"), (None, "no such thing", None), (None, 5, None),
                                               (None, None, None)])
def test_an_illustration_in_the_theme_goes_to_the_opening(own, given, shown):
    theme = {"mood": "light", "illustration": given}
    first = {"type": "cover", "title": "A title", **BASE, **({"illustration": own} if own else {})}
    made(first, theme=theme)
    plan = check_plan({"title": "T", "language": "en", "theme": theme, "slides": [first, {**slide("closing"), "illustration": None}]})[0]
    assert [one.get("illustration") for one in plan["slides"]] == [shown, None] and plan["theme"] == {"mood": "light"}
    made(slide("agenda"), theme=theme)


def test_money_on_a_slide_has_cents_everywhere_or_nowhere():
    table = {"kind": "table", "columns": ["Item", "Cost (€)"], "rows": [["A", 2700], ["B", 1250.4]]}
    sides = [{"label": "A", "number": "1", "change": 12.5, "text": "Words"}, {"label": "B", "number": "2", "change": 3, "text": "Words"}]
    options = {"type": "comparison", "title": "Plans", **BASE, "columns": ["A", "B"], "rows": [
        {"label": "Price", "unit": "€", "values": [12.5, 9]}, {"label": "Size", "values": [2.5, "large"]}]}
    prs = made(grid(table), {"type": "two_sides", "title": "Sides", **BASE, "unit": "€", "sides": sides}, options)
    said = "\n".join(s.text_frame.text for one in prs.slides for s in one.shapes if s.has_text_frame)
    cells = [cell.text for one in prs.slides for shape in one.shapes if shape.has_table for row in shape.table.rows for cell in row.cells]
    assert "2,700.00" in cells and "1,250.40" in cells
    assert all(one in said + "\n".join(cells) for one in ("+€12.50", "+€3.00", "€12.50", "€9.00", "2.5"))


def test_a_new_illustration_in_the_theme_changes_the_opening():
    made({"type": "cover", "title": "T", "illustration": "city", **BASE})

    def change(name):
        said = deck.revise_presentation(DECK, [{"action": "set", "theme": {"illustration": name}}])
        return said, json.loads(deck.read_presentation_plan(DECK).split("\n")[0])["slides"]["1"].get("illustration")
    assert change("network")[1] == "network" and change(None)[1] is None
    assert '"illustration" must be one of' in change("no such")[0]
    design(slide("agenda"), filename="b.pptx")
    assert '"illustration" is not a known field' in deck.revise_presentation("b.pptx", [{"action": "set", "theme": {"illustration": "city"}}])
