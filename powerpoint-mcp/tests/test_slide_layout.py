"""Slides use their whole width, and their titles can be read.

Run from powerpoint-mcp/:
    pip install pytest python-pptx pydantic && python -m pytest tests
"""

import json
import sys
from pathlib import Path

import pytest
from pptx import Presentation
from pptx.util import Inches, Length, Pt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from powerpoint_mcp import presentation_manager as pm  # noqa: E402
from powerpoint_mcp import schemas, utils  # noqa: E402
from powerpoint_mcp.themes import THEMES  # noqa: E402

DECK = "deck.pptx"
TWO_LINES = "Greek Residential Real Estate Market 2025 — Overview"
VERY_LONG = TWO_LINES + " of Prices, Demand and Supply in Athens, Thessaloniki and the Islands to 2027"


@pytest.fixture(autouse=True)
def workdir(tmp_path, monkeypatch):
    monkeypatch.setattr(utils, "WORKDIR", str(tmp_path))
    return tmp_path


def outline(*slides, theme="corporate_blue"):
    pm.create_deck_from_outline(schemas.CreateDeckFromOutlineInput(
        filename=DECK, theme_name=theme, outline=[{"bullets": ["one", "two", "three"], **s} for s in slides]))


def scaffold(theme="corporate_blue"):
    pm.apply_corporate_scaffolding(schemas.ApplyCorporateScaffoldingInput(
        filename=DECK, theme_name=theme, presentation_title=TWO_LINES, subtitle="Sub"))


def slides():
    return list(Presentation(utils.workdir_path(DECK)).slides)


def shape_with(slide, text):
    return next(s for s in slide.shapes if s.has_text_frame and s.text_frame.text == text)


def size(shape):
    return shape.text_frame.paragraphs[0].runs[0].font.size.pt


def issues():
    report = pm.validate_presentation_integrity(schemas.ValidatePresentationIntegrityInput(filename=DECK))
    return {i["category"] for i in json.loads(report)["issues"]}


def margins(shape, width=13.333):
    return shape.left / Inches(1), width - (shape.left + shape.width) / Inches(1)


def test_a_deck_from_an_outline_fills_the_width():
    outline({"title": "A"})
    for shape in slides()[0].placeholders:
        left, right = margins(shape)
        assert 0.4 < left < 1 and right == pytest.approx(left, abs=0.01)


@pytest.mark.parametrize("dimensions, size_in, height", [
    ("widescreen", {}, 7.5), ("standard", {}, 7.5), ("custom", {"width_inches": 20, "height_inches": 15}, 15)])
def test_a_plain_deck_gets_layouts_of_its_own_size(dimensions, size_in, height):
    pm.create_presentation(schemas.CreatePresentationInput(filename=DECK, dimensions=dimensions, slides=[{"layout": "title_content"}], **size_in))
    prs = Presentation(utils.workdir_path(DECK))
    for layout in prs.slide_layouts:
        shapes = list(layout.placeholders)
        left = min(s.left for s in shapes)
        right = prs.slide_width - max(s.left + s.width for s in shapes)
        assert right == pytest.approx(left, abs=Inches(0.01))
    body = prs.slide_layouts[1].placeholders[1]
    assert (body.top + body.height) / Inches(height) == pytest.approx(0.893, abs=0.01)


@pytest.mark.parametrize("theme", THEMES)
def test_lines_of_a_title_do_not_overlap(theme):
    outline({"title": TWO_LINES}, {"title": VERY_LONG}, theme=theme)
    scaffold(theme)
    for slide in slides():
        for shape in slide.shapes:
            for paragraph in shape.text_frame.paragraphs:
                assert not isinstance(paragraph.line_spacing, Length)


@pytest.mark.parametrize("theme", THEMES)
def test_titles_are_larger_than_the_text_on_every_slide(theme):
    outline({"title": "A"}, {"title": "B"}, theme=theme)
    pm.add_executive_summary_slide(schemas.AddExecutiveSummarySlideInput(
        filename=DECK, theme_name=theme, summary_text="s"))
    scaffold(theme)
    found = slides()
    titles = [TWO_LINES, "Table of Contents", "A", "B", "Executive Summary", "Thank You"]
    for slide, title in zip(found, titles, strict=True):
        assert size(shape_with(slide, title)) >= 30


def test_a_very_long_title_is_made_smaller_to_fit():
    outline({"title": "A"}, {"title": "B"}, {"title": VERY_LONG})
    _, short, long = slides()
    assert 20 <= size(long.shapes.title) < size(short.shapes.title)


def test_the_summary_is_listed_in_the_table_of_contents():
    outline({"title": "A"})
    pm.add_executive_summary_slide(schemas.AddExecutiveSummarySlideInput(filename=DECK, summary_text="s"))
    scaffold()
    assert shape_with(slides()[1], "1. A\n2. Executive Summary")


def test_two_columns_share_the_bullets():
    outline({"title": "A", "visual_type": "two_column"})
    texts = [p.text_frame.text for p in slides()[0].placeholders]
    assert texts == ["A", "one\ntwo", "three"]


def test_the_first_slide_loses_its_dark_background_when_a_title_slide_comes_before_it():
    outline({"title": "A"})
    scaffold()
    title, _, first, _ = slides()
    assert "gradFill" in title._element.xml
    assert "gradFill" not in first._element.xml


@pytest.mark.parametrize("diagram_title, texts", [
    ("Steps", ["Steps"]), (None, ["Steps"]), ("Other", ["Steps", "Other"])])
def test_a_diagram_slide_has_its_title_once_and_the_steps_below_it(diagram_title, texts):
    outline({"title": "Steps", "visual_type": "diagram"})
    pm.generate_process_diagram(schemas.GenerateProcessDiagramInput(
        filename=DECK, slide_index=0, steps=["1", "2", "3", "4", "5"], title=diagram_title, direction="vertical"))
    shapes = [s for s in slides()[0].shapes if s.has_text_frame]
    assert [s.text_frame.text for s in shapes[:-5]] == texts
    assert min(s.top for s in shapes[-5:]) >= max(s.top + s.height for s in shapes[:-5])
    assert max(s.top + s.height for s in shapes) <= Inches(7.5)


def test_files_of_people_keep_their_layout(workdir):
    prs = Presentation()  # a 4:3 master on a wide slide is what they made
    prs.slide_width = Inches(13.333)
    prs.slides.add_slide(prs.slide_layouts[1]).shapes.title.text = "Mine"
    prs.save(workdir / DECK)

    def places():
        prs = Presentation(workdir / DECK)
        return [(s.left, s.top, s.width, s.height)
                for part in (prs.slide_master, *prs.slide_layouts) for s in part.shapes]

    before = places()
    scaffold()
    pm.add_executive_summary_slide(schemas.AddExecutiveSummarySlideInput(filename=DECK, summary_text="s"))
    pm.rebrand_presentation(schemas.RebrandPresentationInput(filename=DECK, theme_name="modern_dark"))
    assert places() == before


def test_the_check_notices_unused_width_and_overlapping_lines(workdir):
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    title = prs.slides.add_slide(prs.slide_layouts[5]).shapes.title
    title.text = TWO_LINES
    title.text_frame.paragraphs[0].runs[0].font.size = Pt(40)
    title.text_frame.paragraphs[0].line_spacing = Pt(21.6)
    prs.save(workdir / DECK)
    assert {"unused_width", "line_overlap"} <= issues()


def test_the_check_is_content_with_our_own_decks():
    outline({"title": TWO_LINES}, {"title": VERY_LONG, "visual_type": "two_column"})
    scaffold()
    assert issues() == {"missing_notes"}


def test_words_have_no_shadow():
    outline({"title": "A"})
    scaffold()
    assert "outerShdw" not in slides()[1]._element.xml
