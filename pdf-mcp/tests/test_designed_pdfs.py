"""PDFs from a plan, without Gotenberg: the HTML fits, is safe and can be read, or the model hears all that is wrong.

Run from pdf-mcp/:
    pip install pytest . && python -m pytest tests
"""

import asyncio
import json
import re
import threading
import time
import tracemalloc
import zlib
from pathlib import Path

import httpx
import pytest
from kit import PDF, WORDS, Boxes, design, light, page, part, plan_of, revise, sample, written
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, StreamObject

from pdf_mcp import converter, utils
from pdf_mcp.designer import fields, maker, pictures, printing
from pdf_mcp.designer.illustrations import ILLUSTRATIONS
from pdf_mcp.designer.layout import PAPERS
from pdf_mcp.designer.parts import PARTS
from pdf_mcp.designer.plan import FORMATS, PAGE, check_plan, describe
from pdf_mcp.designer.theme import MOODS, PALETTES

PLAIN = [name for name in PARTS if name != "contents"]
THEME = {"contact": "Name · 210 000 0000"}


@pytest.fixture(autouse=True)
def _printer(printer):
    return printer


def made(*pages, **rest):
    said = design(*pages, **rest)
    assert "is ready" in said, said


def problems(*pages, **rest):
    said = design(*pages, **rest)
    assert not Path(utils.workdir_path(PDF)).exists(), said
    return said


def filled(name, *args, **rest):
    """A page with this part and enough others, so that it is not empty."""
    one = part(name, *args, **rest)
    if PARTS[name].whole or PARTS[name].grows == 10_000:
        return page(one)
    return page({"kind": "picture", "image_path": "photo.png", "alt": "A photo"}, one)


def assert_tidy(html, paper="A4"):
    w, h = PAPERS[paper]
    by_page = {}
    for box in written(html):
        assert box.left >= -0.6 and box.top >= -0.6 and box.right <= w + 0.6 and box.bottom <= h + 0.6, box
        by_page.setdefault(box.page, []).append(box)
    for boxes in by_page.values():
        boxes = [box for box in boxes if box.tag != "img"]
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                apart = a.left >= b.right - 1 or b.left >= a.right - 1 or a.top >= b.bottom - 1.5 or b.top >= a.bottom - 1.5
                assert apart, (a.tag, a.words[:20], round(a.top), round(a.bottom), b.tag, b.words[:20], round(b.top), round(b.bottom))


# -- parts --------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("most", [True, False])
@pytest.mark.parametrize("language", ["el", "en"])
@pytest.mark.parametrize("name", PLAIN)
@pytest.mark.parametrize("mood", MOODS)
def test_each_part_holds_texts_as_long_as_the_model_is_told(printer, name, language, most, mood):
    for paper in ("A4", "Letter landscape"):
        said = design(filled(name, language, most), language=language, theme={**THEME, "mood": mood}, paper=paper)
        if "is ready" not in said:  # a long part may need a page of its own, and a small sheet cannot hold all
            assert "holds too much" in said or "too long" in said, said
            said = design(page(part(name, language, most)), language=language, theme={**THEME, "mood": mood}, paper=paper)
            if paper != "A4" and "is ready" not in said:
                assert "holds too much" in said or "too long" in said, said
                continue
        assert "is ready" in said, said
        assert_tidy(printer.html, paper)


@pytest.mark.parametrize("language", ["el", "en"])
@pytest.mark.parametrize("mood", MOODS)
def test_each_part_flows_in_a_report(printer, language, mood):
    names = [name for name in PARTS if name not in ("cover", "closing", "certificate")]
    chapters = [page(part(name, language), title=WORDS[language][:50], source="A source") for name in names]
    made(page(part("cover", language)), *chapters, page(part("text", language), part("closing", language)), format="report",
         language=language, theme={**THEME, "mood": mood})
    assert_tidy(printer.html)


@pytest.mark.parametrize("paper", PAPERS)
@pytest.mark.parametrize("style", ["panorama", "split", "plain", "photo"])
def test_each_cover_holds_long_texts_and_a_logo(printer, style, paper):
    chosen = {"image_path": "photo.png"} if style == "photo" else {"style": style}
    cover = {**part("cover", "el"), **chosen}
    if style == "photo":
        del cover["style"]
    for mood in MOODS:
        for logo in ({"image_path": "photo.png"}, {"logo_text": "Logo"}):
            made(page(cover, title=WORDS["el"][:60]), language="el", paper=paper, theme={**THEME, "mood": mood, **logo})
            assert_tidy(printer.html, paper)


def test_every_illustration_is_drawn(printer):
    for name in ILLUSTRATIONS:
        made(page(part("cover", illustration=name)), page(part("text"), part("closing", illustration=name)), theme=THEME)
        assert printer.html.count('aria-hidden="true"') >= 2


def test_parts_stand_beside_each_other(printer):
    made(page(part("figures", most=False), {"kind": "row", "parts": [{**part("chart"), "width": 2}, part("bullets", most=False)]},
              part("statement", most=False)))
    assert_tidy(printer.html)
    assert '"parts 1 parts 1" needs a "kind"' in problems_of({"kind": "row", "parts": [part("cover"), part("text")]})


def problems_of(one):
    return design(page(one), filename="other.pdf")


def test_a_cover_shares_its_page_with_other_parts(printer):
    made(page(part("cover"), part("facts", most=False), part("timeline", most=False)), format="flyer", theme=THEME)
    assert_tidy(printer.html)
    assert printer.html.count('class="page"') == 1


def test_the_largest_change_is_marked_and_numbers_follow_the_language(printer):
    rows = [{"label": "A", "before": 6.6, "after": 4.6}, {"label": "B", "before": 10.3, "after": 4.1}]
    made(filled("before_after", unit="%", rows=rows), language="el", theme={"name": "cobalt"})
    found = Boxes(printer.html).found
    pill = {box.words: found[i - 1].ground for i, box in enumerate(found) if box.words.startswith("−")}
    assert pill["−6,2"] == "D6361B" and pill["−2,0"] != "D6361B"
    made(filled("towers", unit="€", tiers=[{"value": 800000, "text": "x"}, {"value": 250000, "text": "y"}]), language="el")
    assert "800.000 €" in printer.html.replace("\u00a0", " ")
    made(filled("towers", unit="€", tiers=[{"value": 800000, "text": "x"}, {"value": 250000, "text": "y"}]))
    assert "€800,000" in printer.html


@pytest.mark.parametrize("kind", ["bar", "column", "line", "pie", "stacked"])
def test_a_chart_has_its_values_as_text_and_as_alt_text(printer, kind):
    made(filled("chart", chart=kind, unit="%", labels=["A", "B", "C"], series=[{"name": "S", "values": [1.5, 2, 3.25]}]), language="el")
    assert "S: A 1,50%, B 2,00%, C 3,25%" in printer.html
    assert ">3,25%</text>" in printer.html


def test_negative_values_are_drawn(printer):
    for kind in ("column", "bar", "line"):
        made(filled("chart", chart=kind, labels=["A", "B"], series=[{"name": "S", "values": [-3, 5]}]))
        assert ">−3" in printer.html
        assert_tidy(printer.html)


# -- pages that fit -----------------------------------------------------------------------------------------------------


def test_a_long_text_gives_a_problem_and_its_limit_really_fits():
    long = (WORDS["el"] * 29)[:2900].strip()
    others = [part("figures", "el"), part("steps", "el", most=False)]
    said = problems(page({"kind": "text", "text": long}, *others), language="el")
    found = re.search(r'Page 1: "parts 1 text" is too long \((\d+) characters\)\. Use at most (\d+)', said)
    assert found, said
    assert int(found[1]) == len(long)
    made(page({"kind": "text", "text": long[: int(found[2])]}, *others), language="el")


def test_one_very_long_word_is_a_problem():
    steps = [{"title": t, "text": "x"} for t in ("a", "W" * 60, "c")]
    assert '"parts 2 steps 2 title" has a word that is too long' in problems(filled("steps", steps=steps))


def test_long_texts_in_a_chart_are_problems():
    long = "word " * 30
    said = problems(page(part("chart", unit=long, labels=[long, "b"], series=[{"name": long, "values": [1, 2]}])))
    for name in ("unit", "labels 1", "series 1 name"):
        assert f'"parts 1 {name}" is too long (149 characters). Use at most' in said


@pytest.mark.parametrize("form", FORMATS)
def test_the_largest_plan_is_drawn_in_time(form):
    """The app waits 120 seconds for a file, and comparing its claims can take 75 of them."""
    parts = [part("text", text=(WORDS["en"] * 20)[:1990]), part("table"), part("row"), part("timeline"), part("gallery"), part("comparison")]
    start = time.monotonic()
    design(*[page(*parts, *parts)] * 40, format=form)
    assert time.monotonic() - start < 45


def test_too_many_parts_and_too_few_are_problems():
    assert "holds too much: it needs" in problems(page(*[part("figures")] * 8))
    assert "would be nearly empty" in problems(page({"kind": "text", "text": "A few words."}))


def test_a_report_flows_over_pages_and_keeps_rows_together(printer):
    rows = [[f"Row {i}", i, i * 2] for i in range(60)]
    made(page({"kind": "text", "text": (WORDS["en"] * 19).strip()}, part("table", columns=["A", "B", "C"], rows=rows), title="One"),
         page({"kind": "text", "text": (WORDS["en"] * 19).strip()}, title="Two"), format="report")
    sheets = printer.html.split('<article class="page"')[1:]
    assert len(sheets) >= 3
    heads = [sheet.count("<thead>") for sheet in sheets]
    assert sum(heads) >= 2  # the head of a table is written again on the next page
    assert [f"Row {i}<" in printer.html for i in range(60)] == [True] * 60
    assert all(sheet.count("Row ") >= 2 for sheet in sheets if "<thead>" in sheet)
    assert_tidy(printer.html)


def test_a_report_ends_with_a_page_that_is_not_nearly_empty(printer):
    for count in range(4, 16):
        made(*[page({"kind": "text", "text": (WORDS["en"] * 7).strip()}, title=f"Chapter {i}") for i in range(count)], format="report")
        boxes = [box for box in written(printer.html) if box.page == printer.html.count('class="page"')]
        assert max(box.bottom for box in boxes if box.top < 770) > 200, count


def test_the_contents_name_the_right_pages(printer):
    long = {"kind": "text", "text": (WORDS["en"] * 19).strip()}
    made(page(part("cover")), page(part("contents"), title="Contents"), *[page(long, long, title=f"Chapter {name}") for name in "ABC"],
         format="report")
    for name in "ABC":
        number = int(re.search(rf"Chapter {name}</li><p[^>]*>(\d+)</p>", printer.html)[1])
        sheet = printer.html.split('<article class="page"')[number]
        assert f">Chapter {name}</h2>" in sheet


# -- themes -------------------------------------------------------------------------------------------------------------

THEMES = {
    "neutral": {}, "light": {"main": "FFD500", "dark": "FFF3B0", "accent": "FFE97F", "text": "777777", "panel": "FFFFFF"},
    "dark": {"main": "000000", "dark": "000000", "accent": "111111", "text": "000000", "panel": "000000"},
    "middle": {"main": "808080", "dark": "7F7F7F", "accent": "777777", "text": "888888", "panel": "808080"},
    "loud": {"main": "#ff0000", "dark": "00FF00", "accent": "0000FF", "text": "FF00FF", "panel": "00FFFF"},
}


@pytest.mark.parametrize("mood", MOODS)
@pytest.mark.parametrize("theme", [*THEMES, *PALETTES])
def test_words_can_be_read_in_every_theme(printer, theme, mood):
    look = {"name": theme} if theme in PALETTES else THEMES[theme]
    pages = [filled(name, most=False) for name in PLAIN]
    covers = [page({**part("cover"), "style": style}) for style in ("split", "panorama", "plain")]
    bands = [page(part("facts", most=False), part("chart", most=False, chart=kind, series=[{"name": "S", "values": [3, 3]}]), part("statement", most=False), part("table", most=False))
             for kind in ("column", "line")]
    made(*pages, *covers, *bands, theme={**look, "mood": mood, "logo_text": "Logo", **THEME})
    grounds, page_number = [], 0
    for box in Boxes(printer.html).found:
        if box.page != page_number:
            grounds, page_number = [(0, 0, 999, 999, "FFFFFF")], box.page
        if box.words.strip() and box.ink and box.tag not in ("td", "th"):
            x, y = (box.left + box.right) / 2, (box.top + box.bottom) / 2
            on = [g[4] for g in grounds if g[0] <= x <= g[2] and g[1] <= y <= g[3]][-1]
            dark, pale = sorted((light(box.ink), light(on)))
            large = box.size >= 18 or box.bold and box.size >= 14
            assert pale / dark >= (3 if large else 4.5) - 0.01, (theme, mood, box, on)
        if box.ground:
            grounds.append((box.left, box.top, box.right, box.bottom, box.ground))


# -- safety -------------------------------------------------------------------------------------------------------------

EVIL = '<script>x</script><img src=http://evil.example/a>"\' onload=x;background:url(file:///etc/passwd)&lt;'


def test_texts_are_never_markup(printer):
    def poison(value, key=""):
        if isinstance(value, dict):
            return {k: poison(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [poison(v, key) for v in value]
        return EVIL if isinstance(value, str) and key not in ("kind", "image_path", "icon", "chart", "illustration", "style") else value

    for name in PLAIN:
        one = poison(filled(name, most=False))
        asyncio.run(maker.design_pdf(PDF, EVIL, "en", [{**one, "title": EVIL, "source": EVIL}], {"contact": EVIL, "logo_text": EVIL}, "report"))
        if printer.html:
            assert not re.search(r"<(script|iframe|object|embed|link|form|a|base|foreignObject|use|image)\b", printer.html), name
            tags = re.findall(r"<[a-zA-Z][^>]*>", printer.html.replace("&lt;", ""))
            bare = [re.sub(r'(alt|aria-label)="[^"]*"', "", tag) for tag in tags]
            assert not [tag for tag in bare if re.search(r"\son\w+=|url\(|evil|src=(?!.data:)", tag)], name
    assert "&lt;script&gt;" in printer.html


def test_the_page_may_load_nothing(printer):
    made(filled("text"))
    policy = re.search(r'Content-Security-Policy" content="([^"]+)"', printer.html)[1]
    assert policy.startswith("default-src 'none'; img-src data:;") and "script" not in policy and "http" not in policy
    assert printer.html.index("Content-Security-Policy") < printer.html.index("<title>")
    assert set(re.findall(r'src="(\w+:\w+)', printer.html)) == {"data:image"}


@pytest.mark.parametrize("theme", [{"main": "red;}"}, {"font": "Arial;x:url(a)"}, {"name": "x"}, {"mood": "<b>"}])
def test_a_theme_holds_no_css(theme):
    assert 'PDF: "theme ' in problems(filled("text"), theme=theme)


def test_wrong_pictures_are_problems(workdir, monkeypatch):
    (workdir / "text.png").write_text("no picture")
    (workdir / "drawing.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    Image.new("RGB", (30, 30)).save(workdir / "moving.gif")
    (workdir / "moving.gif").rename(workdir / "gif.png")
    Image.new("1", (9000, 9000)).save(workdir / "bomb.png")
    names = ("text.png", "drawing.svg", "gif.png", "bomb.png", "none.png", "../../etc/passwd", "http://evil.example/a.png")
    said = problems(*(page(part("picture", image_path=name)) for name in names), page({"kind": "picture", "image_path": "photo.png"}))
    for number, words in enumerate(("not a PNG or JPEG", "not a PNG or JPEG", "not a PNG or JPEG", "pixels", "here is no picture",
                                    "here is no picture", "here is no picture", '"parts 1 alt" is missing'), 1):
        assert any(line.startswith(f"Page {number}:") and words in line for line in said.splitlines()), said
    monkeypatch.setattr(pictures, "MAX_TOGETHER", 10)
    assert "together are larger" in problems(page(part("picture")))
    monkeypatch.setattr(pictures, "MAX_BYTES", 10)
    assert "larger than" in problems(page(part("picture")))


def test_a_photo_that_lies_on_its_side_is_turned():
    photo, exif = Image.new("RGB", (400, 200)), Image.Exif()
    exif[0x0112] = 6
    photo.save(utils.workdir_path("phone.jpg"), exif=exif)
    assert pictures.Pictures(pictures.from_workdir).get("phone.jpg").width == 200


# -- problems -----------------------------------------------------------------------------------------------------------


def test_all_problems_come_at_once():
    said = problems(
        page({"kind": "pyramid"}), page(part("steps", steps=[{"title": "a"}])), page(part("figures"), color="red"),
        page(part("chart", highlight="no such")), "no page", {"parts": []}, {"parts": [part("cover")]}, page(part("text"), part("cover")),
        page(part("closing"), part("text")), page(part("certificate"), part("text")),
        page(part("chart", chart="pie")), page(*[part("figures")] * 8), theme={"main": "blue"}, language="", format="book")
    for words in ('PDF: "language"', 'PDF: "theme main"', 'PDF: "format" must be one of', 'Page 1: "parts 1" needs a "kind", one of: cover',
                  'Page 2: "parts 1 steps" needs 2 to 6 entries, not 1.', 'Page 3: "color" is not a known field',
                  'Page 4: "parts 1 highlight" must be one of', "Page 5:", 'Page 6: "parts" needs', 'Page 7: "title" is missing',
                  'Page 8: "cover" must be the first', 'Page 9: "closing" must be the last', 'Page 10: "certificate" needs a page',
                  "Page 11:", "Page 12: holds too much"):
        assert words in said, (words, said)
    assert "Traceback" not in said


@pytest.mark.parametrize("bad", [None, 7, "x", [], {}, [None], [[1]], {"a": 1}, float("nan"), True])
def test_nonsense_never_breaks_the_tool(bad):
    for name in PLAIN:
        for key in PARTS[name].fields.fields:
            assert isinstance(design(page({**part(name, most=False), key: bad})), str)
    for key in PAGE.fields:
        assert isinstance(design({**filled("text"), key: bad}), str)
    assert isinstance(asyncio.run(maker.design_pdf(PDF, bad, bad, bad, bad, bad, bad)), str)
    assert isinstance(asyncio.run(maker.design_pdf(bad, "T", "en", [])), str)
    made(filled("text"))
    assert isinstance(asyncio.run(maker.revise_pdf(PDF, bad)), str)
    assert isinstance(revise(bad, {"action": bad}, {"action": "set", "theme": bad}), str)


def test_limits_and_control_characters(printer):
    assert "1 to 40" in problems(*[filled("text")] * 41)
    assert "1 or 2 pages" in problems(*[filled("text")] * 3, format="flyer")
    assert "1 to 12 entries" in problems(page(*[part("text")] * 13))
    made({**filled("text"), "title": "Good\x00\x0b\ud800 one"})
    assert ">Good one</h2>" in printer.html


def test_a_wrong_file_name_is_a_sentence():
    assert "unsupported file extension '.docx'" in design(filled("text"), filename="deck.docx")


# -- the stored plan ----------------------------------------------------------------------------------------------------


def titled(title):
    return {**filled("text"), "title": title}


def titles():
    return "".join(one["title"] for one in json.loads(plan_of())["pages"].values())


@pytest.mark.parametrize("changes, after", [
    ([{"action": "replace", "number": 2, "page": titled("X")}], "AXCD"),
    ([{"action": "insert", "after": 0, "page": titled("X")}, {"action": "insert", "after": 4, "page": titled("Y")}], "XABCDY"),
    ([{"action": "delete", "number": 1}, {"action": "delete", "number": 3}], "BD"),
    ([{"action": "move", "number": 4, "to": 2}], "ADBC"), ([{"action": "move", "number": 1, "to": 3}], "BCAD"),
    ([{"action": "delete", "number": 1}, {"action": "insert", "after": 2, "page": titled("X")},
      {"action": "replace", "number": 4, "page": titled("Y")}], "BXCY"),
])
def test_changes_count_the_pages_as_they_were(changes, after):
    made(*map(titled, "ABCD"))
    assert "is ready" in revise(*changes)
    assert titles() == after
    assert len(PdfReader(utils.workdir_path(PDF)).pages) == len(after)


@pytest.mark.parametrize("first, second", [
    (one, two) for one in ("replace", "delete", "move") for two in ("replace", "delete", "move") if {one, two} != {"replace", "move"}])
def test_changes_that_would_lose_each_other_are_refused(first, second):
    made(*map(titled, "ABCD"))
    asked = {"replace": {"page": titled("X")}, "delete": {}, "move": {"to": 4}}
    said = revise(*({"action": one, "number": 2, **asked[one]} for one in (first, second)))
    assert "Change 2: page 2 is already changed by an earlier change" in said and titles() == "ABCD"


@pytest.mark.parametrize("turned", [1, -1])
def test_a_page_can_be_replaced_and_moved_in_one_call(turned):
    made(*map(titled, "ABCD"))
    changes = [{"action": "replace", "number": 2, "page": titled("X")}, {"action": "move", "number": 2, "to": 4}]
    assert "is ready" in revise(*changes[::turned])
    assert titles() == "ACDX"


def test_the_theme_the_title_and_the_paper_change(printer):
    made(page(part("cover")), theme={"main": "0043FF", "contact": "Name"})
    revise({"action": "set", "title": "New", "paper": "Letter", "theme": {"accent": "#ff1200", "contact": None}})
    plan = json.loads(plan_of())
    assert plan["title"] == "New" and plan["paper"] == "Letter" and plan["theme"] == {"main": "0043FF", "accent": "FF1200"}
    assert "size:612.0pt 792.0pt" in printer.html


def test_wrong_changes_leave_the_file_as_it_is():
    made(titled("A"), titled("B"))
    before = Path(utils.workdir_path(PDF)).read_bytes()
    said = revise({"action": "delete", "number": 3}, {"action": "paint"}, {"action": "replace", "number": 1})
    assert "there is no page 3" in said and 'Change 2: the "action"' in said and 'Change 3: "page" is missing' in said
    assert '"parts" is missing' in revise({"action": "replace", "number": 1, "page": {"title": "T"}})
    assert "already changed" in revise({"action": "delete", "number": 1}, {"action": "delete", "number": 1})
    assert "1 to 40" in revise({"action": "delete", "number": 1}, {"action": "delete", "number": 2})
    assert Path(utils.workdir_path(PDF)).read_bytes() == before


def test_problems_say_which_numbers_they_use():
    made(*map(titled, "ABC"))
    before = revise({"action": "delete", "number": 9})
    assert before.startswith("Nothing was changed. Pages are numbered as they were before this call.\n")
    after = revise({"action": "delete", "number": 1}, {"action": "replace", "number": 3, "page": {"title": "T"}})
    assert after.startswith("Nothing was changed. Pages are numbered as they would be after the changes.\nPage 2:")


def test_the_plan_is_no_attachment_and_survives_a_save_by_another_program():
    made(titled("A"), titled("B"))
    reader = PdfReader(utils.workdir_path(PDF))
    assert "/Names" not in reader.root_object and "/AF" not in reader.root_object and not reader.attachments
    assert reader.metadata.title == "A title" and reader.root_object["/Lang"] == "en"
    writer = PdfWriter(clone_from=reader)
    writer.compress_identical_objects()
    writer.write(utils.workdir_path(PDF))
    assert "is ready" in revise({"action": "delete", "number": 2})


def _annotate(writer):
    from pypdf.annotations import FreeText
    writer.add_annotation(0, FreeText(text="Mine", rect=(50, 50, 200, 90)))


def _another_page(writer):
    writer.add_blank_page(595, 842)


@pytest.mark.parametrize("by_hand, what", [(_annotate, "page 1"), (_another_page, "the number of pages")])
def test_changes_by_hand_are_not_lost(by_hand, what):
    made(titled("A"), titled("B"))
    writer = PdfWriter(clone_from=utils.workdir_path(PDF))
    by_hand(writer)
    writer.write(utils.workdir_path(PDF))
    before = Path(utils.workdir_path(PDF)).read_bytes()
    assert f"Somebody changed {what}" in revise({"action": "delete", "number": 2})
    assert "Somebody changed" in plan_of()
    assert "another filename" in design(titled("C"))
    assert Path(utils.workdir_path(PDF)).read_bytes() == before


def test_files_without_a_plan(workdir):
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    writer.write(workdir / PDF)
    (workdir / "broken.pdf").write_text("x")
    assert "holds no plan" in revise({"action": "delete", "number": 1}) and "holds no plan" in plan_of()
    assert "cannot be opened" in plan_of("broken.pdf")
    assert "There is no file" in plan_of("none.pdf")


@pytest.mark.parametrize("kind", ["sent", "broken", "link"])
def test_a_new_pdf_does_not_replace_a_file_of_somebody_else(workdir, kind):
    if kind == "sent":
        writer = PdfWriter()
        writer.add_blank_page(100, 100)
        writer.write(workdir / PDF)
    elif kind == "broken":
        (workdir / PDF).write_text("x")
    else:
        (workdir / PDF).symlink_to(workdir / "elsewhere.pdf")
    before = (workdir / PDF).read_bytes() if kind != "link" else b""
    said = design(titled("A"))
    assert said.startswith("The PDF was not made.") and f'already a "{PDF}"' in said and "another filename" in said
    assert (workdir / PDF).is_symlink() if kind == "link" else (workdir / PDF).read_bytes() == before


def test_a_new_pdf_takes_the_place_of_one_that_nobody_changed():
    made(titled("A"))
    made(titled("B"))
    assert titles() == "B"


def test_links_are_not_followed(workdir):
    made(titled("A"))
    (workdir / "link.pdf").symlink_to(workdir / PDF)
    (workdir / "link.png").symlink_to(workdir / "photo.png")
    assert "There is no file" in plan_of("link.pdf")
    assert "here is no picture" in design(page(part("picture", image_path="link.png")), filename="other.pdf")


@pytest.mark.parametrize("place, limit", [("/Plan", 15_000_000), ("/P0", 100_000_000)])
def test_a_small_file_cannot_unpack_to_much(workdir, place, limit):
    """The plan and its pictures may come from anybody."""
    made(page(part("picture")))
    writer = PdfWriter(clone_from=utils.workdir_path(PDF))
    private = writer.root_object["/PieceInfo"]["/OmenFlowPlan"]["/Private"]
    bomb = StreamObject()
    bomb._data = zlib.compress(bytes(200_000_000))
    bomb[NameObject("/Filter")] = NameObject("/FlateDecode")
    (private if place == "/Plan" else private["/Pictures"])[NameObject(place)] = writer._add_object(bomb)
    writer.write(workdir / PDF)
    tracemalloc.start()
    said = plan_of()
    most = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert "holds no plan" in said and most < limit


def test_packed_pictures_of_a_plan_are_still_read(workdir):
    made(titled("A"), page(part("picture")))
    writer = PdfWriter(clone_from=utils.workdir_path(PDF))
    held = writer.root_object["/PieceInfo"]["/OmenFlowPlan"]["/Private"]["/Pictures"]
    held[NameObject("/P0")] = writer._add_object(held["/P0"].get_object().flate_encode())  # as another program may save it
    writer.write(workdir / PDF)
    (workdir / "photo.png").unlink()
    assert "is ready" in revise({"action": "move", "number": 1, "to": 2})


def test_pictures_of_a_plan_come_from_its_own_file(workdir, monkeypatch):
    """Whoever sends a PDF cannot name a file of somebody else in its plan."""
    from pdf_mcp.designer import store

    made(titled("A"), page(part("picture")))
    Image.new("RGB", (800, 400), "red").save(workdir / "secret.png")
    stored = store.get(PdfReader(workdir / PDF))
    stored.plan["pages"][1]["parts"][0]["image_path"] = "secret.png"
    (workdir / PDF).write_bytes(store.finish((workdir / PDF).read_bytes(), stored.plan, stored.pictures, ""))
    assert "no longer in the file" in revise({"action": "delete", "number": 1})
    asked = page(part("picture", image_path="secret.png"))
    assert "is ready" in revise({"action": "replace", "number": 2, "page": asked})


def test_a_picture_is_kept_when_its_file_is_gone(workdir):
    Image.effect_noise((300, 200), 60).convert("RGB").save(workdir / "noise.jpg", quality=80)
    made(titled("A"), page(part("picture")), page(part("picture", image_path="noise.jpg")), page(part("cover")), theme={"image_path": "photo.png"})
    (workdir / "photo.png").unlink()
    (workdir / "noise.jpg").unlink()
    again = page(part("picture", image_path="r0_photo.png"), part("text"))  # the name as another conversation says it
    assert "is ready" in revise({"action": "delete", "number": 1}, {"action": "replace", "number": 2, "page": again})
    assert "is ready" in revise({"action": "move", "number": 1, "to": 2})


# -- Gotenberg ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("answer, words", [
    (httpx.ConnectError("no"), "is not available now"), (httpx.ReadTimeout("slow"), "did not answer in time"),
    (httpx.Response(503, text="busy"), "is not available now"), (httpx.Response(200, text="hello"), "gave no PDF"), ("slow", "in time")])
def test_a_gotenberg_that_is_down_or_slow_is_a_sentence(monkeypatch, answer, words):
    async def handle(request):
        if answer == "slow":
            await asyncio.sleep(5)
        if isinstance(answer, Exception):
            raise answer
        return answer

    client = httpx.AsyncClient
    monkeypatch.setattr(maker, "to_pdf", printing.to_pdf)
    monkeypatch.setattr(printing, "SECONDS", 0.2)
    monkeypatch.setattr(printing.httpx, "AsyncClient", lambda **rest: client(transport=httpx.MockTransport(handle), **rest))
    said = problems(filled("text"))
    assert words in said and "Correct this" not in said and "Traceback" not in said


def test_the_backend_waits_longer_than_we_do():
    check_of_the_claims, drawing, the_backend_waits = 75, 12, 120
    assert check_of_the_claims + drawing + printing.SECONDS < the_backend_waits


def test_only_four_files_are_worked_on_at_once_and_none_waits_for_gotenberg(monkeypatch):
    lock, now, most, printing_now, most_printing = threading.Lock(), 0, 0, 0, 0
    draw = maker._draw

    def work(*given):
        nonlocal now, most
        with lock:
            now += 1
            most = max(most, now)
        time.sleep(0.05)
        try:
            return draw(*given)
        finally:
            with lock:
                now -= 1

    async def slow(html):
        nonlocal printing_now, most_printing
        printing_now += 1
        most_printing = max(most_printing, printing_now)
        while most_printing < 8:
            await asyncio.sleep(0.01)
        printing_now -= 1
        raise printing.PrintError("Enough.")

    monkeypatch.setattr(maker, "_draw", work)
    monkeypatch.setattr(maker, "to_pdf", slow)

    async def many():
        async with asyncio.timeout(20):
            await asyncio.gather(*(maker.design_pdf(f"{i}.pdf", "T", "en", [filled("text")]) for i in range(12)))

    asyncio.run(many())
    assert most == 4 and most_printing >= 8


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
    assert all(f"{name} = " in told for name in (*PALETTES, *MOODS, *ILLUSTRATIONS, *FORMATS))
    assert len(told) < 2200 * 3.6  # tokens have more than that in English


def test_the_tools_are_offered_and_answer():
    from pdf_mcp.server import mcp

    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}
    # convert_url_to_pdf is gone: it fetched any address, also in our own network
    assert set(tools) == {"design_pdf", "revise_pdf", "read_pdf_plan", "convert_file_to_pdf"}
    assert set(tools["revise_pdf"].inputSchema["properties"]) == {"filename", "changes"}
    asyncio.run(mcp.call_tool("design_pdf", {"filename": PDF, "title": "T", "language": "en", "pages": [filled("steps")]}))
    assert len(PdfReader(utils.workdir_path(PDF)).pages) == 1


def test_the_old_tool_still_converts_files(workdir, monkeypatch):
    from pdf_mcp.server import mcp

    sent = {}

    async def send(name, blob):
        sent[name] = blob
        return b"%PDF-1.7 converted"

    monkeypatch.setattr(converter, "_send_to_gotenberg", send)
    (workdir / "report.docx").write_bytes(b"PK")
    asyncio.run(mcp.call_tool("convert_file_to_pdf", {"filename": "report.docx"}))
    assert sent == {"report.docx": b"PK"} and (workdir / "report.pdf").read_bytes().startswith(b"%PDF")


REPOSITORY = Path(__file__).resolve().parents[2]
SERVICES = ("pdf", "powerpoint", "word", "excel")


@pytest.mark.skipif(not (REPOSITORY / "docker-compose.yml").is_file(), reason="this service stands alone here")
@pytest.mark.parametrize("name, services", [
    ("theme", SERVICES), ("figures", SERVICES), ("fitting", SERVICES),
    ("fields", ("pdf", "powerpoint", "excel")),  # a page of Word has room for longer texts and empty cells
    ("illustrations", ("powerpoint", "word", "excel")),  # houses on a PDF go from edge to edge
])
def test_the_modules_for_all_services_are_the_same_everywhere(name, services):
    def lines(service):
        """Without the imports and what the model is told, which follow the service."""
        source = (REPOSITORY / f"{service}-mcp/src/{service}_mcp/designer/{name}.py").read_text()
        return [line for line in source.splitlines() if name != "illustrations" or not line.startswith(("from ", "@illustration("))]

    first, *others = services
    for other in others:
        assert lines(other) == lines(first), f"{name} of {other} and {first}"
    if name != "illustrations":
        assert not re.search(r"^\s*(from|import) (pptx|docx|openpyxl|pypdf|\w+_mcp)", "\n".join(lines(first)), re.M)


def test_samples_are_as_long_as_told():
    assert len(sample(PARTS["text"].fields)["text"]) > 1900


@pytest.mark.parametrize("own, given, shown", [(None, "city", "city"), ("network", "city", "network"), (None, "no such thing", None), (None, 5, None),
                                               (None, None, None)])
def test_an_illustration_in_the_theme_goes_to_the_opening(printer, own, given, shown):
    theme = {"mood": "light", "illustration": given}
    first = page({"kind": "cover", **({"illustration": own} if own else {})})
    made(first, theme=theme)
    plan = check_plan({"title": "T", "language": "en", "theme": theme, "pages": [first]})[0]
    assert plan["pages"][0]["parts"][0].get("illustration") == shown and plan["theme"] == {"mood": "light"}
    made(page(part("text"), part("figures")), theme=theme)


def test_money_in_a_pdf_has_cents_everywhere_or_nowhere(printer):
    table = {"kind": "table", "columns": ["Item", "Cost (€)"], "rows": [["A", 2700], ["B", 1250.4]]}
    chart = {"kind": "chart", "chart": "column", "unit": "€", "labels": ["A", "B"], "series": [{"name": "Cost", "values": [2, 12.5]}]}
    made(page(table, chart, part("text")))
    assert all(one in printer.html for one in ("2,700.00", "1,250.40", "€2.00", "€12.50"))


def test_a_new_illustration_in_the_theme_changes_the_opening(printer):
    made(page(part("cover", illustration="city")))

    def change(name):
        said = revise({"action": "set", "theme": {"illustration": name}})
        return said, json.loads(plan_of().split("\n")[0])["pages"]["1"]["parts"][0].get("illustration")
    assert change("network")[1] == "network" and change(None)[1] is None
    assert 'illustration" must be one of' in change("no such")[0]
    made(page(part("text"), part("figures")), filename="b.pdf")
    assert 'is not a known field' in asyncio.run(maker.revise_pdf("b.pdf", [{"action": "set", "theme": {"illustration": "city"}}]))
